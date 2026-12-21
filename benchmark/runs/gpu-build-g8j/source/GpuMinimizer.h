// GPU minimizer generation over the stream layout of GaMinimizer.h (benchmark/gpu/PLAN.md section 8).
// Plain C++ interface: compiled by nvcc (GpuMinimizer.cu) and by the host compiler (GaMinimizer.h).
#ifndef GpuMinimizer_h
#define GpuMinimizer_h

#include <cstddef>
#include <cstdint>

namespace GpuMinimizer
{
	struct StreamView
	{
		uint64_t length;
		uint64_t slots;
		const uint64_t* seq;          // (length + 31) / 32 + 1 words
		const uint64_t* invalid;      // (length + 63) / 64 + 1 words
		const uint64_t* slotStart;    // (length + 63) / 64 + 1 words
		const uint32_t* slotRank;     // (length + 63) / 64 + 1 entries
		const uint32_t* slotDinode;   // slots entries
		const uint8_t* slotMinOffset; // slots entries
	};

	struct Stats
	{
		double planMs, h2dMs, countMs, allocMs, genMs, partitionMs, packMs, d2hMs, mergeMs, freeMs, totalMs;
		uint64_t chunks, chunkRecords, records, h2dBytes, d2hBytes, deviceUsedPeakBytes;
		uint64_t overlap; // 1: overlapped chunk pipeline (G7); then d2hMs = main-thread wait for merges, mergeMs = merge-thread busy time
		// G8 (F2/F3/B3). Host-clock fields above measure submission in the overlap pipeline; these come from CUDA events.
		double eventUploadMs, eventCountMs, eventGenMs, eventPartitionMs, eventPackMs, eventD2hMs; // sums of device spans
		double gpuWindowMs;   // first upload event to last event of the call
		double gpuBusyMs;     // union of all device spans (kernels and copies) inside the window
		double copyComputeOverlapMs; // time where a D2H copy and a kernel ran at the same time
		uint64_t processPeakBytes;   // peak of bytes this call held on the device (process specific)
		uint64_t pinnedBytes;        // pinned host staging allocated by this call
		uint64_t retries;            // chunk budget halvings after an out-of-memory allocation
		double mallocMs;             // time inside cudaMalloc / cudaMallocHost
		const char* fallbackReason;  // non-null: generate() returned false, nothing was written
		int kernelVariant;           // G8 (Aşama D): 0 g7 blocked kernel, 1 striped, 2 striped count + bitmap emit
	};

	// Receives the exact record count of every bucket once (after the counting pass) and returns, per bucket,
	// zero-initialised sdsl word arrays for keys and positions that the generator fills.
	class Sink
	{
	public:
		virtual void allocate(const uint64_t* counts, uint64_t** keyWords, uint64_t** posWords) = 0;
	protected:
		~Sink() {}
	};

	// Packed output layout per bucket: element i at bit i * keyWidth (keys) and i * posWidth (positions),
	// position order of the stream inside every bucket. Supported: 1 <= k <= 16, k <= windowSize <= 32, 1 <= buckets <= 256,
	// keyWidth, posWidth >= 1, keyWidth + posWidth <= 64.
	// Returns false (stats.fallbackReason set, sink never called, no device memory kept) for unsupported parameters or when
	// the device memory is not enough even for the smallest chunk; the caller then generates on the CPU.
	bool generate(const StreamView& stream, unsigned k, unsigned windowSize, size_t buckets, unsigned keyWidth, unsigned posWidth,
		Sink& sink, size_t hostThreads, Stats& stats);
}

#endif
