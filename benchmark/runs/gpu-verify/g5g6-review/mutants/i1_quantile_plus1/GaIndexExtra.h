#ifndef GaIndexExtra_h
#define GaIndexExtra_h

// G6: the two remaining serial CPU steps of the minimizer index. GA_INDEXEXTRA_MODE=original|fast (default
// original), GA_INDEXEXTRA_VERIFY=1 also runs the upstream code and compares (INDEXEXTRAVERIFY lines).
//
// node offsets (MinimizerSeeder::initMinimizers): upstream fills std::unordered_map<bigraph node, start> with two
//   operator[] per digraph node (121 M) in one thread. Value = max(0, NodeOffset(i) of dinodes whose in-neighbour
//   lies in another bigraph node); every bigraph node that owns a dinode is a key. The fast path computes the same
//   maxima in parallel (atomic max) and inserts the same key/value pairs. The map is only looked up (find/at),
//   never iterated, so insertion order does not matter.
// frequencies (MinimizerSeeder::initMaxCount): upstream collects every minimizer's position count, sorts all of
//   them and reads one element: maxCount = sorted[index] + 1. The fast path returns the same order statistic from
//   a parallel histogram (values < 65536) plus nth_element over the rare larger values.

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <sched.h>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>
#include "AlignmentGraph.h"

struct GaIndexExtra
{
	static bool fast()
	{
		const char* text = std::getenv("GA_INDEXEXTRA_MODE");
		if (text == nullptr || std::string(text) == "original") return false;
		if (std::string(text) == "fast") return true;
		fprintf(stderr, "GA_INDEXEXTRA_MODE must be original or fast\n");
		std::abort();
	}
	static bool verify()
	{
		const char* text = std::getenv("GA_INDEXEXTRA_VERIFY");
		return text != nullptr && std::string(text) == "1";
	}
	static size_t threads()
	{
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
					function(t, begin, end);
				}
			});
		}
		for (auto& thread : pool) thread.join();
	}

	// Upstream loop, verbatim (used by the verification).
	static std::unordered_map<size_t, size_t> nodeOffsetsUpstream(const AlignmentGraph& graph)
	{
		std::unordered_map<size_t, size_t> nodeMinimizerStart;
		for (size_t i = 0; i < graph.NodeSize(); i++)
		{
			nodeMinimizerStart[graph.BigraphNodeID(i)] = std::max(nodeMinimizerStart[graph.BigraphNodeID(i)], (size_t)0);
			bool skipStart = false;
			for (auto n : graph.InNeighbors(i))
			{
				if (graph.BigraphNodeID(n) != graph.BigraphNodeID(i))
				{
					skipStart = true;
					break;
				}
			}
			if (skipStart)
			{
				nodeMinimizerStart[graph.BigraphNodeID(i)] = std::max(nodeMinimizerStart[graph.BigraphNodeID(i)], graph.NodeOffset(i));
			}
		}
		return nodeMinimizerStart;
	}

	static void nodeOffsets(const AlignmentGraph& graph, size_t numThreads, std::unordered_map<size_t, size_t>& nodeMinimizerStart)
	{
		const auto start = std::chrono::steady_clock::now();
		const size_t threadCount = std::max<size_t>(1, numThreads);
		const size_t bigraphCount = graph.BigraphNodeCount();
		std::vector<std::atomic<size_t>> value(bigraphCount);
		std::vector<std::atomic<uint8_t>> present(bigraphCount);
		for (size_t i = 0; i < bigraphCount; i++) { value[i].store(0, std::memory_order_relaxed); present[i].store(0, std::memory_order_relaxed); }
		std::atomic<bool> outOfRange { false };
		parallelFor(threadCount, graph.NodeSize(), 1 << 16, [&](size_t, size_t begin, size_t end)
		{
			for (size_t i = begin; i < end; i++)
			{
				const size_t bigraph = graph.BigraphNodeID(i);
				if (bigraph >= bigraphCount) { outOfRange = true; return; }
				if (present[bigraph].load(std::memory_order_relaxed) == 0) present[bigraph].store(1, std::memory_order_relaxed);
				bool skipStart = false;
				for (auto n : graph.InNeighbors(i))
				{
					if (graph.BigraphNodeID(n) != bigraph)
					{
						skipStart = true;
						break;
					}
				}
				if (!skipStart) continue;
				const size_t offset = graph.NodeOffset(i);
				size_t current = value[bigraph].load(std::memory_order_relaxed);
				while (offset > current && !value[bigraph].compare_exchange_weak(current, offset, std::memory_order_relaxed)) {}
			}
		});
		const double parallelMs = msSince(start);
		if (outOfRange)
		{
			// Not expected (bigraph ids index originalNodeName); keep upstream behaviour if it ever happens.
			fprintf(stderr, "INDEXEXTRA node_offsets fallback=out_of_range\n");
			nodeMinimizerStart = nodeOffsetsUpstream(graph);
			return;
		}
		size_t keys = 0;
		for (size_t i = 0; i < bigraphCount; i++) keys += present[i].load(std::memory_order_relaxed);
		nodeMinimizerStart.reserve(keys);
		for (size_t i = 0; i < bigraphCount; i++)
		{
			if (present[i].load(std::memory_order_relaxed)) nodeMinimizerStart.emplace(i, value[i].load(std::memory_order_relaxed));
		}
		fprintf(stderr, "INDEXEXTRA node_offsets threads=%zu dinodes=%zu keys=%zu parallel_ms=%.1f total_ms=%.1f\n",
			threadCount, graph.NodeSize(), keys, parallelMs, msSince(start));
		if (verify())
		{
			const auto t = std::chrono::steady_clock::now();
			const auto reference = nodeOffsetsUpstream(graph);
			const bool ok = reference == nodeMinimizerStart;
			size_t nonzero = 0;
			for (const auto& pair : reference) nonzero += pair.second != 0;
			fprintf(stderr, "INDEXEXTRAVERIFY stage=node_offsets result=%s keys=%zu reference_keys=%zu nonzero=%zu reference_ms=%.1f\n",
				ok ? "OK" : "FAIL", nodeMinimizerStart.size(), reference.size(), nonzero, msSince(t));
		}
	}

	// count(bucket, i) = getStart(bucket, i+1) - getStart(bucket, i) for i < keys(bucket)-1 (upstream initMaxCount).
	template <typename Keys, typename Count>
	static size_t maxCount(size_t bucketCount, Keys keys, Count count, double keepLeastFrequentFraction)
	{
		const auto start = std::chrono::steady_clock::now();
		const size_t threadCount = threads();
		std::vector<size_t> offset(bucketCount + 1, 0);
		for (size_t b = 0; b < bucketCount; b++) offset[b + 1] = offset[b] + (keys(b) == 0 ? 0 : keys(b) - 1);
		const size_t total = offset[bucketCount];
		if (total == 0)
		{
			fprintf(stderr, "INDEXEXTRA frequencies counts=0\n");
			return 0;   // upstream: maxCount stays 0
		}
		constexpr size_t kSmall = 1 << 16;
		std::vector<std::vector<size_t>> histogram(threadCount, std::vector<size_t>(kSmall, 0));
		std::vector<std::vector<size_t>> large(threadCount);
		parallelFor(threadCount, total, 1 << 20, [&](size_t t, size_t begin, size_t end)
		{
			size_t b = std::upper_bound(offset.begin(), offset.end(), begin) - offset.begin() - 1;
			std::vector<size_t>& h = histogram[t];
			for (size_t g = begin; g < end; g++)
			{
				while (g >= offset[b + 1]) b++;
				const size_t c = count(b, g - offset[b]);
				if (c < kSmall) h[c]++;
				else large[t].push_back(c);
			}
		});
		size_t index = total * keepLeastFrequentFraction + 1;
		if (index > total) index = total;
		if (index == total) index = total - 1;
		size_t seen = 0, result = 0;
		bool found = false;
		for (size_t v = 0; v < kSmall && !found; v++)
		{
			size_t h = 0;
			for (size_t t = 0; t < threadCount; t++) h += histogram[t][v];
			if (index < seen + h) { result = v; found = true; }
			seen += h;
		}
		size_t largeCount = 0;
		if (!found)
		{
			std::vector<size_t> rest;
			for (auto& l : large) rest.insert(rest.end(), l.begin(), l.end());
			largeCount = rest.size();
			const size_t k = index - seen;
			std::nth_element(rest.begin(), rest.begin() + k, rest.end());
			result = rest[k];
		}
		else
		{
			for (auto& l : large) largeCount += l.size();
		}
		fprintf(stderr, "INDEXEXTRA frequencies threads=%zu counts=%zu large=%zu index=%zu max_count=%zu total_ms=%.1f\n",
			threadCount, total, largeCount, index, result + 1, msSince(start));
		if (verify())
		{
			const auto t = std::chrono::steady_clock::now();
			std::vector<size_t> counts;
			for (size_t b = 0; b < bucketCount; b++)
			{
				if (keys(b) == 0) continue;
				for (size_t i = 0; i < keys(b) - 1; i++) counts.push_back(count(b, i));
			}
			std::sort(counts.begin(), counts.end());
			const size_t reference = counts[index] + 1;
			fprintf(stderr, "INDEXEXTRAVERIFY stage=frequencies result=%s max_count=%zu reference=%zu counts=%zu reference_ms=%.1f\n",
				reference == result + 1 ? "OK" : "FAIL", result + 1, reference, counts.size(), msSince(t));
		}
		return result + 1;
	}
};

#endif
