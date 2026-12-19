#include "GpuMinimizer.h"
#include "GaNvtx.h"

#include <cub/cub.cuh>
#include <cuda_runtime.h>

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <cstring>
#include <cstdlib>

#include <thread>
#include <chrono>
namespace ReviewHook {
	inline bool mut(const char* name) { const char* m = std::getenv("GA_REVIEW_MUT"); return m != nullptr && std::strstr(m, name) != nullptr; }
	inline long num(const char* name) { const char* v = std::getenv(name); return v ? std::atol(v) : 0; }
	inline bool poison() { return num("GA_REVIEW_POISON") != 0; }
}
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <vector>

#define MCK(call) do { cudaError_t e_ = (call); if (e_ != cudaSuccess) { \
	std::fprintf(stderr, "GPUMIN CUDA error %s at %s:%d: %s\n", #call, __FILE__, __LINE__, cudaGetErrorString(e_)); \
	std::abort(); } } while (0)

namespace
{
	using Clock = std::chrono::steady_clock;
	double msSince(Clock::time_point start) { return std::chrono::duration<double, std::milli>(Clock::now() - start).count(); }

	constexpr unsigned kTile = 1024;          // kmer end positions per tile (one block iteration)
	constexpr unsigned kBlock = 256;
	constexpr unsigned kPer = kTile / kBlock; // consecutive positions per thread (keeps output in position order)
	constexpr unsigned kMaxWindow = 32;
	constexpr unsigned kMaxBuckets = 256;
	constexpr uint64_t kMaxChunkRecords = uint64_t(1) << 26;
	constexpr size_t kMarginBytes = size_t(512) << 20;

	struct Params
	{
		const uint64_t* seq;
		const uint64_t* invalid;
		const uint64_t* slotStart;
		const uint32_t* slotRank;
		const uint32_t* slotDinode;
		const uint8_t* slotMinOffset;
		uint64_t length;
		unsigned k;
		unsigned window;
		unsigned halo;      // realWindow - 1
		unsigned posWidth;
		unsigned buckets;
	};

	__device__ __forceinline__ uint64_t readBits64(const uint64_t* words, uint64_t bitOffset)
	{
		const uint64_t word = bitOffset >> 6;
		const unsigned shift = bitOffset & 63;
		uint64_t value = __ldg(words + word) >> shift;
		if (shift != 0) value |= __ldg(words + word + 1) << (64 - shift);
		return value;
	}

	// MinimizerSeeder.cpp hash() (naml.us inverse-of-a-hash-function), identical arithmetic.
	__device__ __forceinline__ uint64_t hashKmer(uint64_t key)
	{
		key = (~key) + (key << 21);
		key = key ^ (key >> 24);
		key = (key + (key << 3)) + (key << 8);
		key = key ^ (key >> 14);
		key = (key + (key << 2)) + (key << 4);
		key = key ^ (key >> 28);
		key = key + (key << 31);
		return key;
	}

	// Stream stores the first base in the lowest bits; upstream k-mers have the first base most significant.
	__device__ __forceinline__ uint32_t kmerAt(const uint64_t* seq, uint64_t firstChar, unsigned k)
	{
		uint64_t x = readBits64(seq, firstChar * 2) & ((uint64_t(1) << (2 * k)) - 1);
		x = __brevll(x);
		x = ((x >> 1) & 0x5555555555555555ULL) | ((x & 0x5555555555555555ULL) << 1);
		return static_cast<uint32_t>(x >> (64 - 2 * k));
	}

	// One block iteration handles a tile of kTile k-mer end positions. Hashes (tile + halo on both sides) and
	// window minima are staged in shared memory; global reads of the 2-bit stream are coalesced (consecutive threads
	// read consecutive positions, i.e. the same or adjacent words). kEmit=false: count records per tile and per bucket.
	// kEmit=true: write records (key << posWidth | dinode << 6 | offset) and bucket ids at tileOffsets, position order.
	template <bool kEmit>
	__global__ void __launch_bounds__(kBlock) minimizerKernel(Params p, uint64_t tileBegin, uint64_t tileEnd, uint32_t* tileCounts,
		const uint32_t* tileOffsets, unsigned long long* bucketCounts, uint64_t* records, uint8_t* bucketIds)
	{
		__shared__ uint64_t sHash[kTile + 2 * kMaxWindow];
		__shared__ uint64_t sMin[kTile + kMaxWindow];
		__shared__ uint32_t sKmer[kTile];
		__shared__ uint8_t sValid[kTile + kMaxWindow];
		__shared__ unsigned sBucket[kMaxBuckets];
		using BlockScan = cub::BlockScan<unsigned, kBlock>;
		__shared__ typename BlockScan::TempStorage scanStorage;

		for (unsigned b = threadIdx.x; b < p.buckets; b += kBlock) sBucket[b] = 0;
		const unsigned halo = p.halo;
		const uint64_t windowMask = (uint64_t(1) << p.window) - 1;
		for (uint64_t tile = tileBegin + blockIdx.x; tile < tileEnd; tile += gridDim.x)
		{
			const int64_t t0 = static_cast<int64_t>(tile * kTile);
			for (unsigned i = threadIdx.x; i < kTile + 2 * halo; i += kBlock)
			{
				const int64_t q = t0 - halo + i;
				uint64_t hash = 0;
				uint32_t kmer = 0;
				if (q >= static_cast<int64_t>(p.k) - 1 && q < static_cast<int64_t>(p.length))
				{
					kmer = kmerAt(p.seq, static_cast<uint64_t>(q - p.k + 1), p.k);
					hash = hashKmer(kmer);
				}
				sHash[i] = hash;
				if (i >= halo && i < halo + kTile) sKmer[i - halo] = kmer;
			}
			__syncthreads();
			for (unsigned i = threadIdx.x; i < kTile + halo; i += kBlock)
			{
				const int64_t e = t0 + i;
				bool valid = e >= static_cast<int64_t>(p.window) - 1 && e < static_cast<int64_t>(p.length);
				if (valid) valid = (readBits64(p.invalid, static_cast<uint64_t>(e - p.window + 1)) & windowMask) == 0;
				uint64_t minimum = ~uint64_t(0);
				if (valid) for (unsigned r = 0; r <= halo; r++) minimum = min(minimum, sHash[i + r]);
				sMin[i] = minimum;
				sValid[i] = valid;
			}
			__syncthreads();
			unsigned count = 0;
			uint64_t myRecords[kPer];
			uint8_t myBuckets[kPer];
			for (unsigned r = 0; r < kPer; r++)
			{
				const unsigned local = threadIdx.x * kPer + r;
				const uint64_t j = static_cast<uint64_t>(t0) + local;
				if (j >= p.length) break;
				const uint64_t hash = sHash[local + halo];
				bool minimizer = false;
				for (unsigned d = 0; d <= halo; d++)
				{
					if (sValid[local + d] && sMin[local + d] == hash) { minimizer = true; break; }
				}
				if (!minimizer) continue;
				const uint64_t word = j >> 6;
				const unsigned bit = j & 63;
				const uint64_t atOrBefore = __ldg(p.slotStart + word) & (bit == 63 ? ~uint64_t(0) : ((uint64_t(2) << bit) - 1));
				const uint64_t slot = __ldg(p.slotRank + word) + __popcll(atOrBefore) - 1;
				const uint64_t slotStart = atOrBefore != 0 ? word * 64 + 63 - __clzll(atOrBefore)
					: (word - 1) * 64 + 63 - __clzll(__ldg(p.slotStart + word - 1));
				const uint64_t remaining = j - slotStart;
				if (remaining < __ldg(p.slotMinOffset + slot)) continue;
				const uint32_t key = sKmer[local];
				const unsigned bucket = key % p.buckets;
				myRecords[count] = (uint64_t(key) << p.posWidth) | (uint64_t(__ldg(p.slotDinode + slot)) << 6) | remaining;
				myBuckets[count] = static_cast<uint8_t>(bucket);
				atomicAdd(&sBucket[bucket], 1u);
				count++;
			}
			unsigned prefix = 0, total = 0;
			BlockScan(scanStorage).ExclusiveSum(count, prefix, total);
			if (kEmit)
			{
				const uint64_t base = tileOffsets[tile - tileBegin] + prefix;
				for (unsigned r = 0; r < count; r++)
				{
					records[base + r] = myRecords[r];
					bucketIds[base + r] = myBuckets[r];
				}
			}
			else if (threadIdx.x == 0)
			{
				tileCounts[tile] = total;
			}
			__syncthreads();
		}
		__syncthreads();
		for (unsigned b = threadIdx.x; b < p.buckets; b += kBlock)
		{
			if (sBucket[b] != 0) atomicAdd(&bucketCounts[b], static_cast<unsigned long long>(sBucket[b]));
		}
	}

	struct PackEntry
	{
		uint64_t runStart;  // first record of the bucket in the partitioned chunk
		uint64_t count;
		uint64_t destBit;   // bit offset of the first element in the bucket's sdsl array
		uint64_t wordStart; // first output word of this bucket in the chunk's packed buffer
	};

	// One thread per output word (coalesced writes); gathers the elements overlapping the destination word.
	__global__ void packRunsKernel(const uint64_t* records, const PackEntry* table, unsigned buckets, uint64_t totalWords,
		unsigned shift, unsigned width, uint64_t* out)
	{
		const uint64_t mask = (uint64_t(1) << width) - 1;
		for (uint64_t w = blockIdx.x * uint64_t(blockDim.x) + threadIdx.x; w < totalWords; w += uint64_t(gridDim.x) * blockDim.x)
		{
			unsigned lo = 0, hi = buckets;
			while (hi - lo > 1)
			{
				const unsigned mid = (lo + hi) / 2;
				if (table[mid].wordStart <= w) lo = mid; else hi = mid;
			}
			const PackEntry entry = table[lo];
			const uint64_t bitBegin = (entry.destBit / 64 + (w - entry.wordStart)) * 64;
			const uint64_t bitEnd = bitBegin + 64;
			const uint64_t first = bitBegin > entry.destBit ? (bitBegin - entry.destBit) / width : 0;
			const uint64_t last = min(entry.count, (bitEnd - entry.destBit + width - 1) / width);
			uint64_t word = 0;
			for (uint64_t i = first; i < last; i++)
			{
				const uint64_t value = (records[entry.runStart + i] >> shift) & mask;
				const uint64_t offset = entry.destBit + i * width;
				if (offset >= bitBegin) word |= value << (offset - bitBegin);
				else word |= value >> (bitBegin - offset);
			}
			out[w] = word;
		}
	}

	__global__ void reviewSpinKernel(long long cycles) { const long long start = clock64(); while (clock64() - start < cycles) { } }

	template <typename T>
	T* deviceAlloc(size_t count)
	{
		T* pointer = nullptr;
		MCK(cudaMalloc(&pointer, std::max<size_t>(1, count) * sizeof(T)));
		if (ReviewHook::poison()) { MCK(cudaMemset(pointer, 0xA5, std::max<size_t>(1, count) * sizeof(T))); MCK(cudaDeviceSynchronize()); }
		return pointer;
	}

	template <typename T>
	T* upload(const T* host, size_t count, GpuMinimizer::Stats& stats)
	{
		T* device = deviceAlloc<T>(count);
		MCK(cudaMemcpy(device, host, count * sizeof(T), cudaMemcpyHostToDevice));
		stats.h2dBytes += count * sizeof(T);
		return device;
	}

	void trackPeak(GpuMinimizer::Stats& stats)
	{
		size_t freeBytes = 0, totalBytes = 0;
		MCK(cudaMemGetInfo(&freeBytes, &totalBytes));
		stats.deviceUsedPeakBytes = std::max<uint64_t>(stats.deviceUsedPeakBytes, totalBytes - freeBytes);
	}

	// GA_GPUMIN_PIPELINE=sync: G3 chunk loop (D2H and host merge after each chunk, GPU idle meanwhile).
	// Default (overlap, G7): packed output double-buffered; the D2H of chunk c runs on a second stream and the host merge
	// of chunk c on a merge thread while the GPU generates chunk c+1. The host allocation of the destination arrays also
	// moves to the merge thread. Merges still run in chunk order, so the output bytes are unchanged.
	bool overlapPipeline()
	{
		const char* text = std::getenv("GA_GPUMIN_PIPELINE");
		return text == nullptr || std::strcmp(text, "sync") != 0;
	}

	template <typename F>
	void parallelFor(size_t threads, size_t count, F function)
	{
		std::atomic<size_t> next { 0 };
		std::vector<std::thread> pool;
		for (size_t t = 0; t < std::min(std::max<size_t>(1, threads), count); t++)
		{
			pool.emplace_back([&]() { for (size_t i = next++; i < count; i = next++) function(i); });
		}
		for (auto& thread : pool) thread.join();
	}
}

namespace GpuMinimizer
{
	void generate(const StreamView& stream, unsigned k, unsigned windowSize, size_t buckets, unsigned keyWidth, unsigned posWidth,
		Sink& sink, size_t hostThreads, Stats& stats)
	{
		GA_RANGE("gpu_minimizer_generate");
		stats = Stats {};
		const auto callStart = Clock::now();
		if (k == 0 || k > 16 || windowSize < k || windowSize > kMaxWindow || buckets == 0 || buckets > kMaxBuckets || keyWidth + posWidth > 64)
		{
			std::fprintf(stderr, "GPUMIN unsupported parameters k=%u w=%u buckets=%zu widths=%u+%u\n", k, windowSize, buckets, keyWidth, posWidth);
			std::abort();
		}
		const uint64_t words64 = (stream.length + 63) / 64 + 1;
		const uint64_t seqWords = (stream.length + 31) / 32 + 1;
		const uint64_t tiles = (stream.length + kTile - 1) / kTile;

		// Resident stream (uploaded once; pageable source, touched while it was built).
		GA_RANGE_PUSH("gpu_min_upload");
		auto step = Clock::now();
		Params params {};
		params.seq = upload(stream.seq, seqWords, stats);
		params.invalid = upload(stream.invalid, words64, stats);
		params.slotStart = upload(stream.slotStart, words64, stats);
		params.slotRank = upload(stream.slotRank, words64, stats);
		params.slotDinode = upload(stream.slotDinode, stream.slots, stats);
		params.slotMinOffset = upload(stream.slotMinOffset, stream.slots, stats);
		params.length = stream.length;
		params.k = k;
		params.window = windowSize;
		params.halo = windowSize - k;
		params.posWidth = posWidth;
		params.buckets = static_cast<unsigned>(buckets);
		stats.h2dMs = msSince(step);
		GA_RANGE_POP();

		int device = 0, smCount = 0, blocksPerSm = 0;
		MCK(cudaGetDevice(&device));
		MCK(cudaDeviceGetAttribute(&smCount, cudaDevAttrMultiProcessorCount, device));
		MCK(cudaOccupancyMaxActiveBlocksPerMultiprocessor(&blocksPerSm, minimizerKernel<true>, kBlock, 0));
		const unsigned grid = static_cast<unsigned>(std::max(1, smCount * blocksPerSm));

		// Counting pass: records per tile and per bucket (exact host allocation, chunk planning).
		GA_RANGE_PUSH("gpu_min_count");
		step = Clock::now();
		uint32_t* tileCounts = deviceAlloc<uint32_t>(tiles);
		unsigned long long* bucketCounts = deviceAlloc<unsigned long long>(buckets);
		MCK(cudaMemset(bucketCounts, 0, buckets * sizeof(unsigned long long)));
		minimizerKernel<false><<<grid, kBlock>>>(params, 0, tiles, tileCounts, nullptr, bucketCounts, nullptr, nullptr);
		MCK(cudaGetLastError());
		std::vector<uint32_t> hostTileCounts(tiles);
		std::vector<unsigned long long> totals(buckets);
		MCK(cudaMemcpy(hostTileCounts.data(), tileCounts, tiles * sizeof(uint32_t), cudaMemcpyDeviceToHost));
		MCK(cudaMemcpy(totals.data(), bucketCounts, buckets * sizeof(unsigned long long), cudaMemcpyDeviceToHost));
		stats.countMs = msSince(step);
		GA_RANGE_POP();
		trackPeak(stats);

		const bool overlap = overlapPipeline();
		stats.overlap = overlap ? 1 : 0;
		step = Clock::now();
		std::vector<uint64_t> counts(totals.begin(), totals.end());
		std::vector<uint64_t*> keyDest(buckets), posDest(buckets);
		if (!overlap)
		{
			sink.allocate(counts.data(), keyDest.data(), posDest.data());
			stats.allocMs = msSince(step);
		}
		for (uint64_t c : counts) stats.records += c;

		// Chunk planning from free device memory.
		step = Clock::now();
		size_t freeBytes = 0, totalBytes = 0;
		MCK(cudaMemGetInfo(&freeBytes, &totalBytes));
		const size_t bytesPerRecord = 2 * sizeof(uint64_t) + 2 * sizeof(uint8_t) + (overlap ? 2 : 1) * ((keyWidth + posWidth + 7) / 8) + 2;
		if (freeBytes < kMarginBytes + (size_t(1) << 24) * bytesPerRecord)
		{
			std::fprintf(stderr, "GPUMIN not enough device memory (%zu MiB free)\n", freeBytes >> 20);
			std::abort();
		}
		uint64_t budget = std::min<uint64_t>(kMaxChunkRecords, (freeBytes - kMarginBytes) / bytesPerRecord);
		if (const char* forced = std::getenv("GA_GPUMIN_MAX_CHUNK_RECORDS")) budget = std::max<uint64_t>(kTile, std::min<uint64_t>(budget, std::strtoull(forced, nullptr, 10)));
		std::vector<uint64_t> chunkTileStart { 0 };
		uint64_t maxChunkRecords = 0, maxChunkTiles = 0, running = 0;
		for (uint64_t tile = 0; tile < tiles; tile++)
		{
			if (running + hostTileCounts[tile] > budget)
			{
				maxChunkRecords = std::max(maxChunkRecords, running);
				chunkTileStart.push_back(tile);
				running = 0;
			}
			running += hostTileCounts[tile];
		}
		maxChunkRecords = std::max(maxChunkRecords, running);
		chunkTileStart.push_back(tiles);
		for (size_t c = 0; c + 1 < chunkTileStart.size(); c++) maxChunkTiles = std::max(maxChunkTiles, chunkTileStart[c + 1] - chunkTileStart[c]);
		stats.chunks = chunkTileStart.size() - 1;
		stats.chunkRecords = maxChunkRecords;

		const unsigned endBit = buckets <= 1 ? 1 : 32 - __builtin_clz(static_cast<unsigned>(buckets - 1));
		const uint64_t maxKeyWords = (maxChunkRecords * keyWidth) / 64 + 2 * buckets + 2;
		const uint64_t maxPosWords = (maxChunkRecords * posWidth) / 64 + 2 * buckets + 2;
		uint64_t* records = deviceAlloc<uint64_t>(maxChunkRecords);
		uint64_t* recordsAlt = deviceAlloc<uint64_t>(maxChunkRecords);
		uint8_t* bucketIds = deviceAlloc<uint8_t>(maxChunkRecords);
		uint8_t* bucketIdsAlt = deviceAlloc<uint8_t>(maxChunkRecords);
		uint32_t* tileOffsets = deviceAlloc<uint32_t>(maxChunkTiles);
		uint64_t* packedKeys = deviceAlloc<uint64_t>(maxKeyWords);
		uint64_t* packedPos = deviceAlloc<uint64_t>(maxPosWords);
		uint64_t* packedKeys2 = overlap ? deviceAlloc<uint64_t>(maxKeyWords) : nullptr;
		uint64_t* packedPos2 = overlap ? deviceAlloc<uint64_t>(maxPosWords) : nullptr;
		PackEntry* table = deviceAlloc<PackEntry>(2 * buckets);
		size_t sortBytes = 0, scanBytes = 0;
		{
			cub::DoubleBuffer<uint8_t> keys(bucketIds, bucketIdsAlt);
			cub::DoubleBuffer<uint64_t> values(records, recordsAlt);
			MCK(cub::DeviceRadixSort::SortPairs(nullptr, sortBytes, keys, values, static_cast<int>(maxChunkRecords), 0, endBit));
			MCK(cub::DeviceScan::ExclusiveSum(nullptr, scanBytes, tileCounts, tileOffsets, static_cast<int>(maxChunkTiles)));
		}
		void* temp = deviceAlloc<char>(std::max(sortBytes, scanBytes));
		uint64_t* staging = nullptr;
		MCK(cudaMallocHost(&staging, (maxKeyWords + maxPosWords) * sizeof(uint64_t)));
		uint64_t* staging2 = nullptr;
		if (overlap) MCK(cudaMallocHost(&staging2, (maxKeyWords + maxPosWords) * sizeof(uint64_t)));
		trackPeak(stats);
		stats.planMs = msSince(step);

		std::vector<uint64_t> written(buckets, 0);
		std::vector<unsigned long long> chunkCounts(buckets);
		std::vector<PackEntry> hostTable(2 * buckets);
		if (overlap)
		{
			cudaStream_t copyStream;
			MCK(cudaStreamCreateWithFlags(&copyStream, cudaStreamNonBlocking));
			cudaEvent_t packDone[2], copyDone[2];
			for (int s = 0; s < 2; s++)
			{
				MCK(cudaEventCreateWithFlags(&packDone[s], cudaEventDisableTiming));
				MCK(cudaEventCreateWithFlags(&copyDone[s], cudaEventDisableTiming));
			}
			uint64_t* packedK[2] = { packedKeys, packedKeys2 };
			uint64_t* packedP[2] = { packedPos, packedPos2 };
			uint64_t* stage[2] = { staging, staging2 };
			struct Pending
			{
				size_t chunk;
				std::vector<PackEntry> table;
				uint64_t keyWords;
				std::vector<unsigned long long> counts;
			};
			std::mutex mergeMutex;
			std::condition_variable mergeChanged;
			std::deque<Pending> pending;
			bool issueDone = false;
			size_t mergedChunks = 0;
			double mergeBusyMs = 0, allocMs = 0;
			std::thread merger([&]()
			{
				// Destination arrays (exact sizes from the counting pass) are allocated here, overlapping the first chunks.
				const auto allocStart = Clock::now();
				sink.allocate(counts.data(), keyDest.data(), posDest.data());
				allocMs = msSince(allocStart);
				while (true)
				{
					Pending p;
					{
						std::unique_lock<std::mutex> lock(mergeMutex);
						mergeChanged.wait(lock, [&]() { return !pending.empty() || issueDone; });
						if (pending.empty()) break;
						p = std::move(pending.front());
						pending.pop_front();
					}
					MCK(cudaEventSynchronize(copyDone[p.chunk % 2]));
					if (long d = ReviewHook::num("GA_REVIEW_MERGE_DELAY_MS")) std::this_thread::sleep_for(std::chrono::milliseconds(d));
					const auto mergeStart = Clock::now();
					const uint64_t* base = stage[p.chunk % 2];
					parallelFor(hostThreads, buckets, [&](size_t b)
					{
						for (int part = 0; part < 2; part++)
						{
							const PackEntry& entry = p.table[part * buckets + b];
							if (entry.count == 0) continue;
							const unsigned width = part == 0 ? keyWidth : posWidth;
							uint64_t* dest = (part == 0 ? keyDest[b] : posDest[b]) + entry.destBit / 64;
							const uint64_t* source = base + (part == 0 ? 0 : p.keyWords) + entry.wordStart;
							const uint64_t words = (entry.destBit + entry.count * width - 1) / 64 - entry.destBit / 64 + 1;
							dest[0] |= source[0];
							if (words > 1) std::memcpy(dest + 1, source + 1, (words - 1) * sizeof(uint64_t));
						}
					});
					for (size_t b = 0; b < buckets; b++) written[b] += p.counts[b];
					mergeBusyMs += msSince(mergeStart);
					std::lock_guard<std::mutex> lock(mergeMutex);
					mergedChunks = p.chunk + 1;
					mergeChanged.notify_all();
				}
			});
			std::vector<uint64_t> issued(buckets, 0);
			double stallMs = 0;
			for (size_t c = 0; c + 1 < chunkTileStart.size(); c++)
			{
				const size_t slot = c % 2;
				const uint64_t tileBegin = chunkTileStart[c], tileEnd = chunkTileStart[c + 1];
				GA_RANGE("gpu_min_chunk");
				step = Clock::now();
				size_t bytes = std::max(sortBytes, scanBytes);
				MCK(cub::DeviceScan::ExclusiveSum(temp, bytes, tileCounts + tileBegin, tileOffsets, static_cast<int>(tileEnd - tileBegin)));
				MCK(cudaMemset(bucketCounts, 0, buckets * sizeof(unsigned long long)));
				minimizerKernel<true><<<grid, kBlock>>>(params, tileBegin, tileEnd, nullptr, tileOffsets, bucketCounts, records, bucketIds);
				MCK(cudaGetLastError());
				MCK(cudaMemcpy(chunkCounts.data(), bucketCounts, buckets * sizeof(unsigned long long), cudaMemcpyDeviceToHost));
				stats.genMs += msSince(step);
				uint64_t chunkTotal = 0;
				for (auto value : chunkCounts) chunkTotal += value;

				// Partition and pack stay on the legacy stream, in order; only the D2H moves to copyStream.
				step = Clock::now();
				cub::DoubleBuffer<uint8_t> keys(bucketIds, bucketIdsAlt);
				cub::DoubleBuffer<uint64_t> values(records, recordsAlt);
				bytes = std::max(sortBytes, scanBytes);
				MCK(cub::DeviceRadixSort::SortPairs(temp, bytes, keys, values, static_cast<int>(chunkTotal), 0, endBit));
				stats.partitionMs += msSince(step);

				step = Clock::now();
				uint64_t runStart = 0, keyWords = 0, posWords = 0;
				for (size_t b = 0; b < buckets; b++)
				{
					const uint64_t count = chunkCounts[b];
					PackEntry& keyEntry = hostTable[b];
					PackEntry& posEntry = hostTable[buckets + b];
					keyEntry = PackEntry { runStart, count, issued[b] * keyWidth, keyWords };
					posEntry = PackEntry { runStart, count, issued[b] * posWidth, posWords };
					if (count > 0)
					{
						keyWords += (keyEntry.destBit + count * keyWidth - 1) / 64 - keyEntry.destBit / 64 + 1;
						posWords += (posEntry.destBit + count * posWidth - 1) / 64 - posEntry.destBit / 64 + 1;
					}
					runStart += count;
				}
				MCK(cudaMemcpy(table, hostTable.data(), hostTable.size() * sizeof(PackEntry), cudaMemcpyHostToDevice));
				const unsigned packGrid = static_cast<unsigned>(std::min<uint64_t>(65535, (std::max(keyWords, posWords) + kBlock - 1) / kBlock + 1));
				// packedK/P[slot] were last read by the D2H of chunk c-2 (no-op for c < 2: the event was never recorded).
				if (!ReviewHook::mut("noevent")) MCK(cudaStreamWaitEvent(0, copyDone[slot], 0));
				if (keyWords > 0) packRunsKernel<<<packGrid, kBlock>>>(values.Current(), table, static_cast<unsigned>(buckets), keyWords, posWidth, keyWidth, packedK[slot]);
				if (posWords > 0) packRunsKernel<<<packGrid, kBlock>>>(values.Current(), table + buckets, static_cast<unsigned>(buckets), posWords, 0, posWidth, packedP[slot]);
				MCK(cudaGetLastError());
				MCK(cudaEventRecord(packDone[slot], 0));
				stats.packMs += msSince(step);

				// stage[slot] is free once chunk c-2 has been merged.
				step = Clock::now();
				{
					std::unique_lock<std::mutex> lock(mergeMutex);
					if (!ReviewHook::mut("nomergewait")) mergeChanged.wait(lock, [&]() { return mergedChunks + 1 >= c; });
				}
				stallMs += msSince(step);
				if (!ReviewHook::mut("nopackwait")) MCK(cudaStreamWaitEvent(copyStream, packDone[slot], 0));
				if (long us = ReviewHook::num("GA_REVIEW_COPY_DELAY_US")) { reviewSpinKernel<<<1, 1, 0, copyStream>>>((long long)us * 1700); MCK(cudaGetLastError()); }
				MCK(cudaMemcpyAsync(stage[slot], packedK[slot], keyWords * sizeof(uint64_t), cudaMemcpyDeviceToHost, copyStream));
				MCK(cudaMemcpyAsync(stage[slot] + keyWords, packedP[slot], posWords * sizeof(uint64_t), cudaMemcpyDeviceToHost, copyStream));
				MCK(cudaEventRecord(copyDone[slot], copyStream));
				stats.d2hBytes += (keyWords + posWords) * sizeof(uint64_t);
				{
					std::lock_guard<std::mutex> lock(mergeMutex);
					pending.push_back(Pending { c, hostTable, keyWords, chunkCounts });
					mergeChanged.notify_all();
				}
				for (size_t b = 0; b < buckets; b++) issued[b] += chunkCounts[b];
			}
			{
				std::lock_guard<std::mutex> lock(mergeMutex);
				issueDone = true;
				mergeChanged.notify_all();
			}
			step = Clock::now();
			merger.join();
			stallMs += msSince(step);
			MCK(cudaStreamSynchronize(copyStream));
			for (int s = 0; s < 2; s++)
			{
				MCK(cudaEventDestroy(packDone[s]));
				MCK(cudaEventDestroy(copyDone[s]));
			}
			MCK(cudaStreamDestroy(copyStream));
			stats.allocMs = allocMs;    // on the merge thread, overlapping the first chunks
			stats.mergeMs = mergeBusyMs; // merge thread busy time
			stats.d2hMs = stallMs;       // main thread waiting for the merge thread (copies themselves are asynchronous)
		}
		else
		for (size_t c = 0; c + 1 < chunkTileStart.size(); c++)
		{
			const uint64_t tileBegin = chunkTileStart[c], tileEnd = chunkTileStart[c + 1];
			GA_RANGE("gpu_min_chunk");
			step = Clock::now();
			size_t bytes = std::max(sortBytes, scanBytes);
			MCK(cub::DeviceScan::ExclusiveSum(temp, bytes, tileCounts + tileBegin, tileOffsets, static_cast<int>(tileEnd - tileBegin)));
			MCK(cudaMemset(bucketCounts, 0, buckets * sizeof(unsigned long long)));
			minimizerKernel<true><<<grid, kBlock>>>(params, tileBegin, tileEnd, nullptr, tileOffsets, bucketCounts, records, bucketIds);
			MCK(cudaGetLastError());
			MCK(cudaMemcpy(chunkCounts.data(), bucketCounts, buckets * sizeof(unsigned long long), cudaMemcpyDeviceToHost));
			stats.genMs += msSince(step);
			uint64_t chunkTotal = 0;
			for (auto value : chunkCounts) chunkTotal += value;

			step = Clock::now();
			cub::DoubleBuffer<uint8_t> keys(bucketIds, bucketIdsAlt);
			cub::DoubleBuffer<uint64_t> values(records, recordsAlt);
			bytes = std::max(sortBytes, scanBytes);
			MCK(cub::DeviceRadixSort::SortPairs(temp, bytes, keys, values, static_cast<int>(chunkTotal), 0, endBit));
			MCK(cudaDeviceSynchronize());
			stats.partitionMs += msSince(step);

			step = Clock::now();
			uint64_t runStart = 0, keyWords = 0, posWords = 0;
			for (size_t b = 0; b < buckets; b++)
			{
				const uint64_t count = chunkCounts[b];
				PackEntry& keyEntry = hostTable[b];
				PackEntry& posEntry = hostTable[buckets + b];
				keyEntry = PackEntry { runStart, count, written[b] * keyWidth, keyWords };
				posEntry = PackEntry { runStart, count, written[b] * posWidth, posWords };
				if (count > 0)
				{
					keyWords += (keyEntry.destBit + count * keyWidth - 1) / 64 - keyEntry.destBit / 64 + 1;
					posWords += (posEntry.destBit + count * posWidth - 1) / 64 - posEntry.destBit / 64 + 1;
				}
				runStart += count;
			}
			MCK(cudaMemcpy(table, hostTable.data(), hostTable.size() * sizeof(PackEntry), cudaMemcpyHostToDevice));
			const unsigned packGrid = static_cast<unsigned>(std::min<uint64_t>(65535, (std::max(keyWords, posWords) + kBlock - 1) / kBlock + 1));
			if (keyWords > 0) packRunsKernel<<<packGrid, kBlock>>>(values.Current(), table, static_cast<unsigned>(buckets), keyWords, posWidth, keyWidth, packedKeys);
			if (posWords > 0) packRunsKernel<<<packGrid, kBlock>>>(values.Current(), table + buckets, static_cast<unsigned>(buckets), posWords, 0, posWidth, packedPos);
			MCK(cudaGetLastError());
			MCK(cudaDeviceSynchronize());
			stats.packMs += msSince(step);

			step = Clock::now();
			MCK(cudaMemcpy(staging, packedKeys, keyWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
			MCK(cudaMemcpy(staging + keyWords, packedPos, posWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
			stats.d2hBytes += (keyWords + posWords) * sizeof(uint64_t);
			stats.d2hMs += msSince(step);

			// Merge into the destination arrays: the first word of a run may hold the previous chunk's last elements.
			step = Clock::now();
			parallelFor(hostThreads, buckets, [&](size_t b)
			{
				for (int part = 0; part < 2; part++)
				{
					const PackEntry& entry = hostTable[part * buckets + b];
					if (entry.count == 0) continue;
					const unsigned width = part == 0 ? keyWidth : posWidth;
					uint64_t* dest = (part == 0 ? keyDest[b] : posDest[b]) + entry.destBit / 64;
					const uint64_t* source = staging + (part == 0 ? 0 : keyWords) + entry.wordStart;
					const uint64_t words = (entry.destBit + entry.count * width - 1) / 64 - entry.destBit / 64 + 1;
					dest[0] |= source[0];
					if (words > 1) std::memcpy(dest + 1, source + 1, (words - 1) * sizeof(uint64_t));
				}
			});
			for (size_t b = 0; b < buckets; b++) written[b] += chunkCounts[b];
			stats.mergeMs += msSince(step);
		}
		for (size_t b = 0; b < buckets; b++)
		{
			if (written[b] != counts[b])
			{
				std::fprintf(stderr, "GPUMIN bucket %zu: counting pass %llu records, emit pass %llu\n", b, (unsigned long long)counts[b], (unsigned long long)written[b]);
				std::abort();
			}
		}

		step = Clock::now();
		MCK(cudaFreeHost(staging));
		if (staging2 != nullptr) MCK(cudaFreeHost(staging2));
		if (packedKeys2 != nullptr) MCK(cudaFree(packedKeys2));
		if (packedPos2 != nullptr) MCK(cudaFree(packedPos2));
		for (void* pointer : { (void*)params.seq, (void*)params.invalid, (void*)params.slotStart, (void*)params.slotRank, (void*)params.slotDinode,
			(void*)params.slotMinOffset, (void*)tileCounts, (void*)bucketCounts, (void*)records, (void*)recordsAlt, (void*)bucketIds, (void*)bucketIdsAlt,
			(void*)tileOffsets, (void*)packedKeys, (void*)packedPos, (void*)table, temp })
		{
			MCK(cudaFree(pointer));
		}
		stats.freeMs = msSince(step);
		stats.totalMs = msSince(callStart);
	}
}
