// GPU construction of one minimizer bucket for GraphAligner's MinimizerSeeder.
// Interface uses plain C types only: the .cu file is compiled by nvcc + gcc 13,
// the rest of GraphAligner by gcc 14.
#ifndef GpuIndex_h
#define GpuIndex_h

#include <cstddef>
#include <cstdint>

namespace GpuIndex
{
	struct Stats
	{
		double waitMs;      // waiting for the single-GPU lock
		double planMs;      // cudaMemGetInfo, capacity planning, allocation
		double histMs;      // key histogram (multi-batch only)
		double h2dMs;       // host-to-device copies of packed sdsl words
		double unpackMs;    // bit unpacking (and selection in multi-batch mode)
		double sortMs;      // cub::DeviceRadixSort::SortPairs
		double rleMs;       // cub::DeviceRunLengthEncode::Encode
		double mphfMs;      // BBHash-identical MPHF construction + rank lookup (full pipeline)
		double placeMs;     // counts, prefix sums, segment ids, position scatter (full pipeline)
		double packMs;      // sdsl bit packing of positions / startPos / kmerCheck (full pipeline)
		double d2hMs;       // device-to-host copies of results
		double freeMs;      // cudaFree
		double totalMs;     // whole call including the wait
		size_t batches;
		size_t capacity;    // records per batch allowed by device memory
		size_t h2dBytes;
		size_t d2hBytes;
		size_t deviceUsedPeakBytes; // total - free after allocation (whole device)
		size_t finalHashKeys;       // keys that fell through all BBHash levels
		int fullPipeline;           // 1: whole bucket built on GPU, 0: grouping only (CPU tail)
		double copyOutMs;           // G7: sink allocation + copy out of the pinned slot, after the lock
		uint64_t cacheHits, cacheMisses; // G7: device block cache, cumulative over the run (snapshot taken under the GPU lock)
		// G8 (A1/B1/F2/F3). All of them are taken while the GPU lock is held.
		uint64_t bucketCacheHits, bucketCacheMisses; // this bucket only
		uint64_t bucketMallocs, bucketFrees;         // cudaMalloc / cudaFree calls made for this bucket
		double bucketMallocMs;                       // time inside cudaMalloc for this bucket
		size_t processLivePeakBytes;                 // peak of bytes allocated by this module (process specific)
		size_t processReservedPeakBytes;             // peak of live + cached bytes (what the module holds on the device)
		double eventH2dMs, eventKernelMs, eventD2hMs; // device-side durations from CUDA events (not host clock)
		int retries;                                 // capacity halvings after an out-of-memory allocation
	};

	// Receives the outputs whose size is known only on the device (number of distinct keys).
	class Sink
	{
	public:
		virtual ~Sink() {}
		// Allocate startPos (unique+1 entries) and kmerCheck (unique entries); return their sdsl word arrays.
		virtual void allocate(size_t unique, uint64_t** startPosWords, uint64_t** kmerCheckWords) = 0;
		// BBHash mphf serialised exactly as boomphf::mphf::save() writes it.
		virtual void locator(const char* bytes, size_t size) = 0;
	};

	struct Result
	{
		size_t unique;
		bool full;
		// G8 (A5): true when the GPU could not process the bucket (unsupported input or not enough device memory).
		// Nothing was written; the caller must build the bucket on the CPU. fallbackReason is a static string.
		bool fallback;
		const char* fallbackReason;
	};

	// Creates the CUDA context and prints the device to stderr. May be called again after finish() (another index).
	void init();
	// G8 (A2): called once after every processBucket call has returned (all bucket threads joined). Releases the
	// cached device blocks and pinned slots and prints the allocator summary (GPUIDX summary ...). Returns the bytes
	// still allocated by this module, which must be 0.
	size_t finish();

	// Page-lock host memory for fast DMA. Returns false (and leaves memory pageable) if it fails.
	bool registerHost(const void* pointer, size_t bytes);
	void unregisterHost(const void* pointer);

	// keyWords/posWords: raw sdsl::int_vector<0> words (element i at bit i*width).
	// Full pipeline (bucket fits on the device): writes the packed positions to positionsWords
	// (n entries, posWidth), startPos/kmerCheck through sink.allocate, and the mphf through
	// sink.locator. Result.full = true.
	// Otherwise (grouping only): sortedPos / uniqueKeys / counts (caller-allocated, n entries) hold
	// the stable grouping; Result.full = false and the caller finishes on the CPU.
	Result processBucket(const uint64_t* keyWords, unsigned keyWidth, const uint64_t* posWords, unsigned posWidth, size_t n,
		unsigned startPosWidth, uint64_t* positionsWords, Sink& sink,
		uint64_t* sortedPos, uint32_t* uniqueKeys, uint32_t* counts, Stats& stats);
}

#endif
