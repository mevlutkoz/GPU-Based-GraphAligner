#pragma once

#include <chrono>
#include <cstdlib>
#include <fstream>
#include <mutex>
#include <string>
#include <time.h>

namespace A0 {
using Clock = std::chrono::steady_clock;

inline long long ns(Clock::duration duration)
{
	return std::chrono::duration_cast<std::chrono::nanoseconds>(duration).count();
}

inline long long threadCpu()
{
	timespec value {};
	clock_gettime(CLOCK_THREAD_CPUTIME_ID, &value);
	return value.tv_sec * 1000000000LL + value.tv_nsec;
}

struct Timer {
	Clock::time_point begin = Clock::now();
	long long cpu = threadCpu();
	long long wallNs() const { return ns(Clock::now() - begin); }
	long long cpuNs() const { return threadCpu() - cpu; }
};

inline std::mutex outputMutex;

inline std::ofstream& outputStream(const char* path)
{
	static std::ofstream output(path, std::ios::out);
	return output;
}

template<class... Fields>
void record(const char* kind, const Fields&... fields)
{
	static const char* path = std::getenv("GRAPHALIGNER_A0_TSV");
	if (!path || !*path) return;
	// Different row shapes share one stream and lock.
	std::lock_guard<std::mutex> lock(outputMutex);
	auto& output = outputStream(path);
	output << kind;
	((output << '\t' << fields), ...);
	output << '\n';
	if (!output) std::abort();
}

inline void phase(const char* name, long worker, const Timer& timer, size_t count = 0)
{
	auto wall = timer.wallNs();
	auto cpu = timer.cpuNs();
	record("phase", name, worker, wall, cpu, count, ns(timer.begin.time_since_epoch()));
}

struct DpSample {
	long long tableNs = 0;
	long long traceNs = 0;
	size_t slices = 0;
	size_t nodeVisits = 0;
	size_t repeatedNodes = 0;
	size_t cells = 0;
	size_t branchScans = 0;
	size_t edges = 0;
	size_t queuedEdges = 0;
	size_t farEdges = 0;
	size_t cappedSlices = 0;
};

inline thread_local DpSample dp;

struct ReadSample {
	const std::string& name;
	int worker;
	size_t length;
	size_t seeds = 0;
	size_t clusters = 0;
	size_t extendClusters = 0;
	size_t records = 0;
	long long seedNs = 0;
	long long clusterNs = 0;
	long long extensionNs = 0;
	long long selectionNs = 0;
	long long gafNs = 0;
	long long enqueueNs = 0;
	Timer total;

	ReadSample(const std::string& name, int worker, size_t length) : name(name), worker(worker), length(length)
	{
		dp = {};
	}

	~ReadSample()
	{
		auto wall = total.wallNs();
		auto cpu = total.cpuNs();
		record("read", name, worker, length, seeds, clusters, extendClusters, records, wall, cpu,
		       seedNs, clusterNs, extensionNs, selectionNs, gafNs, enqueueNs, dp.tableNs, dp.traceNs,
		       dp.slices, dp.nodeVisits, dp.repeatedNodes, dp.cells, dp.branchScans, dp.edges,
		       dp.queuedEdges, dp.farEdges, dp.cappedSlices);
	}
};
}
