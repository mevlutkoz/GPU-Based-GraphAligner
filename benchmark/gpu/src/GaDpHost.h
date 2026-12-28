#pragma once
// G9: connects the GPU DP (GpuDp.h) to GraphAlignerBitvectorBanded.h. GA_ALIGN_GPU=<lanes> turns it on; GA_ALIGN_VERIFY=1 also calculates
// every GPU job with the CPU code and compares the complete tables. A job stays on the CPU if it uses anything the GPU code does not have.
#include "GpuDp.h"
#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

namespace gadphost {
inline size_t setting(const char* name, size_t otherwise) { const char* v = std::getenv(name); return v && *v ? std::strtoull(v, nullptr, 10) : otherwise; }
inline const bool verify = setting("GA_ALIGN_VERIFY", 0) != 0;
inline const size_t minSeeds = setting("GA_DP_MIN_SEEDS", 1000), minDensity = setting("GA_DP_MIN_SEEDS_PER_SLICE", 16), maxSlices = setting("GA_DP_MAX_SLICES", 300);
inline std::atomic<size_t> onGpu { 0 }, returned { 0 }, busy { 0 }, tooSmall { 0 }, tooLong { 0 }, unsupported { 0 }, longReads { 0 }, longToGpu { 0 }, comparedTables { 0 }, comparedNodes { 0 };

inline const size_t lanes = setting("GA_ALIGN_GPU", 0), longCpus = setting("GA_DP_LONG_CPUS", 0), keepLong = setting("GA_DP_KEEP_LONG", 5);
inline thread_local bool anyLength = false; // the current read may go to the GPU although it is long
inline std::thread starter;
inline size_t extraThreads() { return lanes ? gadpu::limit(lanes) : 0; }

// Order of the reads in GPU mode. The GPU is slow for a single long job and fast for many, so a few threads always work on the longest
// remaining read (more than maxSlices), and all others take the longest of the rest, which feeds the GPU. When the rest is used up, the
// shortest of the long reads go to the GPU too, as long as more than keepLong of them per CPU thread remain. The output does not depend on the
// order. At most Window bases are held at a time.
template <class Read> struct Reads {
	static constexpr size_t Window = (size_t)1 << 32;
	std::mutex lock; std::vector<Read> longer, rest; size_t running = 0; // sorted, the longest at the end
	static Reads& get() { static Reads r; return r; }
	template <class Queue> Read next(Queue& queue, const std::atomic<bool>& finished, size_t threads, bool& wasLong)
	{
		std::lock_guard<std::mutex> g(lock);
		if (wasLong) running--;
		wasLong = false;
		if (longer.empty() && rest.empty())
		{
			size_t bases = 0;
			while (bases < Window)
			{
				const bool last = finished;
				Read r;
				if (queue.try_dequeue(r)) { bases += r->sequence.size(); (r->sequence.size() > maxSlices * 64 ? longer : rest).push_back(std::move(r)); }
				else if (last) break;
				else std::this_thread::sleep_for(std::chrono::milliseconds(1));
			}
			for (auto* v : { &longer, &rest }) std::stable_sort(v->begin(), v->end(), [](const Read& a, const Read& b) { return a->sequence.size() < b->sequence.size(); });
		}
		const size_t most = longCpus ? longCpus : std::max<size_t>(1, threads * 3 / 5);
		anyLength = rest.empty() && running >= most && longer.size() > keepLong * threads;
		if (anyLength) { longToGpu++; Read r = std::move(longer.front()); longer.erase(longer.begin()); return r; }
		wasLong = !longer.empty() && (running < most || rest.empty());
		auto& from = wasLong ? longer : rest;
		if (from.empty()) return nullptr;
		if (wasLong) { running++; longReads++; }
		Read r = std::move(from.back()); from.pop_back();
		return r;
	}
};

// 64-bit scores with sentinels near the ends of the type <-> 32-bit scores with the same distance from INT32_MAX / INT32_MIN
inline int64_t wide(int32_t v) { return v > (1 << 30) ? INT64_MAX - (int64_t)(INT32_MAX - v) : v < -(1 << 30) ? INT64_MIN + ((int64_t)v - INT32_MIN) : v; }
inline size_t wideNode(uint32_t v) { return v == gadp::None ? SIZE_MAX : v; }

// The large per-thread state of the aligner doubles as the right to use a CPU core: there are as many as -t says. A thread waiting for the
// GPU gives its state away. The state is clean at that point.
template <class State> struct States {
	std::mutex lock; std::condition_variable back, fresh; std::vector<State> free; size_t returning = 0;
	static States& get() { static States s; return s; }
	static void swap(State& a, State& b)
	{
		std::swap(a.componentQueue, b.componentQueue); std::swap(a.calculableQueue, b.calculableQueue); std::swap(a.currentBand, b.currentBand); std::swap(a.previousBand, b.previousBand);
		std::swap(a.hasSeedStart, b.hasSeedStart); std::swap(a.allowedBigraphNodesThisSlice, b.allowedBigraphNodesThisSlice);
	}
	void give(State& s)
	{
		std::lock_guard<std::mutex> g(lock);
		free.emplace_back(); swap(free.back(), s);
		if (returning) back.notify_one(); else fresh.notify_one();
	}
	void take(State& s, bool afterGpu) // threads that hold a finished table go first
	{
		std::unique_lock<std::mutex> g(lock);
		if (afterGpu) { returning++; back.wait(g, [&] { return !free.empty(); }); returning--; }
		else fresh.wait(g, [&] { return !free.empty() && returning == 0; });
		swap(free.back(), s); free.pop_back();
		if (!free.empty()) { if (returning) back.notify_one(); else fresh.notify_one(); }
	}
};

template <class G> bool startNow(const G& g, size_t threads)
{
	const size_t n = g.NodeSize();
	if (n >= gadp::None) return false;
	gadpu::GraphArrays a;
	a.bases.resize(2 * n); a.component.resize(n); a.onlyIn.resize(n); a.outFirst.resize(n + 1); a.length.resize(n); a.firstAmbiguous = g.FirstAmbiguous();
	a.ambiguous.resize(4 * (n - a.firstAmbiguous));
	std::vector<size_t> edges(threads + 1); std::atomic<bool> bad { false };
	const auto parallel = [&](auto f) { std::vector<std::thread> t; for (size_t k = 0; k < threads; k++) t.emplace_back([&, k] { f(k, n * k / threads, n * (k + 1) / threads); }); for (auto& x : t) x.join(); };
	parallel([&](size_t k, size_t from, size_t to) {
		size_t count = 0;
		for (size_t i = from; i < to; i++)
		{
			if (i < a.firstAmbiguous) { const auto c = g.NodeChunks(i); a.bases[2 * i] = c[0]; a.bases[2 * i + 1] = c[1]; }
			else { const auto c = g.AmbiguousNodeChunks(i); uint64_t* m = &a.ambiguous[4 * (i - a.firstAmbiguous)]; m[0] = c.A; m[1] = c.C; m[2] = c.G; m[3] = c.T; }
			const size_t component = g.ComponentNumber(i), length = g.NodeLength(i);
			const auto in = g.InNeighbors(i);
			if (component >= gadp::None || length == 0 || length > 64 || (g.Linearizable(i) && in.size() != 1)) bad = true;
			a.component[i] = component; a.onlyIn[i] = in.size() == 1 ? in[0] : gadp::None;
			a.length[i] = length | (g.Linearizable(i) ? 128 : 0);
			count += g.OutNeighbors(i).size();
		}
		edges[k + 1] = count;
	});
	for (size_t k = 0; k < threads; k++) edges[k + 1] += edges[k];
	if (bad || edges[threads] >= gadp::None) { std::fprintf(stderr, "GPUDP not used: the graph has values outside the supported range\n"); return false; }
	a.out.resize(edges[threads]); a.outFirst[n] = edges[threads];
	parallel([&](size_t k, size_t from, size_t to) { size_t at = edges[k]; for (size_t i = from; i < to; i++) { a.outFirst[i] = at; for (auto o : g.OutNeighbors(i)) a.out[at++] = o; } });
	return gadpu::start(a, lanes);
}

// The graph is copied to the GPU while the aligner already works.
template <class G> void start(const G& g, size_t threads) { if (lanes) starter = std::thread([&g, threads] { startNow(g, threads); }); }

inline void finish()
{
	if (starter.joinable()) starter.join();
	if (!gadpu::enabled()) return;
	gadpu::stop();
	std::fprintf(stderr, "GPUDPHOST on_gpu=%zu returned=%zu gpu_busy=%zu too_small=%zu too_long=%zu unsupported=%zu long_reads=%zu long_to_gpu=%zu min_seeds=%zu min_seeds_per_slice=%zu max_slices=%zu\n", onGpu.load(), returned.load(), busy.load(), tooSmall.load(), tooLong.load(), unsupported.load(), longReads.load(), longToGpu.load(), minSeeds, minDensity, maxSlices);
	if (verify) std::fprintf(stderr, "GPUDPVERIFY %s tables=%zu nodes=%zu\n", comparedTables ? "OK" : "NOTHING COMPARED", comparedTables.load(), comparedNodes.load());
}

// Fills `result` (which holds the initial slice) like getMultiseedSlices. False: nothing was changed, calculate on the CPU.
template <class BV, class DPSlice, class DPTable, class Params, class Seeds, class State, class Forbidden>
bool table(const Params& params, const std::string_view& sequence, const DPSlice& initial, size_t numSlices, const Seeds& seedHits, const Forbidden& forbidden, State& state, DPTable& result)
{
	if (!gadpu::enabled()) return false;
	if (!forbidden.empty() || !state.bigraphNodeForbiddenSpans.empty() || params.alignmentBandwidth != gadp::Bandwidth || params.maxCellsPerSlice != std::numeric_limits<size_t>::max() || params.XscoreErrorCost <= 0 || params.XscoreErrorCost > 400
		|| params.Xdropcutoff <= 0 || params.Xdropcutoff >= 1 << 30 || sequence.size() >= (1u << 30) / 400 || initial.scores.size() != 0 || initial.minScore != 0 || initial.bandwidth != 1) { unsupported++; return false; }
	// nearly all the work is in the last cluster of a read, which holds the seeds of all remaining clusters
	if (seedHits.size() < minSeeds || seedHits.size() < minDensity * numSlices) { tooSmall++; return false; }
	if (numSlices > maxSlices && !anyLength) { tooLong++; return false; }
	if (!gadpu::reserve()) { busy++; return false; }
	gadpu::JobIn in; in.errorCost = params.XscoreErrorCost; in.xdrop = params.Xdropcutoff;
	in.slices.resize(numSlices); in.seeds.reserve(seedHits.size());
	size_t at = 0;
	for (size_t s = 0; s < numSlices; s++)
	{
		auto& x = in.slices[s];
		const auto eq = BV::getEqVector(sequence, s * 64);
		for (size_t b = 0; b < 4; b++) x.eq[b] = eq.getEqI(b);
		const auto seed = BV::getSeedSlice(s * 64, sequence.size(), params);
		x.seed = { seed.VP, seed.VN, (int32_t)seed.scoreEnd };
		x.seeds = in.seeds.size();
		while (at < seedHits.size() && seedHits[at].seqPos / 64 == s) in.seeds.push_back(seedHits[at++].alignmentGraphNodeId);
		x.seedCount = in.seeds.size() - x.seeds;
	}
	std::vector<gadpu::SliceOut> out;
	auto& states = States<State>::get();
	states.give(state);
	const bool ok = gadpu::run(in, out);
	states.take(state, true);
	if (!ok) { returned++; return false; }
	onGpu++;
	int64_t previousMin = 0, previousBand = 1; size_t previousNodes = 0;
	for (size_t s = 0; s < numSlices; s++)
	{
		const auto& o = out[s];
		DPSlice slice;
		slice.scores.addEmptyNodeMap(previousNodes);
		slice.nodeMaxExactEndposScore.reserve(o.node.size());
		for (size_t i = 0; i < o.node.size(); i++)
		{
			const auto& r = o.record[i]; const size_t node = o.node[i];
			slice.scores.addNodeToMap(node);
			auto& item = slice.scores.node(node);
			item.startSlice = { r.s.start.VP, r.s.start.VN, wide(r.s.start.end) }; item.endSlice = { r.s.stop.VP, r.s.stop.VN, wide(r.s.stop.end) };
			item.HP[0] = r.s.HP; item.HN[0] = r.s.HN; item.exists = r.s.exists; item.minScore = wide(r.minScore);
			slice.nodeMaxExactEndposScore[node] = wide(r.maxX);
		}
		// same condition as in calculateSlice; a slice emptied by the X-drop rule has no seed starts either
		const auto& x = in.slices[s];
		const int64_t before = gadp::before(x.seed), end = x.seed.end;
		int64_t minimum = previousMin, quit = previousMin + previousBand;
		if (minimum == (int64_t)std::numeric_limits<int64_t>::max() - gadp::Bandwidth - 1) { minimum = before; quit = before + gadp::Bandwidth; }
		if (minimum > end) quit = std::max(quit, end + gadp::Bandwidth);
		if (s > 0 && previousNodes == 0) quit = std::max(quit, end + gadp::Bandwidth);
		if (!o.node.empty() && before < quit + 64) for (size_t i = x.seeds; i < x.seeds + x.seedCount; i++) slice.seedstartNodes.insert(in.seeds[i]);
		slice.minScore = wide(o.r.minScore); slice.minScoreNode = wideNode(o.r.minNode); slice.minScoreNodeOffset = wideNode(o.r.minOffset);
		slice.maxExactEndposScore = wide(o.r.maxX); slice.maxExactEndposNode = wideNode(o.r.maxXNode);
		slice.j = s * 64; slice.cellsProcessed = o.r.columns; slice.bandwidth = gadp::Bandwidth;
		previousMin = slice.minScore; previousBand = gadp::Bandwidth; previousNodes = o.node.size();
		result.slices.push_back(std::move(slice));
		std::vector<uint32_t>().swap(out[s].node); std::vector<gadp::Record>().swap(out[s].record);
	}
	return true;
}

template <class DPTable> void compare(const DPTable& gpu, const DPTable& cpu)
{
	const auto fail = [](size_t s, const char* what) { std::fprintf(stderr, "GPUDPVERIFY FAIL slice %zu: %s\n", s, what); std::abort(); };
	if (gpu.slices.size() != cpu.slices.size()) fail(0, "number of slices");
	const auto same = [](const auto& a, const auto& b) { return a.VP == b.VP && a.VN == b.VN && a.scoreEnd == b.scoreEnd; };
	size_t nodes = 0;
	for (size_t s = 0; s < cpu.slices.size(); s++)
	{
		const auto& a = gpu.slices[s]; const auto& b = cpu.slices[s];
		if (a.minScore != b.minScore || a.minScoreNode != b.minScoreNode || a.minScoreNodeOffset != b.minScoreNodeOffset) fail(s, "minimum");
		if (a.maxExactEndposScore != b.maxExactEndposScore || a.maxExactEndposNode != b.maxExactEndposNode) fail(s, "maximum X-score");
		if (a.j != b.j || a.cellsProcessed != b.cellsProcessed || a.bandwidth != b.bandwidth || a.scoresNotValid != b.scoresNotValid) fail(s, "j, cells, bandwidth or validity");
		if (a.seedstartNodes != b.seedstartNodes) fail(s, "seed start nodes");
		if (a.scores.size() != b.scores.size()) fail(s, "number of nodes");
		if (a.nodeMaxExactEndposScore.size() != b.nodeMaxExactEndposScore.size()) fail(s, "number of X-scores");
		auto other = a.scores.begin();
		for (auto n : b.scores)
		{
			const auto m = *other; ++other;
			if (m.first != n.first) fail(s, "node order");
			const auto& x = m.second; const auto& y = n.second;
			if (!same(x.startSlice, y.startSlice) || !same(x.endSlice, y.endSlice) || x.HP[0] != y.HP[0] || x.HN[0] != y.HN[0] || x.exists != y.exists || x.minScore != y.minScore) fail(s, "node values");
			const auto e = a.nodeMaxExactEndposScore.find(n.first);
			if (e == a.nodeMaxExactEndposScore.end() || e->second != b.nodeMaxExactEndposScore.at(n.first)) fail(s, "node X-score");
			nodes++;
		}
	}
	comparedTables++; comparedNodes += nodes;
}
}
