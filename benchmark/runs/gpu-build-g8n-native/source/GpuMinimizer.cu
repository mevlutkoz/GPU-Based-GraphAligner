#include "GpuMinimizer.h"
#include "GaNvtx.h"

#include <cub/cub.cuh>
#include <cuda_runtime.h>

#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <deque>
#include <mutex>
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

	// ---------------------------------------------------------------- G8 kernels (Aşama D)
	// Same rule and the same output order as minimizerKernel (G3/G7), measured against it (GA_GPUMIN_KERNEL).
	// D1: positions are processed striped (local = r * kBlock + threadIdx.x): every shared-memory access of a warp is 32
	//     consecutive elements, so the 8-way bank conflicts of the blocked layout (threadIdx.x * kPer + r) disappear.
	// D2/D3: the per-thread record arrays are indexed only with unrolled constant indices (registers, no local memory);
	//     the window test has no early exit (predicated compares, no divergence inside the test).
	// Order: within a tile, the candidate bits of the 32 positions of a warp in round r form one 32-bit ballot word
	//     (word index r * 8 + warp = local / 32), so the tile's words in index order are its positions in order; the
	//     output offset is the exclusive prefix of the word popcounts plus the popcount of the lower lanes.
	// D7: kK/kW != 0 compile the -x vg preset (k = 15, w = 20) with constant loop bounds; 0 = runtime parameters.
	constexpr unsigned kWords = kTile / 32;    // ballot words per tile
	constexpr unsigned kWarps = kBlock / 32;
	// The order argument (ballot word index r * kWarps + warp == local / 32) and the single-warp prefix scan need these.
	static_assert(kTile == kPer * kBlock, "a tile is kPer rounds of kBlock threads");
	static_assert(kBlock % 32 == 0, "whole warps");
	static_assert(kWords == 32, "one ballot word per lane of warp 0 in the prefix scan");

	template <unsigned kK, unsigned kW>
	struct Shape
	{
		__device__ __forceinline__ static unsigned k(const Params& p) { return kK != 0 ? kK : p.k; }
		__device__ __forceinline__ static unsigned window(const Params& p) { return kW != 0 ? kW : p.window; }
		__device__ __forceinline__ static unsigned halo(const Params& p) { return kK != 0 ? kW - kK : p.halo; }
	};

	__device__ __forceinline__ bool slotValue(const Params& p, uint64_t j, uint64_t& value)
	{
		const uint64_t word = j >> 6;
		const unsigned bit = j & 63;
		const uint64_t atOrBefore = __ldg(p.slotStart + word) & (bit == 63 ? ~uint64_t(0) : ((uint64_t(2) << bit) - 1));
		const uint64_t slot = __ldg(p.slotRank + word) + __popcll(atOrBefore) - 1;
		const uint64_t slotStart = atOrBefore != 0 ? word * 64 + 63 - __clzll(atOrBefore)
			: (word - 1) * 64 + 63 - __clzll(__ldg(p.slotStart + word - 1));
		const uint64_t remaining = j - slotStart;
		if (remaining < __ldg(p.slotMinOffset + slot)) return false;
		value = (uint64_t(__ldg(p.slotDinode + slot)) << 6) | remaining;
		return true;
	}

	// kEmit = false: candidate count per tile and per bucket; with flags != nullptr also the candidate bitmap (one bit per
	// position, 32-bit words in position order). kEmit = true: records in position order at tileOffsets.
	template <unsigned kK, unsigned kW, bool kEmit>
	__global__ void __launch_bounds__(kBlock) stripedKernel(Params p, uint64_t tileBegin, uint64_t tileEnd, uint32_t* tileCounts,
		uint32_t* flags, const uint32_t* tileOffsets, unsigned long long* bucketCounts, uint64_t* records, uint8_t* bucketIds)
	{
		__shared__ uint64_t sHash[kTile + 2 * kMaxWindow];
		__shared__ uint64_t sMin[kTile + kMaxWindow];
		__shared__ uint32_t sKmer[kTile];
		__shared__ uint8_t sValid[kTile + kMaxWindow];
		__shared__ unsigned sBucket[kMaxBuckets];
		__shared__ uint32_t sWord[kWords];
		__shared__ uint32_t sPrefix[kWords + 1];
		using S = Shape<kK, kW>;
		const unsigned k = S::k(p), window = S::window(p), halo = S::halo(p);
		const unsigned lane = threadIdx.x & 31, warp = threadIdx.x >> 5;
		for (unsigned b = threadIdx.x; b < p.buckets; b += kBlock) sBucket[b] = 0;
		const uint64_t windowMask = (uint64_t(1) << window) - 1;
		for (uint64_t tile = tileBegin + blockIdx.x; tile < tileEnd; tile += gridDim.x)
		{
			const int64_t t0 = static_cast<int64_t>(tile * kTile);
			for (unsigned i = threadIdx.x; i < kTile + 2 * halo; i += kBlock)
			{
				const int64_t q = t0 - halo + i;
				uint64_t hash = 0;
				uint32_t kmer = 0;
				if (q >= static_cast<int64_t>(k) - 1 && q < static_cast<int64_t>(p.length))
				{
					kmer = kmerAt(p.seq, static_cast<uint64_t>(q - k + 1), k);
					hash = hashKmer(kmer);
				}
				sHash[i] = hash;
				if (i >= halo && i < halo + kTile) sKmer[i - halo] = kmer;
			}
			__syncthreads();
			for (unsigned i = threadIdx.x; i < kTile + halo; i += kBlock)
			{
				const int64_t e = t0 + i;
				bool valid = e >= static_cast<int64_t>(window) - 1 && e < static_cast<int64_t>(p.length);
				if (valid) valid = (readBits64(p.invalid, static_cast<uint64_t>(e - window + 1)) & windowMask) == 0;
				uint64_t minimum = ~uint64_t(0);
				if (valid)
				{
					if (kK != 0)
					{
						#pragma unroll
						for (unsigned r = 0; r <= (kK != 0 ? kW - kK : 0); r++) minimum = min(minimum, sHash[i + r]);
					}
					else for (unsigned r = 0; r <= halo; r++) minimum = min(minimum, sHash[i + r]);
				}
				sMin[i] = minimum;
				sValid[i] = valid;
			}
			__syncthreads();
			uint64_t myRecord[kPer];
			#pragma unroll
			for (unsigned r = 0; r < kPer; r++)
			{
				const unsigned local = r * kBlock + threadIdx.x;
				const uint64_t j = static_cast<uint64_t>(t0) + local;
				bool candidate = false;
				myRecord[r] = 0;
				if (j < p.length)
				{
					const uint64_t hash = sHash[local + halo];
					bool minimizer = false;
					if (kK != 0)
					{
						#pragma unroll
						for (unsigned d = 0; d <= (kK != 0 ? kW - kK : 0); d++) minimizer |= (sValid[local + d] != 0) & (sMin[local + d] == hash);
					}
					else for (unsigned d = 0; d <= halo; d++) minimizer |= (sValid[local + d] != 0) & (sMin[local + d] == hash);
					uint64_t value = 0;
					if (minimizer && slotValue(p, j, value))
					{
						candidate = true;
						const uint32_t key = sKmer[local];
						atomicAdd(&sBucket[key % p.buckets], 1u);
						myRecord[r] = (uint64_t(key) << p.posWidth) | value;
					}
				}
				const uint32_t ballot = __ballot_sync(0xFFFFFFFFu, candidate);
				if (lane == 0) sWord[r * kWarps + warp] = ballot;
			}
			__syncthreads();
			if (warp == 0)
			{
				// Exclusive prefix of the 32 word popcounts (one word per lane), warp scan with shuffles.
				const unsigned count = __popc(sWord[lane]);
				unsigned inclusive = count;
				#pragma unroll
				for (unsigned offset = 1; offset < 32; offset <<= 1)
				{
					const unsigned other = __shfl_up_sync(0xFFFFFFFFu, inclusive, offset);
					if (lane >= offset) inclusive += other;
				}
				sPrefix[lane] = inclusive - count;
				if (lane == 31) sPrefix[kWords] = inclusive;
				if (!kEmit && flags != nullptr) flags[tile * kWords + lane] = sWord[lane];
			}
			__syncthreads();
			if (kEmit)
			{
				const uint64_t base = tileOffsets[tile - tileBegin];
				const uint32_t lower = (1u << lane) - 1;
				#pragma unroll
				for (unsigned r = 0; r < kPer; r++)
				{
					const unsigned w = r * kWarps + warp;
					const uint32_t word = sWord[w];
					if ((word >> lane) & 1)
					{
						const uint64_t at = base + sPrefix[w] + __popc(word & lower);
						records[at] = myRecord[r];
						bucketIds[at] = static_cast<uint8_t>((myRecord[r] >> p.posWidth) % p.buckets);
					}
				}
			}
			else if (threadIdx.x == 0)
			{
				tileCounts[tile] = sPrefix[kWords];
			}
			__syncthreads();
		}
		for (unsigned b = threadIdx.x; b < p.buckets; b += kBlock)
		{
			if (sBucket[b] != 0) atomicAdd(&bucketCounts[b], static_cast<unsigned long long>(sBucket[b]));
		}
	}

	// D4: emit from the candidate bitmap of the counting pass. No hashes or window minima are recomputed; only the flagged
	// positions read their k-mer (2 words of the 2-bit stream) and their slot.
	template <unsigned kK>
	__global__ void __launch_bounds__(kBlock) bitmapEmitKernel(Params p, uint64_t tileBegin, uint64_t tileEnd, const uint32_t* flags,
		const uint32_t* tileOffsets, unsigned long long* bucketCounts, uint64_t* records, uint8_t* bucketIds)
	{
		__shared__ unsigned sBucket[kMaxBuckets];
		__shared__ uint32_t sWord[kWords];
		__shared__ uint32_t sPrefix[kWords];
		const unsigned k = kK != 0 ? kK : p.k;
		const unsigned lane = threadIdx.x & 31, warp = threadIdx.x >> 5;
		for (unsigned b = threadIdx.x; b < p.buckets; b += kBlock) sBucket[b] = 0;
		for (uint64_t tile = tileBegin + blockIdx.x; tile < tileEnd; tile += gridDim.x)
		{
			if (warp == 0)
			{
				const uint32_t word = flags[tile * kWords + lane];
				const unsigned count = __popc(word);
				unsigned inclusive = count;
				#pragma unroll
				for (unsigned offset = 1; offset < 32; offset <<= 1)
				{
					const unsigned other = __shfl_up_sync(0xFFFFFFFFu, inclusive, offset);
					if (lane >= offset) inclusive += other;
				}
				sWord[lane] = word;
				sPrefix[lane] = inclusive - count;
			}
			__syncthreads();
			const uint64_t base = tileOffsets[tile - tileBegin];
			const uint32_t lower = (1u << lane) - 1;
			#pragma unroll
			for (unsigned r = 0; r < kPer; r++)
			{
				const unsigned w = r * kWarps + warp;
				const uint32_t word = sWord[w];
				if ((word >> lane) & 1)
				{
					const uint64_t j = tile * kTile + r * kBlock + threadIdx.x;
					const uint32_t key = kmerAt(p.seq, j - k + 1, k);
					uint64_t value = 0;
					slotValue(p, j, value); // flagged positions passed the same test in the counting pass
					const uint64_t at = base + sPrefix[w] + __popc(word & lower);
					const unsigned bucket = key % p.buckets;
					records[at] = (uint64_t(key) << p.posWidth) | value;
					bucketIds[at] = static_cast<uint8_t>(bucket);
					atomicAdd(&sBucket[bucket], 1u);
				}
			}
			__syncthreads();
		}
		for (unsigned b = threadIdx.x; b < p.buckets; b += kBlock)
		{
			if (sBucket[b] != 0) atomicAdd(&bucketCounts[b], static_cast<unsigned long long>(sBucket[b]));
		}
	}

	enum class KernelVariant { G7, Striped, Bitmap };
	KernelVariant kernelVariant()
	{
		const char* text = std::getenv("GA_GPUMIN_KERNEL");
		if (text == nullptr || std::strcmp(text, "bitmap") == 0) return KernelVariant::Bitmap;
		if (std::strcmp(text, "striped") == 0) return KernelVariant::Striped;
		if (std::strcmp(text, "g7") == 0) return KernelVariant::G7;
		std::fprintf(stderr, "GA_GPUMIN_KERNEL must be g7, striped or bitmap\n");
		std::abort();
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

	// G8 (A6/B3): device buffers with ownership. cudaErrorMemoryAllocation is recoverable (ok = false, error cleared);
	// any other error (e.g. a sticky error from an earlier fault) is fatal. The destructor frees everything, so every
	// return path (fallback, retry) leaves no device memory behind.
	struct DeviceBuffers
	{
		std::vector<void*> pointers;
		uint64_t bytes = 0;
		double mallocMs = 0;
		bool ok = true;
		uint64_t* peak; // shared process peak
		uint64_t* held; // shared bytes currently held by this call
		DeviceBuffers(uint64_t* held, uint64_t* peak) : peak(peak), held(held) {}
		// Test-only fault injection (GA_GPUMIN_FAULT_OOM=skip:count, armed at the start of every generate() call): after
		// `skip` device allocations, the next `count` report cudaErrorMemoryAllocation without calling the driver.
		static uint64_t& faultSkip() { static uint64_t value = 0; return value; }
		static uint64_t& faultCount() { static uint64_t value = 0; return value; }
		static void armFaults()
		{
			faultSkip() = faultCount() = 0;
			unsigned long long s = 0, c = 0;
			const char* text = std::getenv("GA_GPUMIN_FAULT_OOM");
			if (text != nullptr && std::sscanf(text, "%llu:%llu", &s, &c) == 2)
			{
				faultSkip() = s;
				faultCount() = c;
				std::fprintf(stderr, "GPUMIN test fault injection: skip=%llu count=%llu\n", s, c);
			}
		}
		static bool faultNext()
		{
			if (faultCount() > 0 && faultSkip() == 0) { faultCount()--; return true; }
			if (faultSkip() > 0) faultSkip()--;
			return false;
		}
		template <typename T>
		T* alloc(size_t count)
		{
			if (!ok) return nullptr;
			void* pointer = nullptr;
			const size_t size = std::max<size_t>(1, count) * sizeof(T);
			const auto start = Clock::now();
			const cudaError_t result = faultNext() ? cudaErrorMemoryAllocation : cudaMalloc(&pointer, size);
			mallocMs += msSince(start);
			if (result == cudaErrorMemoryAllocation) { cudaGetLastError(); ok = false; return nullptr; }
			MCK(result);
			pointers.push_back(pointer);
			bytes += size;
			*held += size;
			*peak = std::max(*peak, *held);
			return static_cast<T*>(pointer);
		}
		void releaseAll()
		{
			for (void* pointer : pointers) MCK(cudaFree(pointer));
			pointers.clear();
			*held -= bytes;
			bytes = 0;
			ok = true;
		}
		~DeviceBuffers() { releaseAll(); }
	};

	struct PinnedBuffers
	{
		std::vector<void*> pointers;
		uint64_t bytes = 0;
		double mallocMs = 0;
		bool ok = true;
		template <typename T>
		T* alloc(size_t count)
		{
			if (!ok) return nullptr;
			void* pointer = nullptr;
			const size_t size = std::max<size_t>(1, count) * sizeof(T);
			const auto start = Clock::now();
			const cudaError_t result = cudaMallocHost(&pointer, size);
			mallocMs += msSince(start);
			if (result == cudaErrorMemoryAllocation) { cudaGetLastError(); ok = false; return nullptr; }
			MCK(result);
			pointers.push_back(pointer);
			bytes += size;
			return static_cast<T*>(pointer);
		}
		void releaseAll()
		{
			for (void* pointer : pointers) MCK(cudaFreeHost(pointer));
			pointers.clear();
			bytes = 0;
			ok = true;
		}
		~PinnedBuffers() { releaseAll(); }
	};

	template <typename T>
	T* upload(DeviceBuffers& buffers, const T* host, size_t count, GpuMinimizer::Stats& stats)
	{
		T* device = buffers.alloc<T>(count);
		if (device == nullptr) return nullptr;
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

	// G8 (F3): device timeline from CUDA events. Every span is converted to milliseconds after the reference event, so
	// the union of busy intervals (GPU active time) and the copy/compute overlap can be computed without a profiler.
	enum SpanKind { kUpload = 0, kCount = 1, kGen = 2, kPartition = 3, kPack = 4, kD2h = 5, kKinds = 6 };
	struct Timeline
	{
		std::vector<cudaEvent_t> events;
		struct Span { int kind; cudaEvent_t begin, end; };
		std::vector<Span> spans;
		cudaEvent_t reference = nullptr;
		cudaEvent_t record(cudaStream_t stream)
		{
			cudaEvent_t event;
			MCK(cudaEventCreate(&event));
			MCK(cudaEventRecord(event, stream));
			events.push_back(event);
			if (reference == nullptr) reference = event;
			return event;
		}
		void add(int kind, cudaEvent_t begin, cudaEvent_t end) { spans.push_back(Span { kind, begin, end }); }
		static double unionLength(std::vector<std::pair<double, double>> intervals)
		{
			std::sort(intervals.begin(), intervals.end());
			double total = 0, start = 0, stop = -1;
			for (auto& interval : intervals)
			{
				if (interval.first > stop) { if (stop > start) total += stop - start; start = interval.first; stop = interval.second; }
				else stop = std::max(stop, interval.second);
			}
			if (stop > start) total += stop - start;
			return total;
		}
		void resolve(GpuMinimizer::Stats& stats)
		{
			if (events.empty()) return;
			MCK(cudaEventSynchronize(events.back()));
			for (auto& event : events) MCK(cudaEventSynchronize(event));
			double sums[kKinds] = {0, 0, 0, 0, 0, 0};
			std::vector<std::pair<double, double>> all, kernels, copies;
			double last = 0;
			for (auto& span : spans)
			{
				float a = 0, b = 0;
				MCK(cudaEventElapsedTime(&a, reference, span.begin));
				MCK(cudaEventElapsedTime(&b, reference, span.end));
				sums[span.kind] += b - a;
				all.emplace_back(a, b);
				if (span.kind == kD2h) copies.emplace_back(a, b);
				else if (span.kind != kUpload) kernels.emplace_back(a, b);
				last = std::max(last, double(b));
			}
			stats.eventUploadMs = sums[kUpload];
			stats.eventCountMs = sums[kCount];
			stats.eventGenMs = sums[kGen];
			stats.eventPartitionMs = sums[kPartition];
			stats.eventPackMs = sums[kPack];
			stats.eventD2hMs = sums[kD2h];
			stats.gpuWindowMs = last;
			stats.gpuBusyMs = unionLength(all);
			std::vector<std::pair<double, double>> both = kernels;
			both.insert(both.end(), copies.begin(), copies.end());
			stats.copyComputeOverlapMs = unionLength(kernels) + unionLength(copies) - unionLength(both);
			for (auto& event : events) MCK(cudaEventDestroy(event));
			events.clear();
			spans.clear();
			reference = nullptr;
		}
		~Timeline() { for (auto& event : events) cudaEventDestroy(event); }
	};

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

	// Merge of one packed chunk into the destination arrays: the first word of a run may hold the previous chunk's last
	// elements (OR), the rest is copied.
	void mergeChunk(const std::vector<PackEntry>& table, const uint64_t* base, uint64_t keyWords, size_t buckets, unsigned keyWidth,
		unsigned posWidth, const std::vector<uint64_t*>& keyDest, const std::vector<uint64_t*>& posDest, size_t hostThreads)
	{
		parallelFor(hostThreads, buckets, [&](size_t b)
		{
			for (int part = 0; part < 2; part++)
			{
				const PackEntry& entry = table[part * buckets + b];
				if (entry.count == 0) continue;
				const unsigned width = part == 0 ? keyWidth : posWidth;
				uint64_t* dest = (part == 0 ? keyDest[b] : posDest[b]) + entry.destBit / 64;
				const uint64_t* source = base + (part == 0 ? 0 : keyWords) + entry.wordStart;
				const uint64_t words = (entry.destBit + entry.count * width - 1) / 64 - entry.destBit / 64 + 1;
				// G8 (B2): a run starting on a word boundary owns its first word (assigned, so the destination need not be
				// zeroed); otherwise the word holds the tail of this bucket's previous run, written whole by an earlier merge
				// (merges run in chunk order), and the packed source has zeros below destBit % 64.
				if (entry.destBit % 64 == 0) dest[0] = source[0];
				else dest[0] |= source[0];
				if (words > 1) std::memcpy(dest + 1, source + 1, (words - 1) * sizeof(uint64_t));
			}
		});
	}

	// Per-chunk pack table (bit offsets in the destination arrays after `issued` records of every bucket).
	void buildTable(const std::vector<unsigned long long>& chunkCounts, const std::vector<uint64_t>& issued, size_t buckets, unsigned keyWidth,
		unsigned posWidth, std::vector<PackEntry>& hostTable, uint64_t& keyWords, uint64_t& posWords)
	{
		uint64_t runStart = 0;
		keyWords = 0;
		posWords = 0;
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
	}
}

namespace GpuMinimizer
{
	bool generate(const StreamView& stream, unsigned k, unsigned windowSize, size_t buckets, unsigned keyWidth, unsigned posWidth,
		Sink& sink, size_t hostThreads, Stats& stats)
	{
		GA_RANGE("gpu_minimizer_generate");
		stats = Stats {};
		const auto callStart = Clock::now();
		auto fail = [&](const char* reason)
		{
			stats.fallbackReason = reason;
			stats.totalMs = msSince(callStart);
			std::fprintf(stderr, "GPUMIN fallback reason=%s k=%u w=%u buckets=%zu widths=%u+%u\n", reason, k, windowSize, buckets, keyWidth, posWidth);
			return false;
		};
		// G8 (A5): unsupported parameters return false instead of aborting (GaMinimizer then generates on the CPU).
		if (k == 0 || k > 16 || windowSize < k || windowSize > kMaxWindow || buckets == 0 || buckets > kMaxBuckets || keyWidth == 0
			|| posWidth == 0 || keyWidth + posWidth > 64 || keyWidth < 2 * k)
		{
			return fail("unsupported_parameters");
		}
		const uint64_t words64 = (stream.length + 63) / 64 + 1;
		const uint64_t seqWords = (stream.length + 31) / 32 + 1;
		const uint64_t tiles = (stream.length + kTile - 1) / kTile;
		if (tiles == 0 || stream.slots == 0) return fail("empty_stream");

		uint64_t held = 0, peak = 0;
		DeviceBuffers::armFaults();
		Timeline timeline;
		// Resident stream (uploaded once; pageable source, touched while it was built).
		GA_RANGE_PUSH("gpu_min_upload");
		auto step = Clock::now();
		DeviceBuffers resident(&held, &peak);
		const cudaEvent_t uploadStart = timeline.record(0);
		Params params {};
		params.seq = upload(resident, stream.seq, seqWords, stats);
		if (resident.ok) params.invalid = upload(resident, stream.invalid, words64, stats);
		if (resident.ok) params.slotStart = upload(resident, stream.slotStart, words64, stats);
		if (resident.ok) params.slotRank = upload(resident, stream.slotRank, words64, stats);
		if (resident.ok) params.slotDinode = upload(resident, stream.slotDinode, stream.slots, stats);
		if (resident.ok) params.slotMinOffset = upload(resident, stream.slotMinOffset, stream.slots, stats);
		uint32_t* tileCounts = resident.alloc<uint32_t>(tiles);
		unsigned long long* bucketCounts = resident.alloc<unsigned long long>(buckets);
		timeline.add(kUpload, uploadStart, timeline.record(0));
		GA_RANGE_POP();
		if (!resident.ok) return fail("device_memory_stream");
		KernelVariant variant = kernelVariant();
		uint32_t* flags = nullptr;
		if (variant == KernelVariant::Bitmap)
		{
			flags = resident.alloc<uint32_t>(tiles * kWords);
			if (flags == nullptr)
			{
				resident.ok = true; // needed: alloc() cleared it; only the optional bitmap failed, the stream is resident
				variant = KernelVariant::Striped;
				std::fprintf(stderr, "GPUMIN degraded reason=bitmap_does_not_fit (%llu MiB): striped kernel without bitmap\n",
					(unsigned long long)(tiles * kWords * sizeof(uint32_t) >> 20));
			}
		}
		stats.kernelVariant = variant == KernelVariant::G7 ? 0 : variant == KernelVariant::Striped ? 1 : 2;
		params.length = stream.length;
		params.k = k;
		params.window = windowSize;
		params.halo = windowSize - k;
		params.posWidth = posWidth;
		params.buckets = static_cast<unsigned>(buckets);
		stats.h2dMs = msSince(step);

		int device = 0, smCount = 0;
		MCK(cudaGetDevice(&device));
		MCK(cudaDeviceGetAttribute(&smCount, cudaDevAttrMultiProcessorCount, device));
		// Persistent grid: as many resident blocks as the occupancy calculator allows for the kernel actually launched.
		auto gridOf = [&](const void* kernel)
		{
			int blocksPerSm = 0;
			MCK(cudaOccupancyMaxActiveBlocksPerMultiprocessor(&blocksPerSm, kernel, kBlock, 0));
			return static_cast<unsigned>(std::max(1, smCount * blocksPerSm));
		};
		const bool preset = k == 15 && windowSize == 20; // -x vg: compile-time specialised instances (D7)
		const void* countKernel = variant == KernelVariant::G7 ? (const void*)minimizerKernel<false>
			: preset ? (const void*)stripedKernel<15, 20, false> : (const void*)stripedKernel<0, 0, false>;
		const void* emitKernel = variant == KernelVariant::G7 ? (const void*)minimizerKernel<true>
			: variant == KernelVariant::Striped ? (preset ? (const void*)stripedKernel<15, 20, true> : (const void*)stripedKernel<0, 0, true>)
			: (preset ? (const void*)bitmapEmitKernel<15> : (const void*)bitmapEmitKernel<0>);
		const unsigned countGrid = gridOf(countKernel), emitGrid = gridOf(emitKernel);
		auto launchCount = [&](uint64_t tileBegin, uint64_t tileEnd)
		{
			if (variant == KernelVariant::G7) minimizerKernel<false><<<countGrid, kBlock>>>(params, tileBegin, tileEnd, tileCounts, nullptr, bucketCounts, nullptr, nullptr);
			else if (preset) stripedKernel<15, 20, false><<<countGrid, kBlock>>>(params, tileBegin, tileEnd, tileCounts, flags, nullptr, bucketCounts, nullptr, nullptr);
			else stripedKernel<0, 0, false><<<countGrid, kBlock>>>(params, tileBegin, tileEnd, tileCounts, flags, nullptr, bucketCounts, nullptr, nullptr);
		};
		auto launchEmit = [&](uint64_t tileBegin, uint64_t tileEnd, const uint32_t* offsets, uint64_t* out, uint8_t* ids)
		{
			if (variant == KernelVariant::G7) minimizerKernel<true><<<emitGrid, kBlock>>>(params, tileBegin, tileEnd, nullptr, offsets, bucketCounts, out, ids);
			else if (variant == KernelVariant::Striped)
			{
				if (preset) stripedKernel<15, 20, true><<<emitGrid, kBlock>>>(params, tileBegin, tileEnd, nullptr, nullptr, offsets, bucketCounts, out, ids);
				else stripedKernel<0, 0, true><<<emitGrid, kBlock>>>(params, tileBegin, tileEnd, nullptr, nullptr, offsets, bucketCounts, out, ids);
			}
			else if (preset) bitmapEmitKernel<15><<<emitGrid, kBlock>>>(params, tileBegin, tileEnd, flags, offsets, bucketCounts, out, ids);
			else bitmapEmitKernel<0><<<emitGrid, kBlock>>>(params, tileBegin, tileEnd, flags, offsets, bucketCounts, out, ids);
		};

		// Counting pass: records per tile and per bucket (exact host allocation, chunk planning).
		GA_RANGE_PUSH("gpu_min_count");
		step = Clock::now();
		MCK(cudaMemset(bucketCounts, 0, buckets * sizeof(unsigned long long)));
		const cudaEvent_t countStart = timeline.record(0);
		launchCount(0, tiles);
		MCK(cudaGetLastError());
		timeline.add(kCount, countStart, timeline.record(0));
		std::vector<uint32_t> hostTileCounts(tiles);
		std::vector<unsigned long long> totals(buckets);
		MCK(cudaMemcpy(hostTileCounts.data(), tileCounts, tiles * sizeof(uint32_t), cudaMemcpyDeviceToHost));
		MCK(cudaMemcpy(totals.data(), bucketCounts, buckets * sizeof(unsigned long long), cudaMemcpyDeviceToHost));
		stats.countMs = msSince(step);
		GA_RANGE_POP();
		trackPeak(stats);

		const bool overlap = overlapPipeline();
		stats.overlap = overlap ? 1 : 0;
		std::vector<uint64_t> counts(totals.begin(), totals.end());
		std::vector<uint64_t*> keyDest(buckets), posDest(buckets);
		for (uint64_t c : counts) stats.records += c;

		// Chunk planning from free device memory; on an out-of-memory allocation the budget is halved (G8 B3).
		step = Clock::now();
		size_t freeBytes = 0, totalBytes = 0;
		MCK(cudaMemGetInfo(&freeBytes, &totalBytes));
		const size_t bytesPerRecord = 2 * sizeof(uint64_t) + 2 * sizeof(uint8_t) + (overlap ? 2 : 1) * ((keyWidth + posWidth + 7) / 8) + 2;
		constexpr uint64_t kMinBudget = uint64_t(1) << 20;
		uint64_t budget = freeBytes > kMarginBytes ? std::min<uint64_t>(kMaxChunkRecords, (freeBytes - kMarginBytes) / bytesPerRecord) : 0;
		if (const char* forced = std::getenv("GA_GPUMIN_MAX_CHUNK_RECORDS")) budget = std::max<uint64_t>(kTile, std::min<uint64_t>(budget, std::strtoull(forced, nullptr, 10)));
		const uint64_t minBudget = std::min<uint64_t>(kMinBudget, std::max<uint64_t>(budget, kTile));
		uint64_t maxTileRecords = 0;
		for (uint64_t tile = 0; tile < tiles; tile++) maxTileRecords = std::max<uint64_t>(maxTileRecords, hostTileCounts[tile]);

		DeviceBuffers chunkBuffers(&held, &peak);
		PinnedBuffers pinned;
		std::vector<uint64_t> chunkTileStart;
		uint64_t maxChunkRecords = 0, maxChunkTiles = 0, maxKeyWords = 0, maxPosWords = 0;
		uint64_t *records = nullptr, *recordsAlt = nullptr, *packedK[2] = { nullptr, nullptr }, *packedP[2] = { nullptr, nullptr }, *stage[2] = { nullptr, nullptr };
		uint8_t *bucketIds = nullptr, *bucketIdsAlt = nullptr;
		uint32_t* tileOffsets = nullptr;
		PackEntry* table = nullptr;
		void* temp = nullptr;
		size_t sortBytes = 0, scanBytes = 0;
		const unsigned endBit = buckets <= 1 ? 1 : 32 - __builtin_clz(static_cast<unsigned>(buckets - 1));
		while (true)
		{
			if (budget < std::max<uint64_t>(minBudget, maxTileRecords)) return fail("device_memory_chunks");
			chunkTileStart.assign(1, 0);
			maxChunkRecords = 0;
			maxChunkTiles = 0;
			uint64_t running = 0;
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
			maxKeyWords = (maxChunkRecords * keyWidth) / 64 + 2 * buckets + 2;
			maxPosWords = (maxChunkRecords * posWidth) / 64 + 2 * buckets + 2;
			records = chunkBuffers.alloc<uint64_t>(maxChunkRecords);
			recordsAlt = chunkBuffers.alloc<uint64_t>(maxChunkRecords);
			bucketIds = chunkBuffers.alloc<uint8_t>(maxChunkRecords);
			bucketIdsAlt = chunkBuffers.alloc<uint8_t>(maxChunkRecords);
			tileOffsets = chunkBuffers.alloc<uint32_t>(maxChunkTiles);
			for (int s = 0; s < (overlap ? 2 : 1); s++)
			{
				packedK[s] = chunkBuffers.alloc<uint64_t>(maxKeyWords);
				packedP[s] = chunkBuffers.alloc<uint64_t>(maxPosWords);
				stage[s] = pinned.alloc<uint64_t>(maxKeyWords + maxPosWords);
			}
			table = chunkBuffers.alloc<PackEntry>(2 * buckets);
			{
				cub::DoubleBuffer<uint8_t> keys(bucketIds, bucketIdsAlt);
				cub::DoubleBuffer<uint64_t> values(records, recordsAlt);
				MCK(cub::DeviceRadixSort::SortPairs(nullptr, sortBytes, keys, values, static_cast<int>(maxChunkRecords), 0, endBit));
				MCK(cub::DeviceScan::ExclusiveSum(nullptr, scanBytes, tileCounts, tileOffsets, static_cast<int>(maxChunkTiles)));
			}
			temp = chunkBuffers.alloc<char>(std::max(sortBytes, scanBytes));
			if (chunkBuffers.ok && pinned.ok) break;
			chunkBuffers.releaseAll();
			pinned.releaseAll();
			budget /= 2;
			stats.retries++;
			std::fprintf(stderr, "GPUMIN out of memory for the chunk buffers: retrying with %llu records per chunk\n", (unsigned long long)budget);
		}
		stats.chunks = chunkTileStart.size() - 1;
		stats.chunkRecords = maxChunkRecords;
		stats.pinnedBytes = pinned.bytes;
		trackPeak(stats);
		stats.planMs = msSince(step);
		if (!overlap)
		{
			// Host destination arrays only once the device side is known to fit (no partial output on a fallback).
			step = Clock::now();
			sink.allocate(counts.data(), keyDest.data(), posDest.data());
			stats.allocMs = msSince(step);
		}

		std::vector<uint64_t> written(buckets, 0);
		std::vector<unsigned long long> chunkCounts(buckets);
		std::vector<PackEntry> hostTable(2 * buckets);
		// Generation, partition (stable radix sort by bucket id) and packing of one chunk on the legacy stream.
		auto runChunk = [&](size_t c, size_t slot, const std::vector<uint64_t>& issued, uint64_t& keyWords, uint64_t& posWords, cudaStream_t waitCopy, cudaEvent_t copyDone)
		{
			const uint64_t tileBegin = chunkTileStart[c], tileEnd = chunkTileStart[c + 1];
			auto phase = Clock::now();
			size_t bytes = std::max(sortBytes, scanBytes);
			const cudaEvent_t genStart = timeline.record(0);
			MCK(cub::DeviceScan::ExclusiveSum(temp, bytes, tileCounts + tileBegin, tileOffsets, static_cast<int>(tileEnd - tileBegin)));
			MCK(cudaMemsetAsync(bucketCounts, 0, buckets * sizeof(unsigned long long), 0));
			launchEmit(tileBegin, tileEnd, tileOffsets, records, bucketIds);
			MCK(cudaGetLastError());
			const cudaEvent_t genEnd = timeline.record(0);
			timeline.add(kGen, genStart, genEnd);
			MCK(cudaMemcpy(chunkCounts.data(), bucketCounts, buckets * sizeof(unsigned long long), cudaMemcpyDeviceToHost));
			stats.genMs += msSince(phase);
			uint64_t chunkTotal = 0;
			for (auto value : chunkCounts) chunkTotal += value;
			// G8 review: the destination arrays and the chunk buffers are sized from the counting pass. The emit pass must agree
			// before anything is sorted, packed or merged (a disagreement would otherwise overflow them before the final check).
			uint64_t expected = 0;
			for (uint64_t tile = tileBegin; tile < tileEnd; tile++) expected += hostTileCounts[tile];
			bool consistent = chunkTotal == expected && chunkTotal <= maxChunkRecords;
			for (size_t b = 0; b < buckets; b++) consistent = consistent && issued[b] + chunkCounts[b] <= counts[b];
			if (!consistent)
			{
				std::fprintf(stderr, "GPUMIN chunk %zu: emit pass %llu records, counting pass %llu: passes disagree\n", c, (unsigned long long)chunkTotal, (unsigned long long)expected);
				std::abort();
			}

			phase = Clock::now();
			cub::DoubleBuffer<uint8_t> keys(bucketIds, bucketIdsAlt);
			cub::DoubleBuffer<uint64_t> values(records, recordsAlt);
			bytes = std::max(sortBytes, scanBytes);
			const cudaEvent_t sortStart = timeline.record(0);
			MCK(cub::DeviceRadixSort::SortPairs(temp, bytes, keys, values, static_cast<int>(chunkTotal), 0, endBit));
			timeline.add(kPartition, sortStart, timeline.record(0));
			stats.partitionMs += msSince(phase);

			phase = Clock::now();
			buildTable(chunkCounts, issued, buckets, keyWidth, posWidth, hostTable, keyWords, posWords);
			// Synchronous copy on the legacy stream: also orders it after the previous chunk's pack kernels that read `table`.
			MCK(cudaMemcpy(table, hostTable.data(), hostTable.size() * sizeof(PackEntry), cudaMemcpyHostToDevice));
			const unsigned packGrid = static_cast<unsigned>(std::min<uint64_t>(65535, (std::max(keyWords, posWords) + kBlock - 1) / kBlock + 1));
			// packedK/P[slot] were last read by the D2H of chunk c-2 (no-op for c < 2: the event was never recorded).
			if (copyDone != nullptr) MCK(cudaStreamWaitEvent(0, copyDone, 0));
			(void)waitCopy;
			const cudaEvent_t packStart = timeline.record(0);
			if (keyWords > 0) packRunsKernel<<<packGrid, kBlock>>>(values.Current(), table, static_cast<unsigned>(buckets), keyWords, posWidth, keyWidth, packedK[slot]);
			if (posWords > 0) packRunsKernel<<<packGrid, kBlock>>>(values.Current(), table + buckets, static_cast<unsigned>(buckets), posWords, 0, posWidth, packedP[slot]);
			MCK(cudaGetLastError());
			timeline.add(kPack, packStart, timeline.record(0));
			stats.packMs += msSince(phase);
		};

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
			bool copyRecorded[2] = { false, false };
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
					const auto mergeStart = Clock::now();
					mergeChunk(p.table, stage[p.chunk % 2], p.keyWords, buckets, keyWidth, posWidth, keyDest, posDest, hostThreads);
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
				GA_RANGE("gpu_min_chunk");
				uint64_t keyWords = 0, posWords = 0;
				runChunk(c, slot, issued, keyWords, posWords, copyStream, copyRecorded[slot] ? copyDone[slot] : nullptr);
				MCK(cudaEventRecord(packDone[slot], 0));

				// stage[slot] is free once chunk c-2 has been merged.
				step = Clock::now();
				{
					std::unique_lock<std::mutex> lock(mergeMutex);
					mergeChanged.wait(lock, [&]() { return mergedChunks + 1 >= c; });
				}
				stallMs += msSince(step);
				MCK(cudaStreamWaitEvent(copyStream, packDone[slot], 0));
				const cudaEvent_t copyStart = timeline.record(copyStream);
				MCK(cudaMemcpyAsync(stage[slot], packedK[slot], keyWords * sizeof(uint64_t), cudaMemcpyDeviceToHost, copyStream));
				MCK(cudaMemcpyAsync(stage[slot] + keyWords, packedP[slot], posWords * sizeof(uint64_t), cudaMemcpyDeviceToHost, copyStream));
				timeline.add(kD2h, copyStart, timeline.record(copyStream));
				MCK(cudaEventRecord(copyDone[slot], copyStream));
				copyRecorded[slot] = true;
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
		{
			for (size_t c = 0; c + 1 < chunkTileStart.size(); c++)
			{
				GA_RANGE("gpu_min_chunk");
				uint64_t keyWords = 0, posWords = 0;
				runChunk(c, 0, written, keyWords, posWords, nullptr, nullptr);
				step = Clock::now();
				const cudaEvent_t copyStart = timeline.record(0);
				MCK(cudaMemcpy(stage[0], packedK[0], keyWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
				MCK(cudaMemcpy(stage[0] + keyWords, packedP[0], posWords * sizeof(uint64_t), cudaMemcpyDeviceToHost));
				timeline.add(kD2h, copyStart, timeline.record(0));
				stats.d2hBytes += (keyWords + posWords) * sizeof(uint64_t);
				stats.d2hMs += msSince(step);
				step = Clock::now();
				mergeChunk(hostTable, stage[0], keyWords, buckets, keyWidth, posWidth, keyDest, posDest, hostThreads);
				for (size_t b = 0; b < buckets; b++) written[b] += chunkCounts[b];
				stats.mergeMs += msSince(step);
			}
		}
		for (size_t b = 0; b < buckets; b++)
		{
			if (written[b] != counts[b])
			{
				std::fprintf(stderr, "GPUMIN bucket %zu: counting pass %llu records, emit pass %llu\n", b, (unsigned long long)counts[b], (unsigned long long)written[b]);
				std::abort();
			}
		}
		timeline.resolve(stats);

		step = Clock::now();
		stats.mallocMs = resident.mallocMs + chunkBuffers.mallocMs + pinned.mallocMs;
		pinned.releaseAll();
		chunkBuffers.releaseAll();
		resident.releaseAll();
		stats.processPeakBytes = peak;
		stats.freeMs = msSince(step);
		stats.totalMs = msSince(callStart);
		return true;
	}
}
