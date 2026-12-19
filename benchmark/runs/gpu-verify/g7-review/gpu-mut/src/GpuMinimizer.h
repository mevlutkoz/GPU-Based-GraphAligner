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
	// position order of the stream inside every bucket. Requires k <= 16, windowSize <= 32, buckets <= 256.
	void generate(const StreamView& stream, unsigned k, unsigned windowSize, size_t buckets, unsigned keyWidth, unsigned posWidth,
		Sink& sink, size_t hostThreads, Stats& stats);
}

#endif
