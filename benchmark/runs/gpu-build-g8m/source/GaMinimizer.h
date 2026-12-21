// Alternative minimizer generation for MinimizerSeeder::initMinimizers (benchmark/gpu/PLAN.md section 8).
// Selected with GA_MINIMIZER_MODE=original|cpu|gpu, GA_MINIMIZER_VERIFY=1 compares against the upstream generator.
//
// Upstream semantics (MinimizerSeeder.cpp iterateMinimizersReal + initMinimizers callback):
//   per bigraph node sequence, characters outside ACGTacgt split the sequence; a k-mer ending at j is reported iff
//   some full window of W characters (W-k+1 consecutive valid k-mers, all inside the node) contains it and its hash
//   equals the window minimum (ties included). Positions j < nodeMinimizerStart[node] are skipped. Record:
//   key = 2-bit k-mer (first base most significant), value = dinode << 6 | (j - NodeOffset(dinode)), bucket = key % t.
//
// Stream layout: all bigraph node sequences concatenated in node order, one invalid separator after each node, so a
// node boundary breaks k-mers exactly like an invalid character. SoA arrays (64-bit words, LSB first):
//   seq       2 bits per position (A0 C1 G2 T3), 0 where invalid
//   invalid   1 bit per position
//   slotStart 1 bit per position, set at the first position of every dinode ("slot")
//   slotRank  per 64-bit word: number of slot starts before the word
//   slotDinode, slotMinOffset per slot (minOffset = first reportable offset inside the dinode, 64 = none)
#ifndef GaMinimizer_h
#define GaMinimizer_h

#include <algorithm>
#include <memory>
#include <utility>
#include <sys/mman.h>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>
#include "AlignmentGraph.h"
#include "GaNvtx.h"
#include "GpuMinimizer.h"

namespace GaMinimizer
{
	enum Mode { Original, Cpu, Gpu };

	inline Mode mode()
	{
		static const Mode value = []()
		{
			const char* text = std::getenv("GA_MINIMIZER_MODE");
			if (text == nullptr || std::strcmp(text, "original") == 0) return Original;
			if (std::strcmp(text, "cpu") == 0) return Cpu;
			if (std::strcmp(text, "gpu") == 0) return Gpu;
			std::fprintf(stderr, "GA_MINIMIZER_MODE must be original, cpu or gpu\n");
			std::abort();
		}();
		return value;
	}

	inline bool verify()
	{
		static const bool value = std::getenv("GA_MINIMIZER_VERIFY") != nullptr && std::strcmp(std::getenv("GA_MINIMIZER_VERIFY"), "1") == 0;
		return value;
	}

	using Clock = std::chrono::steady_clock;
	inline double msSince(Clock::time_point start) { return std::chrono::duration<double, std::milli>(Clock::now() - start).count(); }

	// The upstream hash (MinimizerSeeder.cpp, naml.us inverse-of-a-hash-function), duplicated verbatim.
	inline uint64_t hashKmer(uint64_t key)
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

	template <typename F>
	void parallelFor(size_t threads, size_t count, size_t grain, F function)
	{
		std::atomic<size_t> next { 0 };
		std::vector<std::thread> pool;
		for (size_t t = 0; t < std::max<size_t>(1, threads); t++)
		{
			pool.emplace_back([&]()
			{
				while (true)
				{
					const size_t begin = next.fetch_add(grain);
					if (begin >= count) break;
					const size_t end = std::min(count, begin + grain);
					for (size_t i = begin; i < end; i++) function(i);
				}
			});
		}
		for (auto& thread : pool) thread.join();
	}

	template <typename V>
	void zeroResize(V& vector, size_t count, size_t threads)
	{
		using Element = typename V::value_type;
		vector.clear();
		vector.shrink_to_fit();
		vector.resize(count);
		const size_t perBlock = (size_t(1) << 20) / sizeof(Element);
		char* bytes = reinterpret_cast<char*>(vector.data());
		parallelFor(threads, (count + perBlock - 1) / perBlock, 1, [&](size_t block)
		{
			const size_t begin = block * perBlock, end = std::min(count, begin + perBlock);
			std::memset(bytes + begin * sizeof(Element), 0, (end - begin) * sizeof(Element));
		});
	}

	// G8: vectors whose elements are not value-initialised on resize; the stream arrays (~4.9 GB on the full graph) are
	// zeroed by parallelZero() on all threads instead of one serial assign() (first touch and page faults in parallel).
	template <typename T>
	struct UninitAllocator : std::allocator<T>
	{
		template <typename U> struct rebind { using other = UninitAllocator<U>; };
		UninitAllocator() = default;
		template <typename U> UninitAllocator(const UninitAllocator<U>&) noexcept {}
		template <typename U> void construct(U* pointer) noexcept { ::new (static_cast<void*>(pointer)) U; }
		template <typename U, typename... A> void construct(U* pointer, A&&... args) { ::new (static_cast<void*>(pointer)) U(std::forward<A>(args)...); }
	};
	template <typename T> using RawVector = std::vector<T, UninitAllocator<T>>;

	template <typename V>
	inline void orBits(V& words, uint64_t bitOffset, uint64_t value, unsigned bits)
	{
		if (bits == 0) return;
		if (bits < 64) value &= (uint64_t(1) << bits) - 1;
		const uint64_t word = bitOffset >> 6;
		const unsigned shift = bitOffset & 63;
		__atomic_fetch_or(&words[word], value << shift, __ATOMIC_RELAXED);
		if (shift != 0 && shift + bits > 64) __atomic_fetch_or(&words[word + 1], value >> (64 - shift), __ATOMIC_RELAXED);
	}

	inline bool parallelStreamZero()
	{
		static const bool value = []
		{
			const char* text = std::getenv("GA_MINSTREAM_ZERO");
			if (text == nullptr || std::strcmp(text, "parallel") == 0) return true;
			if (std::strcmp(text, "serial") == 0) return false;
			std::fprintf(stderr, "GA_MINSTREAM_ZERO must be parallel or serial\n");
			std::abort();
		}();
		return value;
	}

	// Resize to `count` zero elements: serial assign (G3-G7) or uninitialised resize + memset of 1 MiB blocks on all threads.
	struct Stream
	{
		uint64_t length = 0;
		uint64_t nodes = 0;
		uint64_t slots = 0;
		uint64_t invalidPositions = 0;
		double zeroMs = 0; // G8: time to allocate and zero the arrays
		RawVector<uint64_t> seq;
		RawVector<uint64_t> invalid;
		RawVector<uint64_t> slotStart;
		RawVector<uint32_t> slotRank;
		RawVector<uint32_t> slotDinode;
		RawVector<uint8_t> slotMinOffset;
		std::vector<uint64_t> nodeBase; // only kept for verification
		size_t bytes() const
		{
			return seq.size() * 8 + invalid.size() * 8 + slotStart.size() * 8 + slotRank.size() * 4 + slotDinode.size() * 4 + slotMinOffset.size();
		}
		GpuMinimizer::StreamView view() const
		{
			GpuMinimizer::StreamView result;
			result.length = length;
			result.slots = slots;
			result.seq = seq.data();
			result.invalid = invalid.data();
			result.slotStart = slotStart.data();
			result.slotRank = slotRank.data();
			result.slotDinode = slotDinode.data();
			result.slotMinOffset = slotMinOffset.data();
			return result;
		}
	};

	inline Stream buildStream(const AlignmentGraph& graph, const std::unordered_map<size_t, size_t>& nodeMinimizerStart, size_t threads, bool keepNodeBase)
	{
		GA_RANGE("min_build_stream");
		Stream stream;
		const size_t nodeCount = graph.BigraphNodeCount();
		const size_t firstAmbiguous = graph.FirstAmbiguous();
		stream.nodes = nodeCount;
		std::vector<uint64_t> base(nodeCount + 1, 0), slotBase(nodeCount + 1, 0);
		parallelFor(threads, nodeCount, 4096, [&](size_t node)
		{
			const size_t size = graph.BigraphNodeSize(node);
			size_t count = 0;
			for (size_t offset = 0; offset < size; count++) offset += graph.NodeLength(graph.GetDigraphNode(node, offset));
			base[node + 1] = size + 1;
			slotBase[node + 1] = count;
		});
		for (size_t node = 0; node < nodeCount; node++)
		{
			base[node + 1] += base[node];
			slotBase[node + 1] += slotBase[node];
		}
		stream.length = base[nodeCount];
		stream.slots = slotBase[nodeCount];
		if (stream.slots >= (uint64_t(1) << 32) || graph.NodeSize() >= (uint64_t(1) << 32))
		{
			std::fprintf(stderr, "GaMinimizer: more than 2^32 dinodes is not supported\n");
			std::abort();
		}
		const size_t words64 = (stream.length + 63) / 64;
		const auto zeroStart = std::chrono::steady_clock::now();
		if (parallelStreamZero())
		{
			zeroResize(stream.seq, (stream.length + 31) / 32 + 1, threads);
			zeroResize(stream.invalid, words64 + 1, threads);
			zeroResize(stream.slotStart, words64 + 1, threads);
			zeroResize(stream.slotRank, words64 + 1, threads);
			zeroResize(stream.slotDinode, stream.slots, threads);
			zeroResize(stream.slotMinOffset, stream.slots, threads);
		}
		else
		{
			stream.seq.assign((stream.length + 31) / 32 + 1, 0);
			stream.invalid.assign(words64 + 1, 0);
			stream.slotStart.assign(words64 + 1, 0);
			stream.slotRank.assign(words64 + 1, 0);
			stream.slotDinode.assign(stream.slots, 0);
			stream.slotMinOffset.assign(stream.slots, 0);
		}
		stream.zeroMs = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - zeroStart).count();
		std::atomic<uint64_t> invalidCount { 0 };
		parallelFor(threads, nodeCount, 4096, [&](size_t node)
		{
			const size_t size = graph.BigraphNodeSize(node);
			const uint64_t nodeStart = base[node];
			size_t threshold = 0;
			if (size > 0)
			{
				auto found = nodeMinimizerStart.find(node);
				threshold = found == nodeMinimizerStart.end() ? 0 : found->second;
			}
			uint64_t slot = slotBase[node];
			uint64_t localInvalid = 1; // the separator
			for (size_t offset = 0; offset < size; slot++)
			{
				const size_t dinode = graph.GetDigraphNode(node, offset);
				const size_t length = graph.NodeLength(dinode);
				const uint64_t position = nodeStart + offset;
				stream.slotDinode[slot] = static_cast<uint32_t>(dinode);
				stream.slotMinOffset[slot] = threshold <= offset ? 0 : static_cast<uint8_t>(std::min<size_t>(threshold - offset, 64));
				orBits(stream.slotStart, position, 1, 1);
				if (dinode < firstAmbiguous)
				{
					const auto chunks = graph.NodeChunks(dinode);
					const unsigned first = static_cast<unsigned>(std::min<size_t>(length, 32));
					orBits(stream.seq, position * 2, chunks[0], first * 2);
					if (length > 32) orBits(stream.seq, (position + 32) * 2, chunks[1], static_cast<unsigned>(length - 32) * 2);
				}
				else
				{
					const auto chunks = graph.AmbiguousNodeChunks(dinode);
					for (size_t i = 0; i < length; i++)
					{
						const unsigned a = (chunks.A >> i) & 1, c = (chunks.C >> i) & 1, g = (chunks.G >> i) & 1, t = (chunks.T >> i) & 1;
						if (a + c + g + t == 1) orBits(stream.seq, (position + i) * 2, c * 1 + g * 2 + t * 3, 2);
						else
						{
							orBits(stream.invalid, position + i, 1, 1);
							localInvalid++;
						}
					}
				}
				offset += length;
			}
			orBits(stream.invalid, nodeStart + size, 1, 1);
			invalidCount += localInvalid;
		});
		stream.invalidPositions = invalidCount;
		uint64_t running = 0;
		for (size_t w = 0; w < words64 + 1; w++)
		{
			stream.slotRank[w] = static_cast<uint32_t>(running);
			running += __builtin_popcountll(stream.slotStart[w]);
		}
		if (running != stream.slots)
		{
			std::fprintf(stderr, "GaMinimizer: slot count mismatch %llu != %llu\n", (unsigned long long)running, (unsigned long long)stream.slots);
			std::abort();
		}
		if (keepNodeBase) stream.nodeBase = std::move(base);
		return stream;
	}

	inline bool isInvalid(const Stream& s, uint64_t p) { return (s.invalid[p >> 6] >> (p & 63)) & 1; }
	inline unsigned baseAt(const Stream& s, uint64_t p) { return (s.seq[p >> 5] >> ((p & 31) * 2)) & 3; }

	// Slot containing position p (p must lie inside a node): rank of slot starts at or before p, minus one.
	inline uint64_t slotOf(const Stream& s, uint64_t p)
	{
		const uint64_t word = p >> 6;
		const unsigned bit = p & 63;
		const uint64_t mask = bit == 63 ? ~uint64_t(0) : ((uint64_t(2) << bit) - 1);
		return s.slotRank[word] + __builtin_popcountll(s.slotStart[word] & mask) - 1;
	}

	// Start position of the slot containing p (the closest set slotStart bit at or before p; slots are <= 64 long).
	inline uint64_t slotStartOf(const Stream& s, uint64_t p)
	{
		uint64_t word = p >> 6;
		const unsigned bit = p & 63;
		uint64_t bits = s.slotStart[word] & (bit == 63 ? ~uint64_t(0) : ((uint64_t(2) << bit) - 1));
		while (bits == 0) bits = s.slotStart[--word];
		return word * 64 + 63 - __builtin_clzll(bits);
	}

	// M1 check: every node's sequence and every position's (dinode, offset, reportable) against the upstream accessors.
	inline void checkStream(const AlignmentGraph& graph, const std::unordered_map<size_t, size_t>& nodeMinimizerStart, const Stream& stream, size_t threads)
	{
		GA_RANGE("min_check_stream");
		const auto start = Clock::now();
		std::atomic<uint64_t> sequenceMismatch { 0 }, mappingMismatch { 0 }, separatorMismatch { 0 }, checked { 0 };
		parallelFor(threads, stream.nodes, 1024, [&](size_t node)
		{
			const size_t size = graph.BigraphNodeSize(node);
			const uint64_t nodeStart = stream.nodeBase[node];
			if (!isInvalid(stream, nodeStart + size)) separatorMismatch++;
			if (size == 0) return;
			const std::string sequence = graph.BigraphNodeSeq(node);
			const size_t threshold = nodeMinimizerStart.at(node);
			uint64_t localSequence = 0, localMapping = 0;
			for (size_t offset = 0; offset < size; offset++)
			{
				const uint64_t p = nodeStart + offset;
				const char c = sequence[offset];
				const bool valid = c == 'A' || c == 'C' || c == 'G' || c == 'T' || c == 'a' || c == 'c' || c == 'g' || c == 't';
				if (valid == isInvalid(stream, p)) localSequence++;
				else if (valid && "ACGT"[baseAt(stream, p)] != (c & ~0x20)) localSequence++;
				const size_t dinode = graph.GetDigraphNode(node, offset);
				const size_t remaining = offset - graph.NodeOffset(dinode);
				const uint64_t slot = slotOf(stream, p);
				const bool reportable = offset >= threshold;
				if (stream.slotDinode[slot] != dinode || p - slotStartOf(stream, p) != remaining
					|| (remaining >= stream.slotMinOffset[slot]) != reportable) localMapping++;
			}
			sequenceMismatch += localSequence;
			mappingMismatch += localMapping;
			checked += size;
		});
		std::printf("MINSTREAMCHECK positions=%llu sequence_mismatch=%llu mapping_mismatch=%llu separator_mismatch=%llu check_ms=%.1f result=%s\n",
			(unsigned long long)checked.load(), (unsigned long long)sequenceMismatch.load(), (unsigned long long)mappingMismatch.load(),
			(unsigned long long)separatorMismatch.load(), msSince(start),
			sequenceMismatch == 0 && mappingMismatch == 0 && separatorMismatch == 0 ? "OK" : "FAIL");
		std::fflush(stdout);
		if (sequenceMismatch != 0 || mappingMismatch != 0 || separatorMismatch != 0) std::abort();
	}

	// Sequential bit packer writing whole 64-bit words (no read-modify-write, destination need not be zeroed).
	struct Packer
	{
		uint64_t* out;
		unsigned width;
		uint64_t accumulator = 0;
		unsigned filled = 0;
		Packer(uint64_t* out, unsigned width) : out(out), width(width) {}
		void push(uint64_t value)
		{
			accumulator |= value << filled;
			filled += width;
			if (filled >= 64)
			{
				*out++ = accumulator;
				filled -= 64;
				accumulator = filled == 0 ? 0 : value >> (width - filled);
			}
		}
		void finish() { if (filled > 0) *out = accumulator; }
	};

	// CPU generator over the stream: same rule, deterministic output (position order inside each bucket).
	// Work items are fixed position ranges; records are collected per item and bucket, then packed per bucket.
	inline void cpuGenerate(const Stream& stream, unsigned k, unsigned windowSize, size_t numBuckets, unsigned keyWidth, unsigned posWidth,
		std::vector<sdsl::int_vector<0>>& kmerPerBucket, std::vector<sdsl::int_vector<0>>& positionPerBucket, size_t threads)
	{
		GA_RANGE("min_cpu_generate");
		const uint64_t itemLength = uint64_t(1) << 22;
		const uint64_t items = (stream.length + itemLength - 1) / itemLength;
		const unsigned realWindow = windowSize - k + 1;
		const uint64_t kmerMask = k == 32 ? ~uint64_t(0) : ((uint64_t(1) << (2 * k)) - 1);
		std::vector<std::vector<std::vector<uint64_t>>> records(items);
		parallelFor(threads, items, 1, [&](size_t item)
		{
			auto& out = records[item];
			out.resize(numBuckets);
			const uint64_t a = item * itemLength;
			const uint64_t b = std::min(stream.length, a + itemLength);
			const uint64_t charBegin = a >= windowSize - 1 ? a - (windowSize - 1) : 0;
			const uint64_t charEnd = std::min(stream.length, b + realWindow - 1);
			const size_t span = charEnd - charBegin;
			std::vector<uint64_t> hashes(span), kmers(span);
			std::vector<uint32_t> run(span);
			uint64_t kmer = 0;
			uint32_t valid = 0;
			for (uint64_t p = charBegin; p < charEnd; p++)
			{
				const size_t i = p - charBegin;
				if (isInvalid(stream, p)) { valid = 0; kmer = 0; }
				else
				{
					valid++;
					kmer = ((kmer << 2) | baseAt(stream, p)) & kmerMask;
				}
				run[i] = valid;
				kmers[i] = kmer;
				hashes[i] = valid >= k ? hashKmer(kmer) : 0;
			}
			for (uint64_t j = a; j < b; j++)
			{
				const size_t i = j - charBegin;
				if (run[i] < k) continue;
				bool minimizer = false;
				for (uint64_t e = j; e < j + realWindow && e < charEnd && !minimizer; e++)
				{
					const size_t ei = e - charBegin;
					if (run[ei] < windowSize) continue;
					uint64_t windowMinimum = hashes[ei];
					for (size_t q = ei + 1 - realWindow; q < ei; q++) windowMinimum = std::min(windowMinimum, hashes[q]);
					minimizer = windowMinimum == hashes[i];
				}
				if (!minimizer) continue;
				const uint64_t slot = slotOf(stream, j);
				const uint64_t remaining = j - slotStartOf(stream, j);
				if (remaining < stream.slotMinOffset[slot]) continue;
				const uint64_t value = (uint64_t(stream.slotDinode[slot]) << 6) | remaining;
				out[kmers[i] % numBuckets].push_back((kmers[i] << posWidth) | value);
			}
		});
		const uint64_t posMask = (uint64_t(1) << posWidth) - 1;
		parallelFor(threads, numBuckets, 1, [&](size_t bucket)
		{
			size_t total = 0;
			for (const auto& item : records) total += item[bucket].size();
			kmerPerBucket[bucket].resize(total);
			positionPerBucket[bucket].resize(total);
			Packer keys(kmerPerBucket[bucket].data(), keyWidth), positions(positionPerBucket[bucket].data(), posWidth);
			for (auto& item : records)
			{
				for (uint64_t record : item[bucket])
				{
					keys.push(record >> posWidth);
					positions.push(record & posMask);
				}
				std::vector<uint64_t>().swap(item[bucket]);
			}
			keys.finish();
			positions.finish();
		});
	}

	// Candidates kept for GA_MINIMIZER_VERIFY: compared with the upstream generator per bucket, then swapped in.
	inline std::vector<sdsl::int_vector<0>>& candidateKmers() { static std::vector<sdsl::int_vector<0>> value; return value; }
	inline std::vector<sdsl::int_vector<0>>& candidatePositions() { static std::vector<sdsl::int_vector<0>> value; return value; }
	inline bool& candidatesActive() { static bool value = false; return value; }

	// Returns true when kmerPerBucket/positionPerBucket were filled and the upstream generator must be skipped.
	inline bool generate(const AlignmentGraph& graph, const std::unordered_map<size_t, size_t>& nodeMinimizerStart, size_t minimizerLength,
		size_t windowSize, size_t numThreads, std::vector<sdsl::int_vector<0>>& kmerPerBucket, std::vector<sdsl::int_vector<0>>& positionPerBucket)
	{
		if (mode() == Original) return false;
		GA_RANGE("index_minimizer_generate");
		const auto start = Clock::now();
		const unsigned keyWidth = kmerPerBucket[0].width();
		const unsigned posWidth = positionPerBucket[0].width();
		// G8 (A5): every shape the stream generators cannot handle keeps the upstream generator.
		if (keyWidth + posWidth > 64 || minimizerLength == 0 || minimizerLength > 16 || windowSize < minimizerLength || windowSize > 32
			|| numThreads == 0 || numThreads > 256 || keyWidth == 0 || posWidth == 0 || keyWidth < 2 * minimizerLength || posWidth < 7)
		{
			// Outside the supported range (e.g. the default preset k=19): keep the upstream generator.
			std::printf("MINGEN mode=original reason=unsupported k=%zu w=%zu key_width=%u pos_width=%u buckets=%zu\n", minimizerLength, windowSize,
				keyWidth, posWidth, numThreads);
			std::fflush(stdout);
			return false;
		}
		std::vector<sdsl::int_vector<0>>* targetKmers = &kmerPerBucket;
		std::vector<sdsl::int_vector<0>>* targetPositions = &positionPerBucket;
		if (verify())
		{
			candidateKmers().resize(numThreads);
			candidatePositions().resize(numThreads);
			for (size_t i = 0; i < numThreads; i++)
			{
				candidateKmers()[i].width(keyWidth);
				candidatePositions()[i].width(posWidth);
			}
			targetKmers = &candidateKmers();
			targetPositions = &candidatePositions();
			candidatesActive() = true;
		}
		auto step = Clock::now();
		Stream stream = buildStream(graph, nodeMinimizerStart, numThreads, verify());
		const double streamMs = msSince(step);
		std::printf("MINSTREAM nodes=%llu positions=%llu invalid=%llu slots=%llu bytes=%llu build_ms=%.1f zero_ms=%.1f zero=%s\n",
			(unsigned long long)stream.nodes, (unsigned long long)stream.length, (unsigned long long)stream.invalidPositions,
			(unsigned long long)stream.slots, (unsigned long long)stream.bytes(), streamMs, stream.zeroMs, parallelStreamZero() ? "parallel" : "serial");
		std::fflush(stdout);
		if (verify()) checkStream(graph, nodeMinimizerStart, stream, numThreads);
		step = Clock::now();
		bool onGpu = false; // G8 review: a GPU fallback is reported as mode=gpu_fallback_cpu
		if (mode() == Cpu)
		{
			cpuGenerate(stream, minimizerLength, windowSize, numThreads, keyWidth, posWidth, *targetKmers, *targetPositions, numThreads);
		}
		else
		{
			GpuMinimizer::Stats stats {};
			struct BucketSink : GpuMinimizer::Sink
			{
				std::vector<sdsl::int_vector<0>>& kmers;
				std::vector<sdsl::int_vector<0>>& positions;
				size_t threads;
				BucketSink(std::vector<sdsl::int_vector<0>>& kmers, std::vector<sdsl::int_vector<0>>& positions, size_t threads) :
					kmers(kmers), positions(positions), threads(threads) {}
				void allocate(const uint64_t* counts, uint64_t** keyWords, uint64_t** posWords) override
				{
					// Exact sizes from the counting pass. GA_GPUMIN_DEST=zero (G7): zeroed (and thereby prefaulted) in parallel, one
					// bucket per thread. assign (G8 default): not zeroed; every word is written by the merge (the first word of a run is
					// assigned on a word boundary, see mergeChunk), so the memset and its memory traffic disappear and the first touch
					// happens in the merge. thp: as assign, and the arrays are advised for transparent huge pages.
					const int dest = destMode();
					parallelFor(threads, kmers.size(), 1, [&](size_t bucket)
					{
						kmers[bucket].resize(counts[bucket]);
						positions[bucket].resize(counts[bucket]);
						const size_t keyBytes = (kmers[bucket].bit_size() + 63) / 64 * 8, posBytes = (positions[bucket].bit_size() + 63) / 64 * 8;
						if (dest == 0)
						{
							std::memset(kmers[bucket].data(), 0, keyBytes);
							std::memset(positions[bucket].data(), 0, posBytes);
						}
						else if (dest == 2)
						{
							adviseHuge(kmers[bucket].data(), keyBytes);
							adviseHuge(positions[bucket].data(), posBytes);
						}
						keyWords[bucket] = kmers[bucket].data();
						posWords[bucket] = positions[bucket].data();
					});
				}
				static int destMode()
				{
					const char* text = std::getenv("GA_GPUMIN_DEST");
					if (text == nullptr || std::strcmp(text, "assign") == 0) return 1;
					if (std::strcmp(text, "zero") == 0) return 0;
					if (std::strcmp(text, "thp") == 0) return 2;
					std::fprintf(stderr, "GA_GPUMIN_DEST must be zero, assign or thp\n");
					std::abort();
				}
				static void adviseHuge(void* pointer, size_t bytes)
				{
					// Only whole 2 MiB pages inside the array; a madvise failure is harmless (the pages stay 4 KiB).
					const uintptr_t page = uintptr_t(2) << 20;
					const uintptr_t begin = (reinterpret_cast<uintptr_t>(pointer) + page - 1) & ~(page - 1);
					const uintptr_t end = (reinterpret_cast<uintptr_t>(pointer) + bytes) & ~(page - 1);
					if (end > begin) madvise(reinterpret_cast<void*>(begin), end - begin, MADV_HUGEPAGE);
				}
			} sink(*targetKmers, *targetPositions, numThreads);
			onGpu = GpuMinimizer::generate(stream.view(), static_cast<unsigned>(minimizerLength), static_cast<unsigned>(windowSize), numThreads,
				keyWidth, posWidth, sink, numThreads, stats);
			if (!onGpu)
			{
				// G8 (A5): same rule and order on the CPU. Logged; run_gpu.py marks such a run as not a GPU measurement.
				std::printf("MINGEN fallback=cpu reason=%s\n", stats.fallbackReason ? stats.fallbackReason : "unknown");
				std::fflush(stdout);
				cpuGenerate(stream, minimizerLength, windowSize, numThreads, keyWidth, posWidth, *targetKmers, *targetPositions, numThreads);
			}
			else
			{
				std::printf("GPUMIN chunks=%llu chunk_records=%llu records=%llu h2d_ms=%.1f count_ms=%.1f alloc_ms=%.1f plan_ms=%.1f gen_ms=%.1f "
					"partition_ms=%.1f pack_ms=%.1f d2h_ms=%.1f merge_ms=%.1f free_ms=%.1f total_ms=%.1f h2d_bytes=%llu d2h_bytes=%llu device_used_peak_mib=%llu overlap=%llu "
					"event_upload_ms=%.1f event_count_ms=%.1f event_gen_ms=%.1f event_partition_ms=%.1f event_pack_ms=%.1f event_d2h_ms=%.1f "
					"gpu_window_ms=%.1f gpu_busy_ms=%.1f gpu_idle_ms=%.1f copy_compute_overlap_ms=%.1f process_peak_mib=%.1f pinned_mib=%.1f malloc_ms=%.1f retries=%llu kernel=%d dest=%d\n",
					(unsigned long long)stats.chunks, (unsigned long long)stats.chunkRecords, (unsigned long long)stats.records, stats.h2dMs,
					stats.countMs, stats.allocMs, stats.planMs, stats.genMs, stats.partitionMs, stats.packMs, stats.d2hMs, stats.mergeMs, stats.freeMs, stats.totalMs,
					(unsigned long long)stats.h2dBytes, (unsigned long long)stats.d2hBytes, (unsigned long long)(stats.deviceUsedPeakBytes >> 20),
					(unsigned long long)stats.overlap, stats.eventUploadMs, stats.eventCountMs, stats.eventGenMs, stats.eventPartitionMs, stats.eventPackMs,
					stats.eventD2hMs, stats.gpuWindowMs, stats.gpuBusyMs, stats.gpuWindowMs - stats.gpuBusyMs, stats.copyComputeOverlapMs,
					stats.processPeakBytes / 1048576.0, stats.pinnedBytes / 1048576.0, stats.mallocMs, (unsigned long long)stats.retries, stats.kernelVariant, BucketSink::destMode());
			}
		}
		const double generateMs = msSince(step);
		if (verify() && mode() == Gpu)
		{
			// The GPU and CPU generators follow the same rule and the same (position) order: compare element-wise.
			std::vector<sdsl::int_vector<0>> referenceKmers(numThreads), referencePositions(numThreads);
			for (size_t i = 0; i < numThreads; i++)
			{
				referenceKmers[i].width(keyWidth);
				referencePositions[i].width(posWidth);
			}
			cpuGenerate(stream, minimizerLength, windowSize, numThreads, keyWidth, posWidth, referenceKmers, referencePositions, numThreads);
			size_t equalBuckets = 0;
			for (size_t i = 0; i < numThreads; i++)
			{
				const bool equal = referenceKmers[i] == (*targetKmers)[i] && referencePositions[i] == (*targetPositions)[i];
				equalBuckets += equal;
				std::printf("MINORDER bucket=%zu gpu=%zu cpu=%zu result=%s\n", i, (size_t)(*targetKmers)[i].size(), (size_t)referenceKmers[i].size(), equal ? "OK" : "FAIL");
			}
			std::fflush(stdout);
			if (equalBuckets != numThreads) std::abort();
		}
		size_t records = 0;
		for (size_t i = 0; i < numThreads; i++) records += (*targetKmers)[i].size();
		std::printf("MINGEN mode=%s buckets=%zu records=%zu stream_ms=%.1f generate_ms=%.1f total_ms=%.1f\n", mode() == Cpu ? "cpu" : onGpu ? "gpu" : "gpu_fallback_cpu",
			numThreads, records, streamMs, generateMs, msSince(start));
		std::fflush(stdout);
		return !verify();
	}

	// After the upstream generator filled bucket `thread` (verify mode only): multiset comparison, then swap candidates in.
	inline void afterUpstream(size_t thread, sdsl::int_vector<0>& kmers, sdsl::int_vector<0>& positions)
	{
		if (mode() == Original || !verify() || !candidatesActive()) return;
		GA_RANGE("min_verify_bucket");
		const auto start = Clock::now();
		auto& candidateK = candidateKmers()[thread];
		auto& candidateP = candidatePositions()[thread];
		const unsigned posWidth = positions.width();
		auto collect = [posWidth](const sdsl::int_vector<0>& k, const sdsl::int_vector<0>& p)
		{
			std::vector<uint64_t> result(k.size());
			for (size_t i = 0; i < k.size(); i++) result[i] = (uint64_t(k[i]) << posWidth) | p[i];
			std::sort(result.begin(), result.end());
			return result;
		};
		const auto upstream = collect(kmers, positions);
		const auto candidate = collect(candidateK, candidateP);
		size_t firstDifference = 0;
		while (firstDifference < std::min(upstream.size(), candidate.size()) && upstream[firstDifference] == candidate[firstDifference]) firstDifference++;
		const bool ok = upstream.size() == candidate.size() && firstDifference == upstream.size();
		std::printf("MINVERIFY bucket=%zu upstream=%zu candidate=%zu first_difference=%zu verify_ms=%.1f result=%s\n", thread, upstream.size(),
			candidate.size(), ok ? size_t(0) : firstDifference, msSince(start), ok ? "OK" : "FAIL");
		std::fflush(stdout);
		if (!ok) std::abort();
		std::swap(kmers, candidateK);
		std::swap(positions, candidateP);
		sdsl::int_vector<0>().swap(candidateK);
		sdsl::int_vector<0>().swap(candidateP);
	}
}

#endif
