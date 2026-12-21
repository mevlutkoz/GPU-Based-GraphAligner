// G4: fast construction of the AlignmentGraph node arrays (the AddNode loop of DirectedGraph::BuildFromGFA).
//
// GA_GRAPHBUILD_MODE=original|cpu   (default original: upstream loop, untouched)
// GA_GRAPHBUILD_VERIFY=1            also build the graph with the upstream loop and compare every construction
//                                   array after the node loop and every array after Finalize (GBUILDVERIFY lines).
// GA_GRAPHBUILD_THREADS=<n>         worker threads (default: number of CPUs in the affinity mask).
//
// The fast path follows AlignmentGraph::AddNode / addIntermediateNodes step by step (same intermediate split at
// ambiguity changes, same numbering, same edge order). It differs only in how bases are obtained: DNAString's
// 2-bit blocks (31 bases, LSB first, A0 C1 G2 T3) are re-packed word-wise into NodeChunkSequence words
// (32 bases per word, same coding), the reverse complement of 2-bit-only nodes is computed word-wise
// (2-bit group reversal + XOR 3), and nodes containing any 4-bit block go through a per-base code path that
// uses upstream's own DNAString::reverseComplement(). Bigraph nodes are independent: a counting pass gives the
// number of intermediates and dinodes per node, an exclusive prefix sum gives the global indices, and a fill
// pass writes all arrays in parallel. All of this is checked against the upstream loop by GA_GRAPHBUILD_VERIFY.
#ifndef GaGraphBuild_h
#define GaGraphBuild_h

#include <algorithm>
#include <cassert>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <memory>
#include <sched.h>
#include <string>
#include <thread>
#include <vector>
#include <tuple>
#include <unordered_set>
#include "AlignmentGraph.h"
#include "BigraphToDigraph.h"
#include "GfaGraph.h"
#include "GaNvtx.h"
#include "GaTiming.h"

bool isNumber(const std::string name); // AlignmentGraph.cpp

struct GaGraphBuild
{
	enum Mode { Original, Cpu };
	static constexpr size_t kNone = std::numeric_limits<size_t>::max();
	static constexpr size_t kSplit = AlignmentGraph::SPLIT_NODE_SIZE;
	static_assert(AlignmentGraph::SPLIT_NODE_SIZE == 64 && AlignmentGraph::BP_IN_CHUNK == 32 && AlignmentGraph::CHUNKS_IN_NODE == 2, "layout");

	static Mode mode()
	{
		static const Mode value = []()
		{
			const char* text = std::getenv("GA_GRAPHBUILD_MODE");
			if (text == nullptr || std::strcmp(text, "original") == 0) return Original;
			if (std::strcmp(text, "cpu") == 0) return Cpu;
			std::fprintf(stderr, "GBUILD unknown GA_GRAPHBUILD_MODE=%s\n", text);
			std::abort();
		}();
		return value;
	}
	static bool verify()
	{
		const char* text = std::getenv("GA_GRAPHBUILD_VERIFY");
		return text != nullptr && std::strcmp(text, "1") == 0;
	}
	static size_t threads()
	{
		if (const char* text = std::getenv("GA_GRAPHBUILD_THREADS")) return std::max<size_t>(1, std::strtoull(text, nullptr, 10));
		cpu_set_t set;
		CPU_ZERO(&set);
		if (sched_getaffinity(0, sizeof(set), &set) == 0) return std::max(1, CPU_COUNT(&set));
		return std::max(1u, std::thread::hardware_concurrency());
	}
	static double msSince(std::chrono::steady_clock::time_point start)
	{
		return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
	}

	template <typename F>
	static void parallelFor(size_t threadCount, size_t count, size_t batch, F function)
	{
		std::atomic<size_t> next { 0 };
		std::vector<std::thread> pool;
		const size_t workers = std::max<size_t>(1, std::min(threadCount, (count + batch - 1) / batch));
		for (size_t t = 0; t < workers; t++)
		{
			pool.emplace_back([&, t]()
			{
				while (true)
				{
					const size_t begin = next.fetch_add(batch);
					if (begin >= count) break;
					const size_t end = std::min(count, begin + batch);
					for (size_t i = begin; i < end; i++) function(t, i);
				}
			});
		}
		for (auto& thread : pool) thread.join();
	}

	// ---------------------------------------------------------------- oriented sequence of one bigraph node
	struct Seq
	{
		size_t length = 0;
		bool packedMode = true;          // true: 2-bit words valid; false: per-base 4-bit codes valid
		std::vector<uint64_t> packed;    // 32 bases per word, LSB first, +2 zero padding words
		std::vector<uint8_t> codes;      // DNAString 4-bit code per base (0..3 = ACGT, 4.. = YRWSKMDVHBNN)
	};

	static uint64_t readBits64(const uint64_t* words, uint64_t bitOffset)
	{
		const uint64_t word = bitOffset >> 6;
		const unsigned shift = bitOffset & 63;
		uint64_t value = words[word] >> shift;
		if (shift != 0) value |= words[word + 1] << (64 - shift);
		return value;
	}
	static uint64_t lowMask(unsigned bits) { return bits >= 64 ? ~uint64_t(0) : ((uint64_t(1) << bits) - 1); }
	// Reverse the order of the 32 two-bit groups of a word.
	static uint64_t reversePairs(uint64_t x)
	{
		x = __builtin_bswap64(x);
		x = ((x >> 4) & 0x0F0F0F0F0F0F0F0FULL) | ((x & 0x0F0F0F0F0F0F0F0FULL) << 4);
		x = ((x >> 2) & 0x3333333333333333ULL) | ((x & 0x3333333333333333ULL) << 2);
		return x;
	}

	static bool allTwoBit(const DNAString& dna)
	{
		for (uint64_t block : dna.GaRawStorage()) if ((block >> 63) == 0) return false;
		return true;
	}
	// Number of bases in block k: every block but the last is full (31 two-bit / 15 four-bit bases),
	// the last holds lastCharOffset bases (DNAString::buildFromString / addString).
	static unsigned blockCount(const DNAString& dna, size_t k)
	{
		const auto& storage = dna.GaRawStorage();
		if (k + 1 == storage.size()) return static_cast<unsigned>(dna.GaRawLastCharOffset());
		return (storage[k] >> 63) ? 31 : 15;
	}
	static void decodePacked(const DNAString& dna, Seq& out)
	{
		out.packedMode = true;
		out.length = dna.size();
		out.packed.assign((out.length + 31) / 32 + 2, 0);
		const auto& storage = dna.GaRawStorage();
		uint64_t acc = 0;
		unsigned accBits = 0;
		size_t w = 0;
		for (size_t k = 0; k < storage.size(); k++)
		{
			const unsigned n = blockCount(dna, k);
			const uint64_t bits = storage[k] & lowMask(2 * n);
			acc |= bits << accBits;
			if (accBits + 2 * n >= 64)
			{
				out.packed[w++] = acc;
				acc = accBits == 0 ? 0 : bits >> (64 - accBits);
				accBits = accBits + 2 * n - 64;
			}
			else
			{
				accBits += 2 * n;
			}
		}
		if (accBits > 0) out.packed[w++] = acc;
	}
	static void decodeCodes(const DNAString& dna, Seq& out)
	{
		out.packedMode = false;
		out.length = dna.size();
		out.codes.resize(out.length);
		const auto& storage = dna.GaRawStorage();
		size_t pos = 0;
		for (size_t k = 0; k < storage.size(); k++)
		{
			const unsigned n = blockCount(dna, k);
			const bool two = (storage[k] >> 63) != 0;
			for (unsigned j = 0; j < n; j++)
			{
				out.codes[pos++] = two ? static_cast<uint8_t>((storage[k] >> (2 * j)) & 3) : static_cast<uint8_t>((storage[k] >> (4 * j)) & 15);
			}
		}
	}
	// Reverse complement of a packed sequence: base p of the result is 3 - base (L-1-p) of the source.
	static void reverseComplementPacked(const Seq& source, Seq& out)
	{
		out.packedMode = true;
		out.length = source.length;
		const size_t length = source.length;
		const size_t words = (length + 31) / 32;
		out.packed.assign(words + 2, 0);
		for (size_t r = 0; r < words; r++)
		{
			const int64_t last = static_cast<int64_t>(length) - 1 - static_cast<int64_t>(32 * r); // source index of result base 32r
			const unsigned count = static_cast<unsigned>(std::min<int64_t>(32, last + 1));
			const int64_t first = last - count + 1;
			uint64_t x = readBits64(source.packed.data(), static_cast<uint64_t>(first) * 2) & lowMask(2 * count);
			x = reversePairs(x << (2 * (32 - count)));    // source base 'last' -> bits 0..1
			out.packed[r] = (~x) & lowMask(2 * count);     // complement: code XOR 3
		}
	}

	// A, C, G, T masks (bit 0..3) of DNAString 4-bit codes, via the letters "ACGTYRWSKMDVHBNN" that
	// DNAString::substr emits and the switch in AlignmentGraph::AddAmbiguousDinode.
	static constexpr uint8_t kAmbiguousMask[16] = { 1, 2, 4, 8, 2 | 8, 1 | 4, 1 | 8, 4 | 2, 4 | 8, 1 | 2, 1 | 4 | 8, 1 | 2 | 4, 1 | 2 | 8, 2 | 4 | 8, 15, 15 };

	static bool chunkAmbiguous(const Seq& seq, size_t offset, size_t size)
	{
		if (seq.packedMode) return false;
		for (size_t i = 0; i < size; i++) if (seq.codes[offset + i] >= 4) return true;
		return false;
	}
	static AlignmentGraph::NodeChunkSequence normalChunk(const Seq& seq, size_t offset, size_t size)
	{
		AlignmentGraph::NodeChunkSequence result;
		result.s[0] = 0;
		result.s[1] = 0;
		if (seq.packedMode)
		{
			const unsigned low = static_cast<unsigned>(std::min<size_t>(size, 32));
			result.s[0] = readBits64(seq.packed.data(), offset * 2) & lowMask(2 * low);
			if (size > 32) result.s[1] = readBits64(seq.packed.data(), (offset + 32) * 2) & lowMask(2 * static_cast<unsigned>(size - 32));
		}
		else
		{
			for (size_t i = 0; i < size; i++) result.s[i / 32] |= static_cast<uint64_t>(seq.codes[offset + i] & 3) << ((i % 32) * 2);
		}
		return result;
	}
	static AlignmentGraph::AmbiguousChunkSequence ambiguousChunk(const Seq& seq, size_t offset, size_t size)
	{
		AlignmentGraph::AmbiguousChunkSequence result;
		result.A = 0;
		result.C = 0;
		result.G = 0;
		result.T = 0;
		for (size_t i = 0; i < size; i++)
		{
			const uint8_t mask = kAmbiguousMask[seq.codes[offset + i]];
			if (mask & 1) result.A |= uint64_t(1) << i;
			if (mask & 2) result.C |= uint64_t(1) << i;
			if (mask & 4) result.G |= uint64_t(1) << i;
			if (mask & 8) result.T |= uint64_t(1) << i;
		}
		return result;
	}

	// ---------------------------------------------------------------- per bigraph node: count or fill
	struct Counts { size_t intermediates = 0; size_t normal = 0; size_t ambiguous = 0; };
	struct Bases { size_t intermediate = 0; size_t normal = 0; size_t ambiguous = 0; };

	// Mirrors AddNode (interval loop + lastAdded linking) and addIntermediateNodes (64-bp chunks from the
	// interval start, a new intermediate whenever the chunk ambiguity changes, edge current -> new).
	template <bool kFill>
	static Counts processNode(AlignmentGraph& g, size_t bigraphNode, const Seq& seq, const std::vector<size_t>& breakpoints, Bases bases)
	{
		Counts counts;
		size_t lastAdded = kNone;
		for (size_t b = 1; b < breakpoints.size(); b++)
		{
			if (breakpoints[b] == breakpoints[b - 1]) continue;
			const size_t start = breakpoints[b - 1], end = breakpoints[b];
			size_t current = kNone, chainFirst = kNone;
			bool currentlyAmbiguous = false;
			size_t currentStart = start;
			for (size_t offset = start; offset < end; offset += kSplit)
			{
				size_t size = kSplit;
				if (offset + size >= end) size = end - offset;
				const bool ambiguous = chunkAmbiguous(seq, offset, size);
				if (offset > start && ambiguous != currentlyAmbiguous)
				{
					const size_t newNode = bases.intermediate + counts.intermediates;
					if (kFill)
					{
						g.intermediateOutEdges[current].push_back(newNode);
						g.intermediateInEdges[newNode].push_back(current);
					}
					current = kNone;
					currentStart = offset;
				}
				if (current == kNone)
				{
					current = bases.intermediate + counts.intermediates;
					counts.intermediates++;
					if (chainFirst == kNone) chainFirst = current;
					currentlyAmbiguous = ambiguous;
					if (kFill)
					{
						g.firstDinodeOffset[current] = currentStart;
						g.intermediateBigraphNodeIDs[current] = bigraphNode;
						g.intermediateDinodesStart[current] = ambiguous
							? bases.ambiguous + counts.ambiguous + std::numeric_limits<size_t>::max() / 2
							: bases.normal + counts.normal;
						g.bigraphIntermediateList[bigraphNode].push_back(current);
					}
				}
				if (ambiguous)
				{
					if (kFill) g.ambiguousNodeSequences[bases.ambiguous + counts.ambiguous] = ambiguousChunk(seq, offset, size);
					counts.ambiguous++;
				}
				else
				{
					if (kFill) g.nodeSequences[bases.normal + counts.normal] = normalChunk(seq, offset, size);
					counts.normal++;
				}
				if (kFill) g.lastDinodeLength[current] = static_cast<uint8_t>(size);
			}
			if (lastAdded != kNone && kFill)
			{
				g.intermediateOutEdges[lastAdded].push_back(chainFirst);
				g.intermediateInEdges[chainFirst].push_back(lastAdded);
			}
			lastAdded = chainFirst;
		}
		return counts;
	}

	struct Scratch { Seq forward, backward; std::vector<size_t> breakpoints; };

	// Decodes both orientations of GFA node i into scratch. Returns false for an empty node.
	static void decodeNode(const GfaGraph& graph, size_t i, Scratch& scratch)
	{
		const DNAString& dna = graph.nodes[i];
		if (dna.size() > 0 && allTwoBit(dna))
		{
			decodePacked(dna, scratch.forward);
			reverseComplementPacked(scratch.forward, scratch.backward);
		}
		else
		{
			decodeCodes(dna, scratch.forward);
			if (dna.size() > 0) decodeCodes(dna.reverseComplement(), scratch.backward);
			else decodeCodes(dna, scratch.backward);
		}
	}
	static void sortedBreakpoints(const std::vector<std::vector<size_t>>& breakpoints, size_t bigraphNode, size_t length, std::vector<size_t>& out)
	{
		out = breakpoints[bigraphNode];
		out.push_back(0);
		out.push_back(length);
		std::sort(out.begin(), out.end());
	}

	// Replaces the upstream loop `for i: AddNode(2i, fw...); AddNode(2i+1, revcomp...)`.
	static void addNodes(AlignmentGraph& g, const GfaGraph& graph, const std::vector<std::vector<size_t>>& breakpoints)
	{
		GA_RANGE("gb_fast_add_nodes");
		const auto start = std::chrono::steady_clock::now();
		const size_t nodes = graph.nodes.size();
		const size_t bigraphNodes = nodes * 2;
		const size_t threadCount = threads();
		std::vector<Scratch> scratch(threadCount);
		std::vector<Counts> counts(bigraphNodes);
		std::vector<uint8_t> nameIsNumber(nodes);
		// Pass 1: counts (only nodes with 4-bit blocks need their bases; 2-bit-only nodes have no ambiguous chunk).
		auto step = std::chrono::steady_clock::now();
		parallelFor(threadCount, nodes, 256, [&](size_t t, size_t i)
		{
			Scratch& s = scratch[t];
			const DNAString& dna = graph.nodes[i];
			if (dna.size() > 0 && allTwoBit(dna))
			{
				s.forward.packedMode = true; s.forward.length = dna.size();
				s.backward.packedMode = true; s.backward.length = dna.size();
			}
			else
			{
				decodeNode(graph, i, s);
			}
			AlignmentGraph& unused = g;
			sortedBreakpoints(breakpoints, 2 * i, dna.size(), s.breakpoints);
			counts[2 * i] = processNode<false>(unused, 2 * i, s.forward, s.breakpoints, Bases {});
			sortedBreakpoints(breakpoints, 2 * i + 1, dna.size(), s.breakpoints);
			counts[2 * i + 1] = processNode<false>(unused, 2 * i + 1, s.backward, s.breakpoints, Bases {});
			nameIsNumber[i] = isNumber(graph.OriginalNodeName(i)) ? 1 : 0;
		});
		const double countMs = msSince(step);
		// Exclusive prefix sums (bigraph node order = upstream AddNode order).
		step = std::chrono::steady_clock::now();
		std::vector<Bases> bases(bigraphNodes);
		Bases total;
		for (size_t b = 0; b < bigraphNodes; b++)
		{
			bases[b] = total;
			total.intermediate += counts[b].intermediates;
			total.normal += counts[b].normal;
			total.ambiguous += counts[b].ambiguous;
		}
		// Sizing (upstream state at this point is empty vectors after ReserveNodes).
		g.originalNodeName.resize(bigraphNodes);
		g.bigraphIntermediateList.resize(bigraphNodes);
		g.originalNodeSize.resize(bigraphNodes);
		g.reverse.resize(bigraphNodes);
		g.lastDinodeLength.resize(total.intermediate);
		g.firstDinodeOffset.resize(total.intermediate);
		g.intermediateBigraphNodeIDs.resize(total.intermediate);
		g.intermediateDinodesStart.resize(total.intermediate);
		g.intermediateInEdges.resize(total.intermediate);
		g.intermediateOutEdges.resize(total.intermediate);
		g.nodeSequences.resize(total.normal);
		g.ambiguousNodeSequences.resize(total.ambiguous);
		size_t bpSize = 0;
		bool allNumbers = g.allNodeNamesAreNumbers;
		for (size_t i = 0; i < nodes; i++)
		{
			const size_t size = graph.nodes[i].size();
			g.originalNodeSize[2 * i] = size;
			g.originalNodeSize[2 * i + 1] = size;
			g.reverse[2 * i] = false;
			g.reverse[2 * i + 1] = true;
			bpSize += 2 * size;
			if (!nameIsNumber[i]) allNumbers = false;
		}
		g.bpSize += bpSize;
		g.allNodeNamesAreNumbers = allNumbers;
		const double sizeMs = msSince(step);
		// Pass 2: fill.
		step = std::chrono::steady_clock::now();
		parallelFor(threadCount, nodes, 256, [&](size_t t, size_t i)
		{
			Scratch& s = scratch[t];
			const DNAString& dna = graph.nodes[i];
			decodeNode(graph, i, s);
			const std::string name = graph.OriginalNodeName(i);
			g.originalNodeName[2 * i] = name;
			g.originalNodeName[2 * i + 1] = name;
			sortedBreakpoints(breakpoints, 2 * i, dna.size(), s.breakpoints);
			processNode<true>(g, 2 * i, s.forward, s.breakpoints, bases[2 * i]);
			sortedBreakpoints(breakpoints, 2 * i + 1, dna.size(), s.breakpoints);
			processNode<true>(g, 2 * i + 1, s.backward, s.breakpoints, bases[2 * i + 1]);
		});
		const double fillMs = msSince(step);
		std::fprintf(stderr, "GBUILDFAST threads=%zu bigraph_nodes=%zu intermediates=%zu normal_dinodes=%zu ambiguous_dinodes=%zu count_ms=%.1f size_ms=%.1f fill_ms=%.1f total_ms=%.1f\n",
			threadCount, bigraphNodes, total.intermediate, total.normal, total.ambiguous, countMs, sizeMs, fillMs, msSince(start));
	}

	// ---------------------------------------------------------------- verification against the upstream loop
	static std::unique_ptr<AlignmentGraph>& reference() { static std::unique_ptr<AlignmentGraph> value; return value; }

	template <typename T>
	static bool sameVector(const char* name, const std::vector<T>& a, const std::vector<T>& b, bool& ok)
	{
		if (a.size() != b.size())
		{
			std::fprintf(stderr, "GBUILDVERIFY field=%s FAIL size %zu vs %zu\n", name, a.size(), b.size());
			ok = false;
			return false;
		}
		for (size_t i = 0; i < a.size(); i++)
		{
			if (!(a[i] == b[i]))
			{
				std::fprintf(stderr, "GBUILDVERIFY field=%s FAIL first mismatch at %zu\n", name, i);
				ok = false;
				return false;
			}
		}
		return true;
	}
	static bool sameChunks(const std::vector<AlignmentGraph::NodeChunkSequence>& a, const std::vector<AlignmentGraph::NodeChunkSequence>& b, bool& ok)
	{
		if (a.size() != b.size()) { std::fprintf(stderr, "GBUILDVERIFY field=nodeSequences FAIL size %zu vs %zu\n", a.size(), b.size()); ok = false; return false; }
		for (size_t i = 0; i < a.size(); i++)
		{
			if (a[i].s[0] != b[i].s[0] || a[i].s[1] != b[i].s[1]) { std::fprintf(stderr, "GBUILDVERIFY field=nodeSequences FAIL first mismatch at %zu\n", i); ok = false; return false; }
		}
		return true;
	}
	static bool sameAmbiguous(const std::vector<AlignmentGraph::AmbiguousChunkSequence>& a, const std::vector<AlignmentGraph::AmbiguousChunkSequence>& b, bool& ok)
	{
		if (a.size() != b.size()) { std::fprintf(stderr, "GBUILDVERIFY field=ambiguousNodeSequences FAIL size %zu vs %zu\n", a.size(), b.size()); ok = false; return false; }
		for (size_t i = 0; i < a.size(); i++)
		{
			if (a[i].A != b[i].A || a[i].C != b[i].C || a[i].G != b[i].G || a[i].T != b[i].T) { std::fprintf(stderr, "GBUILDVERIFY field=ambiguousNodeSequences FAIL first mismatch at %zu\n", i); ok = false; return false; }
		}
		return true;
	}
	static void compare(const char* stage, const AlignmentGraph& a, const AlignmentGraph& b)
	{
		bool ok = true;
		if (a.bpSize != b.bpSize) { std::fprintf(stderr, "GBUILDVERIFY field=bpSize FAIL\n"); ok = false; }
		if (a.allNodeNamesAreNumbers != b.allNodeNamesAreNumbers) { std::fprintf(stderr, "GBUILDVERIFY field=allNodeNamesAreNumbers FAIL\n"); ok = false; }
		if (a.firstAmbiguous != b.firstAmbiguous) { std::fprintf(stderr, "GBUILDVERIFY field=firstAmbiguous FAIL\n"); ok = false; }
		if (a.finalized != b.finalized) { std::fprintf(stderr, "GBUILDVERIFY field=finalized FAIL\n"); ok = false; }
		sameVector("originalNodeName", a.originalNodeName, b.originalNodeName, ok);
		sameVector("bigraphIntermediateList", a.bigraphIntermediateList, b.bigraphIntermediateList, ok);
		sameVector("originalNodeSize", a.originalNodeSize, b.originalNodeSize, ok);
		sameVector("chainNumber", a.chainNumber, b.chainNumber, ok);
		sameVector("chainApproxPos", a.chainApproxPos, b.chainApproxPos, ok);
		sameVector("reverse", a.reverse, b.reverse, ok);
		sameVector("partOfStronglyConnectedComponent", a.partOfStronglyConnectedComponent, b.partOfStronglyConnectedComponent, ok);
		sameVector("componentNumber", a.componentNumber, b.componentNumber, ok);
		sameVector("lastDinodeLength", a.lastDinodeLength, b.lastDinodeLength, ok);
		sameVector("firstDinodeOffset", a.firstDinodeOffset, b.firstDinodeOffset, ok);
		sameVector("intermediateBigraphNodeIDs", a.intermediateBigraphNodeIDs, b.intermediateBigraphNodeIDs, ok);
		sameVector("intermediateDinodesStart", a.intermediateDinodesStart, b.intermediateDinodesStart, ok);
		sameVector("intermediateInEdges", a.intermediateInEdges, b.intermediateInEdges, ok);
		sameVector("intermediateOutEdges", a.intermediateOutEdges, b.intermediateOutEdges, ok);
		sameChunks(a.nodeSequences, b.nodeSequences, ok);
		sameAmbiguous(a.ambiguousNodeSequences, b.ambiguousNodeSequences, ok);
		if (a.firstOfIntermediates.size() != b.firstOfIntermediates.size()) { std::fprintf(stderr, "GBUILDVERIFY field=firstOfIntermediates FAIL size\n"); ok = false; }
		else
		{
			for (size_t i = 0; i < a.firstOfIntermediates.size(); i++)
			{
				if (a.firstOfIntermediates.get(i) != b.firstOfIntermediates.get(i)) { std::fprintf(stderr, "GBUILDVERIFY field=firstOfIntermediates FAIL at %zu\n", i); ok = false; break; }
			}
		}
		std::fprintf(stderr, "GBUILDVERIFY stage=%s result=%s bigraph_nodes=%zu intermediates=%zu normal_dinodes=%zu ambiguous_dinodes=%zu\n", stage, ok ? "OK" : "FAIL",
			a.originalNodeName.size(), a.intermediateBigraphNodeIDs.size(), a.nodeSequences.size(), a.ambiguousNodeSequences.size());
	}

	// Called right after the fast node loop: builds the reference with the upstream loop and compares.
	static void verifyNodes(const AlignmentGraph& result, const GfaGraph& graph, const std::vector<std::vector<size_t>>& breakpoints, size_t estimatedDigraphNodes)
	{
		GA_RANGE("gb_verify_upstream_nodes");
		auto& ref = reference();
		ref.reset(new AlignmentGraph);
		ref->ReserveNodes(graph.nodes.size() * 2, estimatedDigraphNodes);
		for (size_t i = 0; i < graph.nodes.size(); i++)
		{
			std::string name = graph.OriginalNodeName(i);
			{
				std::vector<size_t> breakpointsFw = breakpoints[i * 2];
				breakpointsFw.push_back(0);
				breakpointsFw.push_back(graph.nodes[i].size());
				std::sort(breakpointsFw.begin(), breakpointsFw.end());
				ref->AddNode((size_t)(i * 2), graph.nodes[i], name, false, breakpointsFw);
			}
			{
				std::vector<size_t> breakpointsBw = breakpoints[i * 2 + 1];
				breakpointsBw.push_back(0);
				breakpointsBw.push_back(graph.nodes[i].size());
				std::sort(breakpointsBw.begin(), breakpointsBw.end());
				ref->AddNode((size_t)(i * 2 + 1), graph.nodes[i].reverseComplement(), name, true, breakpointsBw);
			}
		}
		compare("nodes", result, *ref);
	}
	static void verifyEdge(size_t from, size_t to, size_t overlap)
	{
		if (reference()) reference()->AddEdgeNodeId(from, to, overlap);
	}
	// G8: while verifyFinal finalizes the reference graph, Finalize takes the upstream path (serial findChains and asserts),
	// so GA_GRAPHBUILD_VERIFY=1 compares the fast Finalize steps against upstream code.
	static bool& forceUpstream() { static bool value = false; return value; }
	static bool fastFinalize() { return mode() == Cpu && !forceUpstream(); }

	// G8: AlignmentGraph::findChains (fin_find_chains 1.87 s on one thread, full graph t20). Same result bit for bit:
	// - chainTips / chainCycles: upstream member functions, unchanged.
	// - bubbles: findBubble and the traversal in chainBubble only read the graph and ignorableTip (final after
	//   chainCycles), so for every node the bubble end and the visit order are computed on all threads; the merges are
	//   then applied serially in the upstream order (node by node, visit order), giving the same parent/rank state.
	// - union-find: the same union by rank and full path compression as upstream find/merge, without the heap stack.
	// - chainApproxPos: fixChainApproxPos only visits nodes of the start node's chain, so chains are independent; each
	//   chain is processed on one thread with its nodes in increasing index order, as in the upstream loop.
	static size_t ufFind(std::vector<size_t>& parent, size_t item)
	{
		size_t root = item;
		while (parent[root] != root) root = parent[root];
		while (parent[item] != root)
		{
			const size_t next = parent[item];
			parent[item] = root;
			item = next;
		}
		return root;
	}
	static void ufMerge(std::vector<size_t>& parent, std::vector<size_t>& rank, size_t left, size_t right)
	{
		left = ufFind(parent, left);
		right = ufFind(parent, right);
		if (rank[left] < rank[right]) std::swap(left, right);
		parent[right] = left;
		if (rank[left] == rank[right]) rank[left] += 1;
	}
	static void findChains(AlignmentGraph& g)
	{
		GaLapTimer timer("fc_tips");
		g.chainNumber.resize(g.BigraphNodeCount(), std::numeric_limits<size_t>::max());
		for (size_t i = 0; i < g.chainNumber.size(); i++) g.chainNumber[i] = i;
		std::vector<bool> ignorableTip;
		ignorableTip.resize(g.intermediateInEdges.size(), false);
		std::vector<size_t> rank;
		rank.resize(g.chainNumber.size(), 0);
		auto tipChainers = g.chainTips(rank, ignorableTip);
		timer.lap("fc_tips", "fc_cycles");
		g.chainCycles(rank, ignorableTip);
		timer.lap("fc_cycles", "fc_bubbles_parallel");
		const size_t nodes = g.bigraphIntermediateList.size();
		// visits[i]: empty = no bubble; otherwise bubbleEnd followed by the nodes chainBubble merges, in its order
		std::vector<std::vector<size_t>> visits(nodes);
		parallelRange(nodes, 1024, [&](size_t i)
		{
			const size_t start = g.bigraphIntermediateList[i].back();
			bool hasBubble;
			size_t bubbleEnd;
			std::tie(hasBubble, bubbleEnd) = g.findBubble(start, ignorableTip);
			if (!hasBubble) return;
			auto& out = visits[i];
			out.push_back(bubbleEnd);
			std::unordered_set<size_t> visited;
			std::vector<size_t> stack;
			stack.push_back(start);
			while (stack.size() > 0)
			{
				const size_t top = stack.back();
				stack.pop_back();
				if (visited.count(top) == 1) continue;
				if (ignorableTip[top]) continue;
				visited.insert(top);
				out.push_back(top);
				for (const auto neighbor : g.intermediateOutEdges[top])
				{
					if (visited.count(neighbor) == 1) continue;
					if (neighbor == bubbleEnd) continue;
					stack.push_back(neighbor);
				}
			}
		});
		timer.lap("fc_bubbles_parallel", "fc_bubbles_merge");
		size_t bubbles = 0;
		for (size_t i = 0; i < nodes; i++)
		{
			const auto& out = visits[i];
			if (out.empty()) continue;
			bubbles++;
			const size_t startNode = g.intermediateBigraphNodeIDs[g.bigraphIntermediateList[i].back()];
			ufMerge(g.chainNumber, rank, startNode, g.intermediateBigraphNodeIDs[out[0]]);
			for (size_t j = 1; j < out.size(); j++) ufMerge(g.chainNumber, rank, startNode, g.intermediateBigraphNodeIDs[out[j]]);
		}
		std::vector<std::vector<size_t>>().swap(visits);
		timer.lap("fc_bubbles_merge", "fc_tip_merges");
		for (auto& pair : tipChainers)
		{
			size_t uniqueNeighbor = std::numeric_limits<size_t>::max();
			for (auto n : pair.second)
			{
				if (uniqueNeighbor == std::numeric_limits<size_t>::max()) uniqueNeighbor = n;
				if (uniqueNeighbor != n)
				{
					uniqueNeighbor = std::numeric_limits<size_t>::max()-1;
					break;
				}
			}
			assert(uniqueNeighbor != std::numeric_limits<size_t>::max());
			if (uniqueNeighbor == std::numeric_limits<size_t>::max()-1) continue;
			ufMerge(g.chainNumber, rank, pair.first, *pair.second.begin());
		}
		for (size_t i = 0; i < g.chainNumber.size(); i++) ufFind(g.chainNumber, i);
		timer.lap("fc_tip_merges", "fc_approx_pos");
		const size_t count = g.BigraphNodeCount();
		g.chainApproxPos.resize(count, std::numeric_limits<size_t>::max());
		// nodes grouped by chain (counting sort, stable: increasing index inside a chain); chain ids are roots < count
		std::vector<size_t> chainBegin(count + 1, 0), members(count);
		for (size_t i = 0; i < count; i++) chainBegin[g.chainNumber[i] + 1]++;
		for (size_t c = 0; c < count; c++) chainBegin[c + 1] += chainBegin[c];
		{
			std::vector<size_t> fill(chainBegin.begin(), chainBegin.end() - 1);
			for (size_t i = 0; i < count; i++) members[fill[g.chainNumber[i]]++] = i;
		}
		parallelRange(count, 4096, [&](size_t chain)
		{
			for (size_t k = chainBegin[chain]; k < chainBegin[chain + 1]; k++)
			{
				const size_t i = members[k];
				if (g.chainApproxPos[i] == std::numeric_limits<size_t>::max()) g.fixChainApproxPos(i);
			}
		});
		timer.lap("fc_approx_pos");
		std::fprintf(stderr, "GBUILDCHAINS bubbles=%zu tip_chainers=%zu threads=%zu\n", bubbles, tipChainers.size(), threads());
	}

	// G8 (profile full339-t20-g8h: fin_asserts_post 2.1 s on one thread). The read-only consistency checks at the end of
	// AlignmentGraph::Finalize, the same assert() expressions as upstream, spread over threads (dynamic blocks). The
	// state is final and not modified; only which failing assert fires first may differ. Used in GA_GRAPHBUILD_MODE=cpu.
	template <typename F>
	static void parallelRange(size_t count, size_t block, F function)
	{
		std::atomic<size_t> next { 0 };
		std::vector<std::thread> pool;
		const size_t threadCount = std::min(threads(), std::max<size_t>(1, (count + block - 1) / block));
		for (size_t t = 0; t < threadCount; t++)
		{
			pool.emplace_back([&]()
			{
				for (size_t begin = next.fetch_add(block); begin < count; begin = next.fetch_add(block))
				{
					const size_t end = std::min(count, begin + block);
					for (size_t i = begin; i < end; i++) function(i);
				}
			});
		}
		for (auto& thread : pool) thread.join();
	}
	static void parallelPostAsserts(const AlignmentGraph& g)
	{
		assert(g.chainNumber.size() == g.BigraphNodeCount());
		assert(g.chainApproxPos.size() == g.BigraphNodeCount());
		assert(g.nodeSequences.size() + g.ambiguousNodeSequences.size() == g.NodeSize());
		assert(g.firstOfIntermediates.size() == g.NodeSize()+1);
		assert(g.originalNodeName.size() == g.BigraphNodeCount());
		assert(g.bigraphIntermediateList.size() == g.BigraphNodeCount());
		assert(g.originalNodeSize.size() == g.BigraphNodeCount());
		assert(g.chainNumber.size() == g.BigraphNodeCount());
		assert(g.chainApproxPos.size() == g.BigraphNodeCount());
		assert(g.reverse.size() == g.BigraphNodeCount());
		assert(g.componentNumber.size() == g.lastDinodeLength.size());
		assert(g.componentNumber.size() == g.firstDinodeOffset.size());
		assert(g.componentNumber.size() == g.intermediateBigraphNodeIDs.size());
		assert(g.componentNumber.size() == g.intermediateDinodesStart.size());
		assert(g.componentNumber.size() == g.intermediateInEdges.size());
		assert(g.componentNumber.size() == g.intermediateOutEdges.size());
		parallelRange(g.BigraphNodeCount(), 1 << 14, [&](size_t i)
		{
			size_t intermediateLenSum = 0;
			for (auto interNode : g.bigraphIntermediateList[i])
			{
				assert(g.intermediateBigraphNodeIDs[interNode] == i);
				intermediateLenSum += g.intermediateNodeLength(interNode);
			}
			for (size_t j = 1; j < g.bigraphIntermediateList[i].size(); j++)
			{
				assert(g.firstDinodeOffset[g.bigraphIntermediateList[i][j]] > g.firstDinodeOffset[g.bigraphIntermediateList[i][j-1]]);
			}
			assert(intermediateLenSum == g.BigraphNodeSize(i));
			(void)intermediateLenSum;
		});
		parallelRange(g.intermediateBigraphNodeIDs.size(), 1 << 14, [&](size_t i)
		{
			assert(i == 0 || g.intermediateDinodesStart[i] > g.intermediateDinodesStart[i-1]);
			size_t bigraphNodeId = g.intermediateBigraphNodeIDs[i];
			assert(std::find(g.bigraphIntermediateList[bigraphNodeId].begin(), g.bigraphIntermediateList[bigraphNodeId].end(), i) != g.bigraphIntermediateList[bigraphNodeId].end());
			for (auto neighborDinode : g.intermediateOutEdges[i])
			{
				size_t neighbor = g.digraphToIntermediate(neighborDinode);
				assert(g.componentNumber[neighbor] >= g.componentNumber[i]);
				size_t last = g.intermediateLastDinode(i);
				assert(std::find(g.intermediateInEdges[neighbor].begin(), g.intermediateInEdges[neighbor].end(), last) != g.intermediateInEdges[neighbor].end());
				(void)neighbor; (void)last;
			}
			for (auto neighborDinode : g.intermediateInEdges[i])
			{
				size_t neighbor = g.digraphToIntermediate(neighborDinode);
				assert(g.componentNumber[neighbor] <= g.componentNumber[i]);
				size_t first = g.intermediateDinodesStart[i];
				assert(std::find(g.intermediateOutEdges[neighbor].begin(), g.intermediateOutEdges[neighbor].end(), first) != g.intermediateOutEdges[neighbor].end());
				(void)neighbor; (void)first;
			}
			assert(g.lastDinodeLength[i] == g.NodeLength(g.intermediateLastDinode(i)));
			(void)bigraphNodeId;
		});
		parallelRange(g.NodeSize(), 1 << 16, [&](size_t i)
		{
			for (auto neighbor : g.OutNeighbors(i))
			{
				assert(neighbor < g.NodeSize());
				auto other = g.InNeighbors(neighbor);
				assert(std::find(other.begin(), other.end(), i) != other.end());
				(void)other;
			}
			for (auto neighbor : g.InNeighbors(i))
			{
				assert(neighbor < g.NodeSize());
				auto other = g.OutNeighbors(neighbor);
				assert(std::find(other.begin(), other.end(), i) != other.end());
				(void)other;
			}
		});
	}
	static void verifyFinal(const AlignmentGraph& result)
	{
		auto& ref = reference();
		if (!ref) return;
		GA_RANGE("gb_verify_upstream_finalize");
		forceUpstream() = true;
		ref->Finalize(64);
		forceUpstream() = false;
		compare("finalize", result, *ref);
		ref.reset();
	}
};

#endif
