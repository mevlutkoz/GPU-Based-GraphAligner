#pragma once
// D0 (gpu/DP_PLAN.md): one record per DP table ("job") and one per read. Diagnosis only, never used for speedup numbers.
// D0_COUNTS adds counters inside the column loop; that build is used for counts only, not for times.

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdlib>
#include <fstream>
#include <limits>
#include <mutex>
#include <string>
#include <x86intrin.h>

namespace D0 {
using Clock = std::chrono::steady_clock;
inline long long since(Clock::time_point begin) { return std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - begin).count(); }

// Outside the template: job and read rows share one stream and one lock.
inline std::mutex outputMutex;
inline std::ofstream& outputStream(const char* path)
{
	static std::ofstream output(path, std::ios::out);
	return output;
}

template<class... Fields>
void record(const char* kind, const Fields&... fields)
{
	static const char* path = std::getenv("GRAPHALIGNER_D0_TSV");
	if (!path || !*path) return;
	std::lock_guard<std::mutex> lock(outputMutex);
	auto& output = outputStream(path);
	output << kind;
	((output << '\t' << fields), ...);
	output << '\n';
	if (!output) std::abort();
}

struct Counters {
	uint64_t slices = 0, emptySlices = 0, visits = 0, ambiguousVisits = 0, nodes = 0, maxSliceNodes = 0, maxSliceVisits = 0, cells = 0, maxSliceCells = 0;
	uint64_t pops = 0, tiedPops = 0, inserts = 0, liveEdges = 0, maxLiveEdges = 0, maxHeap = 0, maxIncoming = 0, xdropResets = 0;
	int64_t maxScoreEnd = std::numeric_limits<int64_t>::min(), minX = std::numeric_limits<int64_t>::max(), maxX = std::numeric_limits<int64_t>::min();
	uint64_t sliceTsc = 0, scanTsc = 0, nodeTsc = 0;
	uint64_t xscoreCalls = 0, xscoreIterations = 0, mergeCalls = 0;
};
inline thread_local Counters c;
inline thread_local int direction = -1;
inline thread_local size_t cluster = 0;
inline thread_local const std::string* read = nullptr;

struct Job {
	size_t seeds, bases, numSlices;
	Clock::time_point begin = Clock::now();
	uint64_t beginTsc = __rdtsc(), tableTsc = 0;
	long long tableNs = -1, traceNs = -1;
	long long traces = -1; // stays -1 if an assertion unwinds the job
	Job(size_t seeds, size_t bases, size_t numSlices) : seeds(seeds), bases(bases), numSlices(numSlices) { c = {}; }
	void tableDone() { tableTsc = __rdtsc() - beginTsc; tableNs = since(begin); }
	void finish(size_t count) { traceNs = since(begin) - tableNs; traces = count; }
	~Job()
	{
		record("job", read ? *read : std::string("?"), cluster, direction, seeds, bases, numSlices, traces, tableNs, traceNs, tableTsc,
		       c.sliceTsc, c.scanTsc, c.nodeTsc, c.slices, c.emptySlices, c.visits, c.ambiguousVisits, c.nodes, c.maxSliceNodes,
		       c.maxSliceVisits, c.cells, c.maxSliceCells, c.pops, c.tiedPops, c.inserts, c.maxLiveEdges, c.maxHeap, c.maxIncoming,
		       c.xdropResets, c.maxScoreEnd, c.minX, c.maxX, c.xscoreCalls, c.xscoreIterations, c.mergeCalls);
	}
};

struct Read {
	const std::string& name;
	size_t bases;
	Clock::time_point begin = Clock::now();
	long long seedNs = 0, clusterNs = 0, extensionNs = 0;
	Read(const std::string& name, size_t bases) : name(name), bases(bases) {}
	~Read() { record("read", name, bases, since(begin), seedNs, clusterNs, extensionNs); }
};
}
