#include "GpuIndex.h"
#include "GaNvtx.h"

#include <cub/cub.cuh>
#include <cuda_runtime.h>

#include <algorithm>
#include <chrono>
#include <atomic>
#include <climits>
#include <condition_variable>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <mutex>

#include <thread>
#include <chrono>
namespace ReviewHook {
	inline bool mut(const char* name) { const char* m = std::getenv("GA_REVIEW_MUT"); return m != nullptr && std::strstr(m, name) != nullptr; }
	inline long num(const char* name) { const char* v = std::getenv(name); return v ? std::atol(v) : 0; }
	inline bool poison() { return num("GA_REVIEW_POISON") != 0; }
}
#include <string>
#include <unordered_map>
#include <vector>

#define CK(call) do { cudaError_t e_ = (call); if (e_ != cudaSuccess) { \
	std::fprintf(stderr, "GPUIDX CUDA error %s at %s:%d: %s\n", #call, __FILE__, __LINE__, cudaGetErrorString(e_)); \
	std::abort(); } } while (0)

namespace
{
	using Clock = std::chrono::steady_clock;
	std::mutex gpuMutex;
	constexpr size_t kBins = size_t(1) << 16;
	constexpr size_t kChunk = size_t(1) << 25; // records per upload chunk, multiple of 64
	constexpr size_t kMarginBytes = size_t(512) << 20;
	constexpr int kLevels = 25;                 // boomphf::mphf::setup(): _nb_levels = 25
	constexpr double kGamma = 2.0;              // MinimizerSeeder: mphf(n, keys, 1, 2, true, false)
	constexpr uint8_t kUnsettled = 255;
	constexpr unsigned kThreads = 256;

	double msSince(Clock::time_point start)
	{
		return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
	}

	unsigned gridFor(size_t count)
	{
		return static_cast<unsigned>(std::max<size_t>(1, std::min<size_t>((count + kThreads - 1) / kThreads, 65535 * 8)));
	}

#define GRID_STRIDE(i, count) for (size_t i = blockIdx.x * size_t(blockDim.x) + threadIdx.x; i < (count); i += size_t(gridDim.x) * blockDim.x)

	// ---------------------------------------------------------------- sdsl bit packing

	__device__ __forceinline__ uint64_t readBits(const uint64_t* words, uint64_t bitOffset, unsigned width)
	{
		const uint64_t wordIndex = bitOffset >> 6;
		const unsigned bitIndex = bitOffset & 63;
		uint64_t value = words[wordIndex] >> bitIndex;
		if (bitIndex + width > 64) value |= words[wordIndex + 1] << (64 - bitIndex);
		if (width < 64) value &= (uint64_t(1) << width) - 1;
		return value;
	}

	__global__ void unpackKernel(const uint64_t* keyWords, unsigned keyWidth, const uint64_t* posWords, unsigned posWidth,
		size_t count, uint32_t* keys, uint64_t* values)
	{
		GRID_STRIDE(i, count)
		{
			keys[i] = static_cast<uint32_t>(readBits(keyWords, i * keyWidth, keyWidth));
			values[i] = readBits(posWords, i * posWidth, posWidth);
		}
	}

	__global__ void histogramKernel(const uint64_t* keyWords, unsigned keyWidth, size_t count, unsigned shift, unsigned long long* histogram)
	{
		// Privatised per-block histogram in shared memory would need 256 KiB for 2^16 bins (too large);
		// global atomics are spread over 65536 addresses. Only used when a bucket needs several batches.
		GRID_STRIDE(i, count)
		{
			atomicAdd(&histogram[readBits(keyWords, i * keyWidth, keyWidth) >> shift], 1ULL);
		}
	}

	__global__ void unpackFlagKernel(const uint64_t* keyWords, unsigned keyWidth, const uint64_t* posWords, unsigned posWidth,
		size_t count, unsigned shift, uint32_t binLow, uint32_t binHigh, uint32_t* keys, uint64_t* values, char* flags)
	{
		GRID_STRIDE(i, count)
		{
			const uint32_t key = static_cast<uint32_t>(readBits(keyWords, i * keyWidth, keyWidth));
			const uint32_t bin = key >> shift;
			keys[i] = key;
			values[i] = readBits(posWords, i * posWidth, posWidth);
			flags[i] = (bin >= binLow && bin < binHigh) ? 1 : 0;
		}
	}

	// One thread per output word: gathers the (at most 64/width + 2) elements overlapping the word.
	// Reads of neighbouring threads are neighbouring elements and writes are consecutive words (coalesced).
	template <typename T>
	__global__ void packKernel(const T* values, size_t count, unsigned width, uint64_t* words, size_t wordCount)
	{
		GRID_STRIDE(w, wordCount)
		{
			const uint64_t bitBegin = w * 64;
			const uint64_t bitEnd = bitBegin + 64;
			const uint64_t first = bitBegin / width;
			const uint64_t last = min((uint64_t)count, (bitEnd + width - 1) / width);
			const uint64_t mask = width == 64 ? ~uint64_t(0) : ((uint64_t(1) << width) - 1);
			uint64_t word = 0;
			for (uint64_t e = first; e < last; e++)
			{
				const uint64_t value = uint64_t(values[e]) & mask;
				const uint64_t offset = e * width;
				if (offset >= bitBegin) word |= value << (offset - bitBegin);
				else word |= value >> (bitBegin - offset);
			}
			words[w] = word;
		}
	}

	size_t packedWords(size_t count, unsigned width)
	{
		return (count * width + 63) / 64;
	}

	// ---------------------------------------------------------------- BBHash (boomphf) on the device
	// Identical arithmetic to BooPHF.h: HashFunctors::hash64, XorshiftHashFunctors h0/h1/next, fastrange64.

	__device__ __forceinline__ uint64_t bbHash64(uint64_t key, uint64_t seed)
	{
		uint64_t hash = seed;
		hash ^= (hash <<  7) ^  key * (hash >> 3) ^ (~((hash << 11) + (key ^ (hash >> 5))));
		hash = (~hash) + (hash << 21);
		hash = hash ^ (hash >> 24);
		hash = (hash + (hash << 3)) + (hash << 8);
		hash = hash ^ (hash >> 14);
		hash = (hash + (hash << 2)) + (hash << 4);
		hash = hash ^ (hash >> 28);
		hash = hash + (hash << 31);
		return hash;
	}

	__device__ __forceinline__ uint64_t levelHash(uint64_t key, int level)
	{
		uint64_t s0 = bbHash64(key, 0xAAAAAAAA55555555ULL);
		if (level == 0) return s0;
		uint64_t s1 = bbHash64(key, 0x33333333CCCCCCCCULL);
		if (level == 1) return s1;
		uint64_t result = 0;
		for (int i = 2; i <= level; i++)
		{
			uint64_t a = s0;
			const uint64_t b = s1;
			s0 = b;
			a ^= a << 23;
			s1 = a ^ b ^ (a >> 17) ^ (b >> 26);
			result = s1 + b;
		}
		return result;
	}

	__global__ void iotaKernel(uint32_t* values, size_t count)
	{
		GRID_STRIDE(i, count) values[i] = static_cast<uint32_t>(i);
	}

	__global__ void mphfInsertKernel(const uint32_t* active, size_t activeCount, const uint32_t* keys, int level, uint64_t domain,
		unsigned long long* seen, unsigned long long* collision, uint64_t* settlePos)
	{
		GRID_STRIDE(t, activeCount)
		{
			const uint32_t index = active[t];
			const uint64_t position = __umul64hi(levelHash(keys[index], level), domain);
			settlePos[index] = position;
			const unsigned long long bit = 1ULL << (position & 63);
			const unsigned long long old = atomicOr(&seen[position >> 6], bit);
			if (old & bit) atomicOr(&collision[position >> 6], bit);
		}
	}

	__global__ void andNotKernel(uint64_t* words, const unsigned long long* seen, const unsigned long long* collision, size_t count)
	{
		GRID_STRIDE(i, count) words[i] = seen[i] & ~collision[i];
	}

	__global__ void mphfClassifyKernel(const uint32_t* active, size_t activeCount, const uint64_t* settlePos, const uint64_t* words,
		int level, uint8_t* settleLevel, char* keepFlags)
	{
		GRID_STRIDE(t, activeCount)
		{
			const uint32_t index = active[t];
			const uint64_t position = settlePos[index];
			const bool settled = (words[position >> 6] >> (position & 63)) & 1;
			if (settled) settleLevel[index] = static_cast<uint8_t>(level);
			keepFlags[t] = settled ? 0 : 1;
		}
	}

	__global__ void popcountKernel(const uint64_t* words, size_t count, uint64_t* out)
	{
		GRID_STRIDE(i, count) out[i] = __popcll(words[i]);
	}

	__global__ void levelTotalKernel(const uint64_t* words, const uint64_t* prefix, size_t count, unsigned long long* total)
	{
		*total = prefix[count - 1] + __popcll(words[count - 1]);
	}

	__global__ void mphfRankKernel(size_t unique, const uint8_t* settleLevel, const uint64_t* settlePos, const uint64_t* levelWords,
		const uint64_t* wordPrefix, const uint64_t* levelWordOffset, uint32_t* minimal, unsigned int* error)
	{
		GRID_STRIDE(j, unique)
		{
			const uint8_t level = settleLevel[j];
			if (level == kUnsettled) continue; // final hash, written by mphfFinalKernel
			const uint64_t position = settlePos[j];
			const uint64_t word = levelWordOffset[level] + (position >> 6);
			const uint64_t below = levelWords[word] & ((uint64_t(1) << (position & 63)) - 1);
			const uint64_t rank = wordPrefix[word] + __popcll(below);
			if (rank >= unique) atomicOr(error, 1u);
			minimal[j] = static_cast<uint32_t>(rank);
		}
	}

	__global__ void mphfFinalKernel(const uint32_t* active, size_t activeCount, const uint32_t* keys, uint64_t lastBitsetRank,
		size_t unique, uint32_t* minimal, uint32_t* finalKeys, unsigned int* error)
	{
		GRID_STRIDE(t, activeCount)
		{
			const uint32_t index = active[t];
			const uint64_t rank = lastBitsetRank + t;
			if (rank >= unique) atomicOr(error, 2u);
			minimal[index] = static_cast<uint32_t>(rank);
			finalKeys[t] = keys[index];
		}
	}

	// ---------------------------------------------------------------- placement (MinimizerSeeder.cpp 444-474)

	__global__ void scatterCountsKernel(size_t unique, const uint32_t* minimal, const uint32_t* counts, const uint32_t* keys,
		uint32_t* countByMinimal, uint32_t* kmerByMinimal)
	{
		GRID_STRIDE(j, unique)
		{
			const uint32_t m = minimal[j];
			countByMinimal[m] = counts[j];
			kmerByMinimal[m] = keys[j];
		}
	}

	__global__ void segmentHeadKernel(size_t unique, const uint32_t* groupStart, uint32_t* segment)
	{
		GRID_STRIDE(j, unique) if (j > 0) segment[groupStart[j]] = static_cast<uint32_t>(j);
	}

	// Record i of group j (stable order r = i - groupStart[j]) goes to start(m_j) + count_j - 1 - r,
	// which is where the upstream decrementing second pass puts the r-th arrival of that k-mer.
	__global__ void placeKernel(size_t n, const uint32_t* segment, const uint32_t* groupStart, const uint32_t* minimal,
		const uint32_t* counts, const uint32_t* startByMinimal, const uint64_t* sortedValues, uint64_t* placed)
	{
		GRID_STRIDE(i, n)
		{
			const uint32_t j = segment[i];
			const uint32_t r = static_cast<uint32_t>(i) - groupStart[j];
			placed[startByMinimal[minimal[j]] + counts[j] - 1 - r] = sortedValues[i];
		}
	}

	struct MaxOp
	{
		__device__ __forceinline__ uint32_t operator()(uint32_t a, uint32_t b) const { return a > b ? a : b; }
	};

	// ---------------------------------------------------------------- memory helpers

	// G7 (CUDA Best Practices "memory management": avoid cudaMalloc/cudaFree in the hot path). Device blocks released
	// by a bucket are kept and handed to the next bucket (best fit) instead of cudaFree + cudaMalloc; all are freed
	// after the last bucket. Only allocation timing changes, the computation is the same. GA_GPUIDX_CACHE=0 disables it.
	// Every caller holds gpuMutex.
	struct DeviceCache
	{
		bool enabled = true;
		std::unordered_map<void*, size_t> sizes;            // live and cached blocks
		std::vector<std::pair<size_t, void*>> idle;         // cached (size, pointer)
		size_t idleBytes = 0, liveBytes = 0, peakLiveBytes = 0;
		uint64_t hits = 0, misses = 0;
		uint64_t mallocBytes = 0, freedBytes = 0; // cumulative, for the device-use statistic without cudaMemGetInfo
		size_t idleSizeOf(void* p) { return sizes.at(p); }
		void flush()
		{
			for (auto& block : idle) { CK(cudaFree(block.second)); sizes.erase(block.second); freedBytes += block.first; }
			idle.clear();
			idleBytes = 0;
		}
		void* get(size_t bytes, bool mayFail)
		{
			bytes = std::max<size_t>(bytes, 1);
			if (enabled)
			{
				// Best fit among blocks no larger than 2x the request (+1 MiB): a small request must not pin a large block.
				size_t best = idle.size();
				const size_t limit = 2 * bytes + (size_t(1) << 20);
				for (size_t i = 0; i < idle.size(); i++)
				{
					if (idle[i].first >= bytes && idle[i].first <= limit && (best == idle.size() || idle[i].first < idle[best].first)) best = i;
				}
				if (best != idle.size())
				{
					void* pointer = idle[best].second;
					idleBytes -= idle[best].first;
					liveBytes += idle[best].first;
					peakLiveBytes = std::max(peakLiveBytes, liveBytes);
					idle.erase(idle.begin() + best);
					hits++;
					if (ReviewHook::poison()) { CK(cudaMemset(pointer, 0x5A, idleSizeOf(pointer))); CK(cudaDeviceSynchronize()); }
					return pointer;
				}
			}
			misses++;
			// Idle blocks smaller than this request belong to a smaller bucket's layout: return them before allocating.
			for (size_t i = 0; i < idle.size();)
			{
				if (idle[i].first < bytes)
				{
					CK(cudaFree(idle[i].second));
					sizes.erase(idle[i].second);
					freedBytes += idle[i].first;
					idleBytes -= idle[i].first;
					idle[i] = idle.back();
					idle.pop_back();
				}
				else i++;
			}
			void* pointer = nullptr;
			if (cudaMalloc(&pointer, bytes) != cudaSuccess)
			{
				cudaGetLastError();
				flush();   // cached blocks may be the reason: give them back and retry once
				if (cudaMalloc(&pointer, bytes) != cudaSuccess)
				{
					cudaGetLastError();
					if (mayFail) return nullptr;
					std::fprintf(stderr, "GPUIDX cudaMalloc of %zu bytes failed\n", bytes);
					std::abort();
				}
			}
			sizes[pointer] = bytes;
			liveBytes += bytes;
			peakLiveBytes = std::max(peakLiveBytes, liveBytes);
			mallocBytes += bytes;
			if (ReviewHook::poison()) { CK(cudaMemset(pointer, 0xA5, bytes)); CK(cudaDeviceSynchronize()); }
			return pointer;
		}
		void put(void* pointer)
		{
			if (pointer == nullptr) return;
			auto found = sizes.find(pointer);
			if (found == sizes.end()) { CK(cudaFree(pointer)); return; }
			liveBytes -= found->second;
			if (!enabled)
			{
				CK(cudaFree(pointer));
				freedBytes += found->second;
				sizes.erase(found);
				return;
			}
			// Keep at most one bucket's working set (the peak of live bytes) cached; free the rest.
			if (idleBytes + found->second > peakLiveBytes)
			{
				CK(cudaFree(pointer));
				freedBytes += found->second;
				sizes.erase(found);
				return;
			}
			idle.emplace_back(found->second, pointer);
			idleBytes += found->second;
		}
	} deviceCache;

	template <typename T>
	T* deviceAlloc(size_t count)
	{
		return static_cast<T*>(deviceCache.get(std::max<size_t>(count, 1) * sizeof(T), false));
	}

	// Allocation that may fail (returns nullptr and clears the error).
	template <typename T>
	T* tryDeviceAlloc(size_t count)
	{
		return static_cast<T*>(deviceCache.get(std::max<size_t>(count, 1) * sizeof(T), true));
	}

	struct DeviceArena
	{
		std::vector<void*> pointers;
		template <typename T> T* add(T* pointer) { pointers.push_back(pointer); return pointer; }
		void release()
		{
			for (void* pointer : pointers) deviceCache.put(pointer);
			pointers.clear();
		}
	};

	// G7: pinned staging for the startPos / kmerCheck results. Before, they were copied straight into freshly allocated
	// pageable sdsl arrays inside the GPU lock (nsys: 2.32 GB at 3.7 GB/s). Now the D2H goes to a reusable pinned
	// buffer inside the lock and the copy into the sink arrays happens after the lock is released. Two slots: the
	// previous bucket may still be copying out of its slot.
	struct PinnedPool
	{
		struct Slot { uint64_t* data = nullptr; size_t words = 0; bool busy = false; };
		std::mutex mutex;
		std::condition_variable changed;
		Slot slots[2];
		Slot* acquire(size_t words)
		{
			std::unique_lock<std::mutex> lock(mutex);
			Slot* slot = nullptr;
			changed.wait(lock, [&]() { for (auto& s : slots) if (!s.busy) { slot = &s; return true; } return false; });
			slot->busy = true;
			lock.unlock();
			if (slot->words < words)
			{
				if (slot->data != nullptr) CK(cudaFreeHost(slot->data));
				const size_t grown = words + words / 4;
				CK(cudaMallocHost(&slot->data, grown * sizeof(uint64_t)));
				slot->words = grown;
			}
			if (ReviewHook::poison()) std::memset(slot->data, 0xC3, slot->words * sizeof(uint64_t));
			return slot;
		}
		void release(Slot* slot)
		{
			std::lock_guard<std::mutex> lock(mutex);
			slot->busy = false;
			changed.notify_all();
		}
		void freeAll()
		{
			std::lock_guard<std::mutex> lock(mutex);
			for (auto& s : slots) if (s.data != nullptr && !s.busy) { CK(cudaFreeHost(s.data)); s.data = nullptr; s.words = 0; }
		}
	} pinnedPool;
	std::atomic<size_t> bucketsExpected { 0 }, bucketsDone { 0 };

	size_t upload(const uint64_t* hostWords, unsigned width, size_t first, size_t count, uint64_t* deviceWords)
	{
		const size_t wordBegin = first * width / 64;
		const size_t wordEnd = ((first + count) * width + 63) / 64;
		const size_t bytes = (wordEnd - wordBegin) * sizeof(uint64_t);
		CK(cudaMemcpy(deviceWords, hostWords + wordBegin, bytes, cudaMemcpyHostToDevice));
		return bytes;
	}

	size_t chunkWords(unsigned width)
	{
		return (kChunk * width + 63) / 64 + 1;
	}

	// Device use = (total - free) measured once in the capacity plan + bytes cudaMalloc'ed - bytes cudaFree'd since.
	// G7: avoids two more cudaMemGetInfo calls per bucket inside the lock (nsys: 8.5 ms each under contention).
	size_t planUsedBytes = 0;
	uint64_t planMallocBytes = 0, planFreedBytes = 0;
	void notePlan(size_t freeBytes, size_t totalBytes)
	{
		planUsedBytes = totalBytes - freeBytes;
		planMallocBytes = deviceCache.mallocBytes;
		planFreedBytes = deviceCache.freedBytes;
	}
	void noteDeviceUse(GpuIndex::Stats& stats)
	{
		const size_t used = planUsedBytes + (deviceCache.mallocBytes - planMallocBytes) - (deviceCache.freedBytes - planFreedBytes);
		stats.deviceUsedPeakBytes = std::max(stats.deviceUsedPeakBytes, used);
	}

	template <typename T>
	void appendBytes(std::string& out, const T& value)
	{
		out.append(reinterpret_cast<const char*>(&value), sizeof(T));
	}

	// ---------------------------------------------------------------- multi-batch grouping (bucket larger than device memory)

	size_t groupMultiBatch(const uint64_t* keyWords, unsigned keyWidth, const uint64_t* posWords, unsigned posWidth, size_t n,
		size_t capacity, size_t selectTemp, uint64_t* sortedPos, uint32_t* uniqueKeys, uint32_t* counts, GpuIndex::Stats& stats)
	{
		const unsigned shift = keyWidth > 16 ? keyWidth - 16 : 0;
		auto step = Clock::now();
		DeviceArena arena;
		uint32_t* keysA = arena.add(deviceAlloc<uint32_t>(capacity));
		uint32_t* keysB = arena.add(deviceAlloc<uint32_t>(capacity));
		uint64_t* valuesA = arena.add(deviceAlloc<uint64_t>(capacity));
		uint64_t* valuesB = arena.add(deviceAlloc<uint64_t>(capacity));
		uint64_t* keyStage = arena.add(deviceAlloc<uint64_t>(chunkWords(keyWidth)));
		uint64_t* posStage = arena.add(deviceAlloc<uint64_t>(chunkWords(posWidth)));
		long long* deviceCount = arena.add(deviceAlloc<long long>(1));
		uint32_t* chunkKeys = arena.add(deviceAlloc<uint32_t>(kChunk));
		uint64_t* chunkValues = arena.add(deviceAlloc<uint64_t>(kChunk));
		char* chunkFlags = arena.add(deviceAlloc<char>(kChunk));
		size_t sortTemp = 0, rleTemp = 0;
		{
			cub::DoubleBuffer<uint32_t> keyQuery(nullptr, nullptr);
			cub::DoubleBuffer<uint64_t> valueQuery(nullptr, nullptr);
			CK(cub::DeviceRadixSort::SortPairs(nullptr, sortTemp, keyQuery, valueQuery, int(capacity), 0, int(keyWidth)));
			CK(cub::DeviceRunLengthEncode::Encode(nullptr, rleTemp, (uint32_t*)nullptr, (uint32_t*)nullptr, (uint32_t*)nullptr, (long long*)nullptr, int(capacity)));
		}
		const size_t tempBytes = std::max({sortTemp, rleTemp, selectTemp});
		void* temp = arena.add(deviceAlloc<char>(tempBytes));
		noteDeviceUse(stats);
		stats.planMs += msSince(step);

		// Histogram of the top 16 key bits, then greedy key ranges that fit the capacity.
		step = Clock::now();
		std::vector<uint32_t> batchLow, batchHigh;
		std::vector<size_t> batchCount;
		{
			unsigned long long* deviceHistogram = deviceAlloc<unsigned long long>(kBins);
			CK(cudaMemset(deviceHistogram, 0, kBins * sizeof(unsigned long long)));
			for (size_t first = 0; first < n; first += kChunk)
			{
				const size_t count = std::min(kChunk, n - first);
				const auto copyStart = Clock::now();
				stats.h2dBytes += upload(keyWords, keyWidth, first, count, keyStage);
				stats.h2dMs += msSince(copyStart);
				histogramKernel<<<gridFor(count), kThreads>>>(keyStage, keyWidth, count, shift, deviceHistogram);
				CK(cudaGetLastError());
			}
			std::vector<unsigned long long> histogram(kBins);
			CK(cudaMemcpy(histogram.data(), deviceHistogram, kBins * sizeof(unsigned long long), cudaMemcpyDeviceToHost));
			deviceCache.put(deviceHistogram);
			size_t current = 0, total = 0;
			uint32_t low = 0;
			for (uint32_t bin = 0; bin < kBins; bin++)
			{
				const size_t inBin = histogram[bin];
				total += inBin;
				if (inBin > capacity)
				{
					std::fprintf(stderr, "GPUIDX key bin %u has %zu records, more than capacity %zu\n", bin, inBin, capacity);
					std::abort();
				}
				if (current + inBin > capacity)
				{
					batchLow.push_back(low);
					batchHigh.push_back(bin);
					batchCount.push_back(current);
					low = bin;
					current = 0;
				}
				current += inBin;
			}
			batchLow.push_back(low);
			batchHigh.push_back(uint32_t(kBins));
			batchCount.push_back(current);
			if (total != n)
			{
				std::fprintf(stderr, "GPUIDX histogram total %zu differs from n %zu\n", total, n);
				std::abort();
			}
		}
		stats.histMs = msSince(step);

		size_t outRecords = 0, outUnique = 0;
		for (size_t batch = 0; batch < batchCount.size(); batch++)
		{
			const size_t batchRecords = batchCount[batch];
			if (batchRecords == 0) continue;
			stats.batches += 1;
			size_t filled = 0;
			for (size_t first = 0; first < n; first += kChunk)
			{
				const size_t count = std::min(kChunk, n - first);
				const auto copyStart = Clock::now();
				stats.h2dBytes += upload(keyWords, keyWidth, first, count, keyStage);
				stats.h2dBytes += upload(posWords, posWidth, first, count, posStage);
				stats.h2dMs += msSince(copyStart);
				const auto unpackStart = Clock::now();
				unpackFlagKernel<<<gridFor(count), kThreads>>>(keyStage, keyWidth, posStage, posWidth, count, shift,
					batchLow[batch], batchHigh[batch], chunkKeys, chunkValues, chunkFlags);
				CK(cudaGetLastError());
				long long selectedKeys = 0, selectedValues = 0;
				size_t selectBytes = tempBytes;
				CK(cub::DeviceSelect::Flagged(temp, selectBytes, chunkKeys, chunkFlags, keysA + filled, deviceCount, int(count)));
				CK(cudaMemcpy(&selectedKeys, deviceCount, sizeof(long long), cudaMemcpyDeviceToHost));
				selectBytes = tempBytes;
				CK(cub::DeviceSelect::Flagged(temp, selectBytes, chunkValues, chunkFlags, valuesA + filled, deviceCount, int(count)));
				CK(cudaMemcpy(&selectedValues, deviceCount, sizeof(long long), cudaMemcpyDeviceToHost));
				if (selectedKeys != selectedValues || filled + size_t(selectedKeys) > batchRecords)
				{
					std::fprintf(stderr, "GPUIDX selection mismatch keys=%lld values=%lld filled=%zu batch=%zu\n",
						selectedKeys, selectedValues, filled, batchRecords);
					std::abort();
				}
				filled += size_t(selectedKeys);
				stats.unpackMs += msSince(unpackStart);
			}
			if (filled != batchRecords)
			{
				std::fprintf(stderr, "GPUIDX batch filled %zu of %zu records\n", filled, batchRecords);
				std::abort();
			}
			step = Clock::now();
			cub::DoubleBuffer<uint32_t> keys(keysA, keysB);
			cub::DoubleBuffer<uint64_t> values(valuesA, valuesB);
			size_t sortBytes = tempBytes;
			CK(cub::DeviceRadixSort::SortPairs(temp, sortBytes, keys, values, int(batchRecords), 0, int(keyWidth)));
			CK(cudaDeviceSynchronize());
			stats.sortMs += msSince(step);
			step = Clock::now();
			uint32_t* runKeys = keys.Alternate();
			uint32_t* runCounts = reinterpret_cast<uint32_t*>(values.Alternate());
			size_t rleBytes = tempBytes;
			CK(cub::DeviceRunLengthEncode::Encode(temp, rleBytes, keys.Current(), runKeys, runCounts, deviceCount, int(batchRecords)));
			long long runs = 0;
			CK(cudaMemcpy(&runs, deviceCount, sizeof(long long), cudaMemcpyDeviceToHost));
			stats.rleMs += msSince(step);
			step = Clock::now();
			CK(cudaMemcpy(sortedPos + outRecords, values.Current(), batchRecords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(uniqueKeys + outUnique, runKeys, size_t(runs) * sizeof(uint32_t), cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(counts + outUnique, runCounts, size_t(runs) * sizeof(uint32_t), cudaMemcpyDeviceToHost));
			stats.d2hMs += msSince(step);
			stats.d2hBytes += batchRecords * sizeof(uint64_t) + size_t(runs) * 2 * sizeof(uint32_t);
			outRecords += batchRecords;
			outUnique += size_t(runs);
		}
		if (outRecords != n)
		{
			std::fprintf(stderr, "GPUIDX produced %zu of %zu records\n", outRecords, n);
			std::abort();
		}
		step = Clock::now();
		arena.release();
		stats.freeMs += msSince(step);
		return outUnique;
	}
}

namespace GpuIndex
{
	void init(size_t expectedBuckets)
	{
		bucketsExpected = expectedBuckets;
		bucketsDone = 0;
		if (const char* cache = std::getenv("GA_GPUIDX_CACHE")) deviceCache.enabled = std::strcmp(cache, "0") != 0;
		const auto start = Clock::now();
		CK(cudaSetDevice(0));
		CK(cudaFree(nullptr));
		cudaDeviceProp properties;
		CK(cudaGetDeviceProperties(&properties, 0));
		size_t freeBytes = 0, totalBytes = 0;
		CK(cudaMemGetInfo(&freeBytes, &totalBytes));
		const char* pipeline = std::getenv("GA_GPU_PIPELINE");
		std::fprintf(stderr, "GPUIDX init device=\"%s\" cc=%d.%d total_mib=%zu used_mib_after_context=%zu pipeline=%s cache=%d init_ms=%.3f\n",
			properties.name, properties.major, properties.minor, totalBytes >> 20, (totalBytes - freeBytes) >> 20,
			pipeline ? pipeline : "full", deviceCache.enabled ? 1 : 0, msSince(start));
	}

	bool registerHost(const void* pointer, size_t bytes)
	{
		if (pointer == nullptr || bytes == 0) return false;
		if (cudaHostRegister(const_cast<void*>(pointer), bytes, cudaHostRegisterDefault) != cudaSuccess)
		{
			cudaGetLastError();
			return false;
		}
		return true;
	}

	void unregisterHost(const void* pointer)
	{
		if (cudaHostUnregister(const_cast<void*>(pointer)) != cudaSuccess) cudaGetLastError();
	}

	Result processBucketImpl(const uint64_t* keyWords, unsigned keyWidth, const uint64_t* posWords, unsigned posWidth, size_t n,
		unsigned startPosWidth, uint64_t* positionsWords, Sink& sink,
		uint64_t* sortedPos, uint32_t* uniqueKeys, uint32_t* counts, Stats& stats)
	{
		stats = Stats{};
		const auto callStart = Clock::now();
		GA_RANGE_PUSH("gpu_lock_wait");
		std::unique_lock<std::mutex> lock(gpuMutex);
		GA_RANGE_POP();
		GA_RANGE("gpu_process_bucket");
		stats.waitMs = msSince(callStart);
		if (n == 0) return Result{0, false};
		if (keyWidth == 0 || keyWidth > 32 || posWidth == 0 || posWidth > 64 || n >= (size_t(1) << 32) || startPosWidth == 0 || startPosWidth > 64)
		{
			std::fprintf(stderr, "GPUIDX unsupported input key_width=%u pos_width=%u n=%zu start_width=%u\n", keyWidth, posWidth, n, startPosWidth);
			std::abort();
		}
		const char* pipelineEnv = std::getenv("GA_GPU_PIPELINE");
		const bool wantFull = pipelineEnv == nullptr || std::strcmp(pipelineEnv, "group") != 0;
		auto step = Clock::now();

		// Capacity: 24 bytes per record for the sort double buffers + temp storage + staging.
		size_t freeBytes = 0, totalBytes = 0;
		CK(cudaMemGetInfo(&freeBytes, &totalBytes));
		notePlan(freeBytes, totalBytes);
		freeBytes += deviceCache.idleBytes; // cached blocks are reused (or flushed by an allocation that does not fit)
		const size_t stagingBytes = (chunkWords(keyWidth) + chunkWords(posWidth)) * sizeof(uint64_t);
		const size_t chunkSelectBytes = kChunk * (sizeof(uint32_t) + sizeof(uint64_t) + sizeof(char));
		size_t selectTemp = 0;
		CK(cub::DeviceSelect::Flagged(nullptr, selectTemp, (uint64_t*)nullptr, (char*)nullptr, (uint64_t*)nullptr, (long long*)nullptr, int(kChunk)));
		const size_t fixedBytes = kMarginBytes + stagingBytes + chunkSelectBytes + selectTemp + kBins * sizeof(unsigned long long);
		if (freeBytes <= fixedBytes + (size_t(64) << 20))
		{
			std::fprintf(stderr, "GPUIDX not enough device memory: free=%zu\n", freeBytes);
			std::abort();
		}
		size_t capacity = std::min<size_t>((freeBytes - fixedBytes) / 24, INT_MAX);
		size_t sortTemp = 0, rleTemp = 0;
		for (int iteration = 0; iteration < 4; iteration++)
		{
			cub::DoubleBuffer<uint32_t> keyQuery(nullptr, nullptr);
			cub::DoubleBuffer<uint64_t> valueQuery(nullptr, nullptr);
			CK(cub::DeviceRadixSort::SortPairs(nullptr, sortTemp, keyQuery, valueQuery, int(capacity), 0, int(keyWidth)));
			CK(cub::DeviceRunLengthEncode::Encode(nullptr, rleTemp, (uint32_t*)nullptr, (uint32_t*)nullptr, (uint32_t*)nullptr, (long long*)nullptr, int(capacity)));
			const size_t temp = std::max(sortTemp, rleTemp);
			capacity = std::min<size_t>((freeBytes - fixedBytes - std::min(temp, freeBytes - fixedBytes)) / 24, INT_MAX);
		}
		if (const char* limit = std::getenv("GA_GPU_MAX_RECORDS"))
		{
			capacity = std::min<size_t>(capacity, std::strtoull(limit, nullptr, 10));
		}
		capacity = std::max<size_t>(capacity, 1);
		stats.capacity = capacity;
		stats.planMs = msSince(step);

		if (n > capacity)
		{
			const size_t unique = groupMultiBatch(keyWords, keyWidth, posWords, posWidth, n, capacity, selectTemp, sortedPos, uniqueKeys, counts, stats);
			stats.totalMs = msSince(callStart);
			return Result{unique, false};
		}

		// ------------------------------------------------ single batch: upload, unpack, stable sort, run-length encode
		step = Clock::now();
		DeviceArena arena;
		// n + 1: keys.Current() later holds startByMinimal (unique + 1 <= n + 1 entries).
		uint32_t* keysA = arena.add(deviceAlloc<uint32_t>(n + 1));
		uint32_t* keysB = arena.add(deviceAlloc<uint32_t>(n + 1));
		uint64_t* valuesA = arena.add(deviceAlloc<uint64_t>(n));
		uint64_t* valuesB = arena.add(deviceAlloc<uint64_t>(n));
		uint64_t* keyStage = arena.add(deviceAlloc<uint64_t>(chunkWords(keyWidth)));
		uint64_t* posStage = arena.add(deviceAlloc<uint64_t>(chunkWords(posWidth)));
		long long* deviceCount = arena.add(deviceAlloc<long long>(1));
		{
			cub::DoubleBuffer<uint32_t> keyQuery(nullptr, nullptr);
			cub::DoubleBuffer<uint64_t> valueQuery(nullptr, nullptr);
			CK(cub::DeviceRadixSort::SortPairs(nullptr, sortTemp, keyQuery, valueQuery, int(n), 0, int(keyWidth)));
			CK(cub::DeviceRunLengthEncode::Encode(nullptr, rleTemp, (uint32_t*)nullptr, (uint32_t*)nullptr, (uint32_t*)nullptr, (long long*)nullptr, int(n)));
		}
		size_t tempBytes = std::max(sortTemp, rleTemp);
		void* temp = arena.add(deviceAlloc<char>(tempBytes));
		noteDeviceUse(stats);
		stats.planMs += msSince(step);
		stats.batches = 1;
		for (size_t first = 0; first < n; first += kChunk)
		{
			const size_t count = std::min(kChunk, n - first);
			const auto copyStart = Clock::now();
			stats.h2dBytes += upload(keyWords, keyWidth, first, count, keyStage);
			stats.h2dBytes += upload(posWords, posWidth, first, count, posStage);
			stats.h2dMs += msSince(copyStart);
			const auto unpackStart = Clock::now();
			unpackKernel<<<gridFor(count), kThreads>>>(keyStage, keyWidth, posStage, posWidth, count, keysA + first, valuesA + first);
			CK(cudaGetLastError());
			CK(cudaDeviceSynchronize());
			stats.unpackMs += msSince(unpackStart);
		}
		step = Clock::now();
		cub::DoubleBuffer<uint32_t> keys(keysA, keysB);
		cub::DoubleBuffer<uint64_t> values(valuesA, valuesB);
		size_t sortBytes = tempBytes;
		CK(cub::DeviceRadixSort::SortPairs(temp, sortBytes, keys, values, int(n), 0, int(keyWidth)));
		CK(cudaDeviceSynchronize());
		stats.sortMs = msSince(step);
		step = Clock::now();
		uint32_t* runKeys = keys.Alternate();
		uint32_t* runCountsWide = reinterpret_cast<uint32_t*>(values.Alternate());
		size_t rleBytes = tempBytes;
		CK(cub::DeviceRunLengthEncode::Encode(temp, rleBytes, keys.Current(), runKeys, runCountsWide, deviceCount, int(n)));
		long long runsSigned = 0;
		CK(cudaMemcpy(&runsSigned, deviceCount, sizeof(long long), cudaMemcpyDeviceToHost));
		const size_t unique = size_t(runsSigned);
		stats.rleMs = msSince(step);

		// ------------------------------------------------ full pipeline needs ~48 bytes per distinct key more
		step = Clock::now();
		std::vector<uint64_t> domain(kLevels), levelWordCount(kLevels), levelWordOffset(kLevels + 1, 0);
		{
			// boomphf::mphf constructor + setup(), same expressions and types.
			const uint64_t nelem = unique;
			const uint64_t hashDomain = size_t(ceil(double(nelem) * kGamma));
			const double probaCollision = 1.0 - pow(((kGamma * (double)nelem - 1) / (kGamma * (double)nelem)), nelem - 1);
			for (int level = 0; level < kLevels; level++)
			{
				domain[level] = (((uint64_t)(hashDomain * pow(probaCollision, level)) + 63) / 64) * 64;
				if (domain[level] == 0) domain[level] = 64;
				levelWordCount[level] = 1 + domain[level] / 64; // bitVector(n): _nchar = 1 + n/64
				levelWordOffset[level + 1] = levelWordOffset[level] + levelWordCount[level];
			}
		}
		const size_t totalLevelWords = levelWordOffset[kLevels];
		const size_t maxLevelWords = *std::max_element(levelWordCount.begin(), levelWordCount.end());
		bool full = wantFull;
		DeviceArena uniqueArena;
		uint32_t *countsD = nullptr, *activeA = nullptr, *activeB = nullptr, *minimal = nullptr, *countByMinimal = nullptr,
			*kmerByMinimal = nullptr, *groupStart = nullptr, *finalKeysD = nullptr;
		uint8_t* settleLevel = nullptr;
		uint64_t *settlePos = nullptr, *levelWords = nullptr, *wordPrefix = nullptr, *popcounts = nullptr, *levelWordOffsetD = nullptr,
			*packedStart = nullptr, *packedKmer = nullptr;
		unsigned long long *seen = nullptr, *collision = nullptr, *levelTotal = nullptr;
		char* keepFlags = nullptr;
		unsigned int* errorFlag = nullptr;
		void* uniqueTemp = nullptr;
		size_t uniqueTempBytes = 0;
		if (full)
		{
			size_t selectBytesQuery = 0, scanBytesQuery = 0, scanMaxBytesQuery = 0, scanSumBytesQuery = 0;
			CK(cub::DeviceSelect::Flagged(nullptr, selectBytesQuery, (uint32_t*)nullptr, (char*)nullptr, (uint32_t*)nullptr, (long long*)nullptr, int(unique)));
			CK(cub::DeviceScan::ExclusiveScan(nullptr, scanBytesQuery, (uint64_t*)nullptr, (uint64_t*)nullptr, cub::Sum(), uint64_t(0), int(maxLevelWords)));
			CK(cub::DeviceScan::InclusiveScan(nullptr, scanMaxBytesQuery, (uint32_t*)nullptr, (uint32_t*)nullptr, MaxOp(), int(n)));
			CK(cub::DeviceScan::ExclusiveSum(nullptr, scanSumBytesQuery, (uint32_t*)nullptr, (uint32_t*)nullptr, int(unique + 1)));
			uniqueTempBytes = std::max({selectBytesQuery, scanBytesQuery, scanMaxBytesQuery, scanSumBytesQuery});
			// Reuse the sort temp storage when it is large enough.
			if (uniqueTempBytes <= tempBytes) uniqueTemp = temp;
			bool ok = true;
			auto get = [&](auto*& pointer, size_t count)
			{
				using T = std::remove_reference_t<decltype(*pointer)>;
				if (!ok) return;
				pointer = tryDeviceAlloc<T>(count);
				if (pointer == nullptr) ok = false;
				else uniqueArena.add(pointer);
			};
			get(countsD, unique);
			get(activeA, unique);
			get(activeB, unique);
			get(keepFlags, unique);
			get(settleLevel, unique);
			get(settlePos, unique);
			get(minimal, unique);
			get(countByMinimal, unique + 1);
			get(kmerByMinimal, unique);
			get(groupStart, unique);
			get(levelWords, totalLevelWords);
			get(wordPrefix, totalLevelWords);
			get(popcounts, maxLevelWords);
			get(seen, maxLevelWords);
			get(collision, maxLevelWords);
			get(levelWordOffsetD, size_t(kLevels));
			get(levelTotal, size_t(1));
			get(errorFlag, size_t(1));
			get(finalKeysD, unique);
			get(packedStart, packedWords(unique + 1, startPosWidth));
			get(packedKmer, packedWords(unique, keyWidth));
			if (ok && uniqueTemp == nullptr)
			{
				char* extra = nullptr;
				get(extra, uniqueTempBytes);
				uniqueTemp = extra;
			}
			if (!ok)
			{
				uniqueArena.release();
				full = false;
				std::fprintf(stderr, "GPUIDX full pipeline does not fit for n=%zu unique=%zu: grouping only\n", n, unique);
			}
		}
		noteDeviceUse(stats);
		stats.planMs += msSince(step);

		if (!full)
		{
			step = Clock::now();
			CK(cudaMemcpy(sortedPos, values.Current(), n * sizeof(uint64_t), cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(uniqueKeys, runKeys, unique * sizeof(uint32_t), cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(counts, runCountsWide, unique * sizeof(uint32_t), cudaMemcpyDeviceToHost));
			stats.d2hMs += msSince(step);
			stats.d2hBytes += n * sizeof(uint64_t) + unique * 2 * sizeof(uint32_t);
			step = Clock::now();
			arena.release();
			stats.freeMs += msSince(step);
			stats.totalMs = msSince(callStart);
			return Result{unique, false};
		}
		stats.fullPipeline = 1;

		// ------------------------------------------------ BBHash-identical MPHF over the sorted distinct keys
		step = Clock::now();
		CK(cudaMemcpy(countsD, runCountsWide, unique * sizeof(uint32_t), cudaMemcpyDeviceToDevice));
		CK(cudaMemcpy(levelWordOffsetD, levelWordOffset.data(), kLevels * sizeof(uint64_t), cudaMemcpyHostToDevice));
		CK(cudaMemset(levelWords, 0, totalLevelWords * sizeof(uint64_t)));
		CK(cudaMemset(settleLevel, kUnsettled, unique));
		CK(cudaMemset(errorFlag, 0, sizeof(unsigned int)));
		iotaKernel<<<gridFor(unique), kThreads>>>(activeA, unique);
		CK(cudaGetLastError());
		size_t active = unique;
		uint64_t offset = 0;
		for (int level = 0; level < kLevels; level++)
		{
			uint64_t* words = levelWords + levelWordOffset[level];
			const size_t wordCount = levelWordCount[level];
			// The last level is the final hash (getLevel stops at _nb_levels - 1): its bitset stays empty.
			if (level < kLevels - 1 && active > 0)
			{
				CK(cudaMemset(seen, 0, wordCount * sizeof(unsigned long long)));
				CK(cudaMemset(collision, 0, wordCount * sizeof(unsigned long long)));
				mphfInsertKernel<<<gridFor(active), kThreads>>>(activeA, active, runKeys, level, domain[level], seen, collision, settlePos);
				CK(cudaGetLastError());
				andNotKernel<<<gridFor(wordCount), kThreads>>>(words, seen, collision, wordCount);
				CK(cudaGetLastError());
				mphfClassifyKernel<<<gridFor(active), kThreads>>>(activeA, active, settlePos, words, level, settleLevel, keepFlags);
				CK(cudaGetLastError());
				size_t selectBytes = uniqueTempBytes;
				CK(cub::DeviceSelect::Flagged(uniqueTemp, selectBytes, activeA, keepFlags, activeB, deviceCount, int(active)));
				long long kept = 0;
				CK(cudaMemcpy(&kept, deviceCount, sizeof(long long), cudaMemcpyDeviceToHost));
				active = size_t(kept);
				std::swap(activeA, activeB);
			}
			// bitVector::build_ranks(offset): exclusive prefix of popcounts starting at offset.
			popcountKernel<<<gridFor(wordCount), kThreads>>>(words, wordCount, popcounts);
			CK(cudaGetLastError());
			size_t scanBytes = uniqueTempBytes;
			CK(cub::DeviceScan::ExclusiveScan(uniqueTemp, scanBytes, popcounts, wordPrefix + levelWordOffset[level], cub::Sum(), offset, int(wordCount)));
			levelTotalKernel<<<1, 1>>>(words, wordPrefix + levelWordOffset[level], wordCount, levelTotal);
			CK(cudaGetLastError());
			unsigned long long total = 0;
			CK(cudaMemcpy(&total, levelTotal, sizeof(total), cudaMemcpyDeviceToHost));
			offset = total;
		}
		const uint64_t lastBitsetRank = offset;
		stats.finalHashKeys = active;
		mphfRankKernel<<<gridFor(unique), kThreads>>>(unique, settleLevel, settlePos, levelWords, wordPrefix, levelWordOffsetD, minimal, errorFlag);
		CK(cudaGetLastError());
		if (active > 0)
		{
			mphfFinalKernel<<<gridFor(active), kThreads>>>(activeA, active, runKeys, lastBitsetRank, unique, minimal, finalKeysD, errorFlag);
			CK(cudaGetLastError());
		}
		CK(cudaDeviceSynchronize());
		stats.mphfMs = msSince(step);

		// ------------------------------------------------ startPos, kmerCheck and positions in upstream order
		step = Clock::now();
		CK(cudaMemset(countByMinimal, 0, (unique + 1) * sizeof(uint32_t)));
		scatterCountsKernel<<<gridFor(unique), kThreads>>>(unique, minimal, countsD, runKeys, countByMinimal, kmerByMinimal);
		CK(cudaGetLastError());
		uint32_t* startByMinimal = keys.Current(); // sorted keys are no longer needed (runKeys hold the distinct keys)
		uint32_t* segment = keys.Alternate();      // reused after the scans below, see order
		size_t scanBytes = uniqueTempBytes;
		// startByMinimal must not alias runKeys (= keys.Alternate()); keys.Current() is free after the RLE.
		CK(cub::DeviceScan::ExclusiveSum(uniqueTemp, scanBytes, countByMinimal, startByMinimal, int(unique + 1)));
		scanBytes = uniqueTempBytes;
		CK(cub::DeviceScan::ExclusiveSum(uniqueTemp, scanBytes, countsD, groupStart, int(unique)));
		uint32_t checkTotal = 0;
		CK(cudaMemcpy(&checkTotal, startByMinimal + unique, sizeof(uint32_t), cudaMemcpyDeviceToHost));
		unsigned int error = 0;
		CK(cudaMemcpy(&error, errorFlag, sizeof(unsigned int), cudaMemcpyDeviceToHost));
		if (error != 0 || checkTotal != n)
		{
			std::fprintf(stderr, "GPUIDX mphf/placement check failed: error=%u total=%u n=%zu\n", error, checkTotal, n);
			std::abort();
		}
		// startByMinimal occupies keys.Current() [0, unique]; segment ids need n entries: put them in keys.Alternate()
		// now that runKeys (distinct keys) were consumed by the MPHF, kmerByMinimal and the final keys.
		CK(cudaMemset(segment, 0, n * sizeof(uint32_t)));
		segmentHeadKernel<<<gridFor(unique), kThreads>>>(unique, groupStart, segment);
		CK(cudaGetLastError());
		// Inclusive max-scan in place is not guaranteed by CUB; the second value buffer is free (counts copied to countsD).
		uint32_t* segmentScanned = reinterpret_cast<uint32_t*>(values.Alternate());
		scanBytes = uniqueTempBytes;
		CK(cub::DeviceScan::InclusiveScan(uniqueTemp, scanBytes, segment, segmentScanned, MaxOp(), int(n)));
		// placed values: keys.Alternate() is 4n bytes (too small); use valuesB-equivalent space after moving segment ids.
		CK(cudaMemcpy(segment, segmentScanned, n * sizeof(uint32_t), cudaMemcpyDeviceToDevice));
		uint64_t* placed = values.Alternate();
		placeKernel<<<gridFor(n), kThreads>>>(n, segment, groupStart, minimal, countsD, startByMinimal, values.Current(), placed);
		CK(cudaGetLastError());
		CK(cudaDeviceSynchronize());
		stats.placeMs = msSince(step);

		// ------------------------------------------------ sdsl packing
		step = Clock::now();
		const size_t positionWords = packedWords(n, posWidth);
		const size_t startWords = packedWords(unique + 1, startPosWidth);
		const size_t kmerWords = packedWords(unique, keyWidth);
		uint64_t* packedPositions = values.Current(); // sorted values were consumed by placeKernel
		packKernel<uint64_t><<<gridFor(positionWords), kThreads>>>(placed, n, posWidth, packedPositions, positionWords);
		CK(cudaGetLastError());
		packKernel<uint32_t><<<gridFor(startWords), kThreads>>>(startByMinimal, unique + 1, startPosWidth, packedStart, startWords);
		CK(cudaGetLastError());
		packKernel<uint32_t><<<gridFor(kmerWords), kThreads>>>(kmerByMinimal, unique, keyWidth, packedKmer, kmerWords);
		CK(cudaGetLastError());
		CK(cudaDeviceSynchronize());
		stats.packMs = msSince(step);

		// ------------------------------------------------ results to host
		step = Clock::now();
		uint64_t* startHost = nullptr;
		uint64_t* kmerHost = nullptr;
		PinnedPool::Slot* slot = nullptr;
		CK(cudaMemcpy(positionsWords, packedPositions, positionWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
		if (deviceCache.enabled)
		{
			slot = pinnedPool.acquire(startWords + kmerWords);
			CK(cudaMemcpy(slot->data, packedStart, startWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(slot->data + startWords, packedKmer, kmerWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
		}
		else
		{
			sink.allocate(unique, &startHost, &kmerHost);
			CK(cudaMemcpy(startHost, packedStart, startWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
			CK(cudaMemcpy(kmerHost, packedKmer, kmerWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
		}
		std::vector<uint64_t> levelWordsHost(totalLevelWords), wordPrefixHost(totalLevelWords);
		std::vector<uint32_t> finalKeysHost(active);
		CK(cudaMemcpy(levelWordsHost.data(), levelWords, totalLevelWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
		CK(cudaMemcpy(wordPrefixHost.data(), wordPrefix, totalLevelWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
		if (active > 0) CK(cudaMemcpy(finalKeysHost.data(), finalKeysD, active * sizeof(uint32_t), cudaMemcpyDeviceToHost));
		stats.d2hMs += msSince(step);
		stats.d2hBytes += (positionWords + startWords + kmerWords + 2 * totalLevelWords) * sizeof(uint64_t) + active * sizeof(uint32_t);

		step = Clock::now();
		uniqueArena.release();
		arena.release();
		stats.freeMs += msSince(step);
		lock.unlock();
		if (slot != nullptr)
		{
			// Outside the lock: allocate the sink arrays (first touch) and copy out of the pinned slot.
			step = Clock::now();
			if (ReviewHook::mut("earlyrelease")) { pinnedPool.release(slot); std::this_thread::sleep_for(std::chrono::milliseconds(ReviewHook::num("GA_REVIEW_COPYOUT_DELAY_MS"))); }
			sink.allocate(unique, &startHost, &kmerHost);
			std::memcpy(startHost, slot->data, startWords * sizeof(uint64_t));
			std::memcpy(kmerHost, slot->data + startWords, kmerWords * sizeof(uint64_t));
			if (!ReviewHook::mut("earlyrelease")) pinnedPool.release(slot);
			stats.copyOutMs = msSince(step);
		}

		// ------------------------------------------------ boomphf::mphf::save() byte layout (outside the lock)
		std::string bytes;
		bytes.reserve(64 + totalLevelWords * 8 + totalLevelWords + active * 16);
		appendBytes(bytes, kGamma);
		appendBytes(bytes, int(kLevels));
		appendBytes(bytes, lastBitsetRank);
		appendBytes(bytes, uint64_t(unique));
		for (int level = 0; level < kLevels; level++)
		{
			const uint64_t size = domain[level];
			const uint64_t nchar = levelWordCount[level];
			appendBytes(bytes, size);
			appendBytes(bytes, nchar);
			bytes.append(reinterpret_cast<const char*>(levelWordsHost.data() + levelWordOffset[level]), nchar * sizeof(uint64_t));
			const size_t rankCount = (nchar + 7) / 8; // build_ranks(): one sample per 512 bits
			appendBytes(bytes, rankCount);
			for (size_t block = 0; block < rankCount; block++) appendBytes(bytes, wordPrefixHost[levelWordOffset[level] + block * 8]);
		}
		appendBytes(bytes, size_t(active));
		for (size_t t = 0; t < active; t++)
		{
			appendBytes(bytes, uint64_t(finalKeysHost[t]));
			appendBytes(bytes, uint64_t(t));
		}
		sink.locator(bytes.data(), bytes.size());
		stats.totalMs = msSince(callStart);
		return Result{unique, true};
	}

	Result processBucket(const uint64_t* keyWords, unsigned keyWidth, const uint64_t* posWords, unsigned posWidth, size_t n,
		unsigned startPosWidth, uint64_t* positionsWords, Sink& sink,
		uint64_t* sortedPos, uint32_t* uniqueKeys, uint32_t* counts, Stats& stats)
	{
		const Result result = processBucketImpl(keyWords, keyWidth, posWords, posWidth, n, startPosWidth, positionsWords, sink, sortedPos, uniqueKeys, counts, stats);
		stats.cacheHits = deviceCache.hits;
		stats.cacheMisses = deviceCache.misses;
		if (bucketsExpected > 0 && ++bucketsDone == bucketsExpected)
		{
			// Last bucket: give the cached device blocks and pinned slots back.
			std::lock_guard<std::mutex> lock(gpuMutex);
			deviceCache.flush();
			pinnedPool.freeAll();
		}
		return result;
	}
}
