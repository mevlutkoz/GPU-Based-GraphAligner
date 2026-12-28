// Whole DP jobs on the GPU, one lane = one block of 32 threads. Per slice: (1) thread 0 queues the start edges, (2) all threads compute
// nodes speculatively in waves, (3) thread 0 replays upstream's order, using a stored result only if its inputs are the same, else it
// computes the node itself, (4) iteration order for the next slice. Jobs come from a shared list; a kernel stops at a slice boundary
// after a time budget (display watchdog) and is started again. Data stays in VRAM.
// Usage: bench_dp_slice <graph.bin> <copies> <lanes> <job.bin>...      First pass compares every slice with the upstream table
// and recomputes every reused result; DP_CHECK_ONLY=2: only that pass, with all copies;
// =1: the same without recomputing. Jobs over the capacity are reported, not an error.
#include "DpJobs.h"
#include <cuda_runtime.h>
#include <algorithm>
#include <chrono>
using namespace gadp;
#define CK(x) do { cudaError_t e = (x); if (e != cudaSuccess) { printf("%s: %s\n", #x, cudaGetErrorString(e)); exit(2); } } while (0)

#include "GaDpKernel.cuh"

template <class T> T* device(size_t n) { T* p; CK(cudaMalloc(&p, n * sizeof(T))); return p; }
template <class T> T* upload(const std::vector<T>& v) { T* p = device<T>(std::max<size_t>(v.size(), 1)); CK(cudaMemcpy(p, v.data(), v.size() * sizeof(T), cudaMemcpyHostToDevice)); return p; }

int main(int argc, char** argv)
{
	setvbuf(stdout, nullptr, _IOLBF, 0);
	const GraphData graph(argv[1]);
	const uint32_t copies = atoi(argv[2]), lanes = atoi(argv[3]);
	std::vector<Job> jobs; std::vector<Slice> slices; std::vector<Expected> expected; std::vector<uint32_t> seeds, wantNode; std::vector<Record> wantRecord;
	for (int a = 4; a < argc; a++)
	{
		const JobData j(argv[a]);
		jobs.push_back({ (uint32_t)slices.size(), (uint32_t)j.slices.size(), j.errorCost, j.xdrop });
		for (const auto& s : j.slices)
		{
			Slice x {}; Expected ex; for (int b = 0; b < 4; b++) x.eq[b] = s.h.eq[b];
			x.seed = s.h.seed; x.seeds = seeds.size(); x.seedCount = s.seeds.size(); ex.first = wantNode.size();
			ex.want = { s.h.minScore, s.h.minNode, s.h.minOffset, s.h.maxX, s.h.maxXNode, s.h.nodes, s.h.columns };
			slices.push_back(x); expected.push_back(ex);
			seeds.insert(seeds.end(), s.seeds.begin(), s.seeds.end()); wantNode.insert(wantNode.end(), s.nodes.begin(), s.nodes.end()); wantRecord.insert(wantRecord.end(), s.records.begin(), s.records.end());
		}
	}
	const uint32_t OutRecords = getenv("DP_OUT_RECORDS") ? atoi(getenv("DP_OUT_RECORDS")) : 8u << 20, OutSlices = 1 << 17;
	const Sizes z { 1 << 14, 1 << 15, 1 << 15 };
	const size_t laneSize = (laneBytes(z) + 255) & ~(size_t)255;
	Data d;
	d.g = { upload(graph.bases), upload(graph.component), upload(graph.onlyIn), upload(graph.first), upload(graph.out), upload(graph.length), (uint32_t)graph.firstAmbiguous, upload(graph.ambiguous) };
	d.jobs = upload(jobs); d.slices = upload(slices); d.seeds = upload(seeds); d.expected = upload(expected); d.wantNode = upload(wantNode); d.wantRecord = upload(wantRecord); d.jobCount = jobs.size();
	d.statusCount = d.jobCount * copies; d.status = device<uint8_t>(d.statusCount);
	std::vector<uint32_t> slot(1 << 17), scratch(1 << 17), order(1 << 16);
	d.out = { device<uint32_t>(OutRecords), device<Record>(OutRecords), device<OutSlice>(OutSlices), device<unsigned long long>(1), OutRecords, OutSlices };
	std::vector<uint32_t> outNode(OutRecords); std::vector<Record> outRecord(OutRecords); std::vector<OutSlice> outSlice(OutSlices);
	char* memory = device<char>(laneSize * lanes); LaneState* states = device<LaneState>(lanes); Totals* totals = device<Totals>(1);
	cudaDeviceProp prop; CK(cudaGetDeviceProperties(&prop, 0));
	const long long budget = (long long)prop.clockRate * 100; // ~100 ms
	printf("jobs %zu x %u | lanes %u, %.1f MiB per lane\n", jobs.size(), copies, lanes, laneSize / 1048576.0);
	const int last = getenv("DP_CHECK_ONLY") ? 1 : 4;
	const bool compareOnly = last == 1 && atoi(getenv("DP_CHECK_ONLY")) == 1;
	bool wrong = false;
	for (int pass = 0; pass < last; pass++)
	{
		d.total = pass || last == 1 ? d.jobCount * copies : d.jobCount;
		CK(cudaMemset(d.status, 0, d.total)); CK(cudaMemset(d.out.used, 0, 8));
		unsigned long long written = 0, writtenRecords = 0, badOutput = 0, fullest = 0; std::vector<uint8_t> seen(pass ? 0 : slices.size() * (d.total / d.jobCount));
		CK(cudaMemset(memory, 0, laneSize * lanes)); CK(cudaMemset(totals, 0, sizeof(Totals)));
		std::vector<LaneState> s(lanes); for (auto& x : s) { x = {}; x.slice = 0xffffffffu; }
		CK(cudaMemcpy(states, s.data(), lanes * sizeof(LaneState), cudaMemcpyHostToDevice)); CK(cudaDeviceSynchronize());
		Totals t {}; double worst = 0, fullMs = 0; unsigned long long fullVisits = 0; int kernels = 0;
		const auto begin = std::chrono::steady_clock::now();
		while (t.done + t.failed < d.total || written < t.slices - t.failed)
		{
			const auto k = std::chrono::steady_clock::now();
			if (pass) run<0><<<lanes, 32>>>(d, memory, laneSize, z, states, totals, budget); else if (compareOnly) run<1><<<lanes, 32>>>(d, memory, laneSize, z, states, totals, budget); else run<2><<<lanes, 32>>>(d, memory, laneSize, z, states, totals, budget);
			CK(cudaMemcpy(&t, totals, sizeof t, cudaMemcpyDeviceToHost));
			unsigned long long used; CK(cudaMemcpy(&used, d.out.used, 8, cudaMemcpyDeviceToHost)); CK(cudaMemset(d.out.used, 0, 8));
			const size_t outS = used >> 40, outR = used & 0xffffffffffULL;
			written += outS; writtenRecords += outR; fullest = std::max<unsigned long long>(fullest, outR);
			if (pass == 0) // what the host receives, against upstream
			{
				CK(cudaMemcpy(outSlice.data(), d.out.slices, outS * sizeof(OutSlice), cudaMemcpyDeviceToHost)); CK(cudaMemcpy(outNode.data(), d.out.node, outR * 4, cudaMemcpyDeviceToHost)); CK(cudaMemcpy(outRecord.data(), d.out.record, outR * sizeof(Record), cudaMemcpyDeviceToHost));
				for (size_t i = 0; i < outS; i++)
				{
					const OutSlice& o = outSlice[i]; const Expected& w = expected[jobs[o.job % d.jobCount].slices + o.slice];
					uint8_t& once = seen[(size_t)(o.job / d.jobCount) * slices.size() + jobs[o.job % d.jobCount].slices + o.slice];
					bool eq = !once && o.r.minScore == w.want.minScore && o.r.minNode == w.want.minNode && o.r.minOffset == w.want.minOffset && o.r.maxX == w.want.maxX && o.r.maxXNode == w.want.maxXNode && o.r.nodes == w.want.nodes && o.r.columns == w.want.columns;
					once = 1;
					// the records arrive in the order they were added; filling the map in that order must give upstream's iteration order
					const uint32_t before = o.slice ? (&w)[-1].want.nodes : 0;
					eq = eq && (w.want.nodes == 0 || PhmapOrder { slot.data(), scratch.data(), 1 << 17 }.run(outNode.data() + o.first, w.want.nodes, before, order.data()));
					for (uint32_t k = 0; eq && k < w.want.nodes; k++)
					{
						const Record& a = outRecord[o.first + order[k]]; const Record& b = wantRecord[w.first + k];
						eq = outNode[o.first + order[k]] == wantNode[w.first + k] && same(a.s.start, b.s.start) && same(a.s.stop, b.s.stop) && a.s.HP == b.s.HP && a.s.HN == b.s.HN && a.s.exists == b.s.exists && a.minScore == b.minScore && a.maxX == b.maxX;
					}
					badOutput += !eq;
				}
			}
			worst = std::max(worst, std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - k).count());
			if (t.next < d.total) { fullVisits = t.visits; fullMs = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - begin).count(); } // every lane still had work
			if (++kernels > 1500) { printf("not finished: done %u failed %u of %u\n", t.done, t.failed, d.total); return 1; }
		}
		const double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - begin).count();
		const double cy = t.cycles[0] + t.cycles[1] + t.cycles[2] + t.cycles[3];
		printf("%s done %u failed %u wrong slices %u of %llu | visits %llu hits %.4f, computed %.3f per visit, waves/slice %.2f | %.1f ms, %d kernels (longest %.0f ms) | %.2f M visits/s | start %.0f%% waves %.0f%% replay %.0f%% order %.0f%%\n",
			pass ? "timing" : "check ", t.done, t.failed, t.bad, t.slices, t.visits, (double)t.hits / t.visits, (double)(t.spec + t.visits - t.hits) / t.visits, (double)t.waves / t.slices, ms, kernels, worst,
			t.visits / ms / 1e3, 100 * t.cycles[0] / cy, 100 * t.cycles[1] / cy, 100 * t.cycles[2] / cy, 100 * t.cycles[3] / cy);
		if (fullMs > 0) printf("       all lanes busy: %.0f ms, %llu visits, %.2f M visits/s\n", fullMs, fullVisits, fullVisits / fullMs / 1e3);
		std::vector<uint8_t> status(d.total); CK(cudaMemcpy(status.data(), d.status, d.total, cudaMemcpyDeviceToHost));
		uint32_t n[5] {}; for (uint8_t x : status) n[x]++;
		printf("       jobs done %u, slots full %u, edges full %u, order table full %u, no status %u | most slots %u of %u, edges %u of %u%s\n", n[Done], n[Slots], n[Edges], n[Phmap], n[Pending], t.maxSlots, z.N, t.maxEdges, z.E, pass ? "" : compareOnly ? " | reused results not recomputed" : t.wrongHits ? " | WRONG REUSED RESULTS" : " | reused results all right");
		printf("       output: %llu slices, %llu records, fullest buffer %.0f%%%s%llu\n", written, writtenRecords, 100.0 * fullest / OutRecords, pass ? ", not read; errors " : ", wrong or repeated slices on the host ", badOutput);
		if (badOutput || t.bad || t.wrongHits || n[Pending] || n[Done] != t.done) wrong = true;
	}
	return wrong;
}
