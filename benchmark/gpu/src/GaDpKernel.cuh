#pragma once
// G9: whole banded DP jobs on the GPU, one lane = one block of 32 threads. Per slice: (1) thread 0 queues the start edges, (2) all threads
// compute nodes speculatively in waves, (3) thread 0 replays upstream's order, using a stored result only if its inputs are the same, else
// it computes the node itself, (4) iteration order for the next slice, (5) the finished slice goes to a shared output buffer. A kernel
// stops at a slice boundary after a time budget (display watchdog) or when the output is full, and is started again.
#include "GaDpSlice.h"
#include <cuda_runtime.h>

namespace gadp {
struct Arrive { Edge e; uint32_t next, source; };          // waiting edge; source: slot whose unchanged speculative result it carries
struct Link { uint32_t source, next, version; };           // speculative edge; version of the source used by the target's last calculation
struct Spec { State s; Result r; uint32_t version, links; }; // version 0: not computed

struct LaneMemory { // capacities: N slots and nodes, T = 2N table entries (power of two), E edges
	uint64_t* order; uint32_t* heapSlot; uint64_t* table; uint32_t* node; uint32_t* count;
	uint32_t* first; uint32_t* last; uint32_t* curIndex; uint8_t* seeded; uint32_t* linkHead; uint32_t* queued; Spec* spec;
	Arrive* edges; Link* linkPool; uint32_t* frontier[2]; Spec* fresh;
	uint32_t* setNode[2]; Record* setRecord[2]; uint32_t* setTable[2]; uint32_t* setPos[2]; uint32_t* setOrder[2]; uint32_t* slot; uint32_t* scratch;
};
struct Sizes { uint32_t N, T, E; };
struct Slice { uint64_t eq[4]; WS seed; uint32_t seeds, seedCount; };
struct Expected { size_t first; SliceResult want; }; // tests only
struct Job { uint32_t slices, count; int32_t errorCost, xdrop; };
struct LaneState { uint32_t job, slice, prevCount, stamp; int32_t prevMin, prevBand, xBest; uint32_t waiting, outJob, outSlice, outSet; SliceResult result; }; // waiting: 1 + nodes of a finished slice not written yet
struct OutSlice { uint32_t job, slice; uint64_t first; SliceResult r; };
struct Output { uint32_t* node; Record* record; OutSlice* slices; unsigned long long* used; uint32_t recordCapacity, sliceCapacity; }; // used: slices << 40 | records
enum Status : uint8_t { Pending, Done, Slots, Edges, Phmap }; // the last three: capacity reached, the job goes back to the CPU
struct Totals { uint32_t next, done, failed, bad, maxSlots, maxEdges; unsigned long long wrongHits, visits, hits, columns, spec, waves, slices, cycles[4]; };
struct Data { Graph g; const Job* jobs; const Slice* slices; const uint32_t* seeds; const Expected* expected; const uint32_t* wantNode; const Record* wantRecord; uint32_t jobCount, total, statusCount; uint8_t* status; Output out; };

struct Shared { uint32_t used, links, width, nextWidth, edgeCount, prevCount, go; int32_t best; uint8_t failed; SliceInput in; };

__device__ __forceinline__ uint32_t slotShared(const LaneMemory& m, const Sizes& z, uint32_t stamp, uint32_t n, Shared& sh)
{
	uint32_t mine = None;
	uint32_t at = (uint32_t)((n * 0x9e3779b97f4a7c15ULL) >> 40) & (z.T - 1);
	for (;;)
	{
		unsigned long long e = *(volatile unsigned long long*)&m.table[at];
		if ((uint32_t)(e >> 32) != stamp)
		{
			if (mine == None)
			{
				mine = atomicAdd(&sh.used, 1);
				if (mine >= z.N) { sh.failed = Slots; return None; }
				m.node[mine] = n; m.count[mine] = 0; m.curIndex[mine] = None; m.seeded[mine] = 0; m.linkHead[mine] = None; m.queued[mine] = 0;
				m.first[mine] = None; m.spec[mine].version = 0; m.spec[mine].links = 0;
				__threadfence();
			}
			const unsigned long long seen = atomicCAS((unsigned long long*)&m.table[at], e, (unsigned long long)stamp << 32 | mine);
			if (seen == e) return mine;
			e = seen;
		}
		if (m.node[(uint32_t)e] == n) { if (mine != None) m.node[mine] = None; return (uint32_t)e; }
		at = (at + 1) & (z.T - 1);
	}
}

// Thread 0 only.
__device__ __forceinline__ uint32_t slotSerial(const LaneMemory& m, const Sizes& z, uint32_t stamp, uint32_t n, uint32_t& used)
{
	uint32_t at = (uint32_t)((n * 0x9e3779b97f4a7c15ULL) >> 40) & (z.T - 1);
	for (;; at = (at + 1) & (z.T - 1))
	{
		const uint64_t e = m.table[at];
		if ((uint32_t)(e >> 32) != stamp) break;
		if (m.node[(uint32_t)e] == n) return (uint32_t)e;
	}
	if (used >= z.N) return None;
	const uint32_t s = used++;
	m.table[at] = (uint64_t)stamp << 32 | s;
	m.node[s] = n; m.count[s] = 0; m.curIndex[s] = None; m.seeded[s] = 0; m.linkHead[s] = None; m.queued[s] = 0; m.first[s] = None; m.spec[s].version = 0; m.spec[s].links = 0;
	return s;
}

__device__ __forceinline__ bool arrive(Queue<1>& q, const LaneMemory& m, const Sizes& z, uint32_t& edges, uint32_t s, uint32_t component, int32_t score, const Edge& e, uint32_t source)
{
	if (edges == z.E) return false;
	const uint32_t at = edges++;
	m.edges[at] = { e, None, source };
	if (m.count[s]++ == 0) { m.first[s] = at; q.siftUp(q.size++, Queue<1>::key(component, score), s); }
	else m.edges[m.last[s]].next = at;
	m.last[s] = at;
	return true;
}

struct ArriveRef { const Arrive* pool; mutable uint32_t at; __device__ __forceinline__ const Edge& operator[](uint32_t) const { const Arrive& a = pool[at]; at = a.next; return a.e; } };
// Start edges first, then the speculative edges; notes the source versions it reads.
struct SpecEdges {
	const LaneMemory& m; mutable uint32_t at, link; mutable Edge e;
	__device__ __forceinline__ const Edge& operator[](uint32_t) const
	{
		if (at != None) { const Arrive& a = m.edges[at]; at = a.next; return a.e; }
		Link& l = m.linkPool[link]; link = l.next;
		const Spec& s = m.spec[l.source];
		l.version = s.version;
		e = Edge { s.s.stop, 0, 0 };
		return e;
	}
};

template <class Edges>
__device__ __noinline__ Result compute(const Graph& g, const SliceInput& si, const NodeSet& prev, uint32_t node, bool seeded, uint32_t edgeCount, State& own, const Edges& edges)
{
	Input in;
	nodeInput(in, g, si, prev, node, seeded);
	in.edges = edgeCount;
	return node >= g.firstAmbiguous ? calculateNode<1, false, true>(in, own, edges, ambiguousOf(g, node)) : calculateNode<1>(in, own, edges);
}
__device__ __forceinline__ State startState(const SliceInput& si, bool seeded)
{
	return seeded ? State { si.seed, si.seed, 0, 0, 1 } : State { { 0, 0, NoScore }, { 0, 0, NoScore }, 0, 0, 0 };
}

template <int Check>
__device__ void slice(const Data& d, const LaneMemory& m, const Sizes& z, LaneState& st, Shared& sh, Totals& mine)
{
	const uint32_t tid = threadIdx.x;
	const Graph& g = d.g;
	const Job job = d.jobs[st.job % d.jobCount];
	const Slice& want = d.slices[job.slices + st.slice];
	if (tid == 0) st.stamp++;
	__syncthreads();
	const uint32_t p = st.slice & 1, c = p ^ 1, stamp = st.stamp;
	long long t = clock64();
	const auto lap = [&](int k) { const long long now = clock64(); mine.cycles[k] += now - t; t = now; };
	NodeSet prev { m.setNode[p], m.setRecord[p], m.setTable[p], m.setOrder[p], st.prevCount, z.T - 1, z.N };
	Queue<1> q; q.order = m.order; q.heapSlot = m.heapSlot; q.size = 0;
	if (tid == 0)
	{
		SliceInput& si = sh.in;
		for (int b = 0; b < 4; b++) si.eq[b] = want.eq[b];
		si.seed = want.seed; si.j = st.slice * 64; si.errorCost = job.errorCost;
		sh.failed = Pending; sh.links = 0; sh.width = 0;
		int32_t prevMin = st.prevMin, quit = prevMin + st.prevBand;
		const int32_t seedBefore = before(si.seed), seedQuit = si.seed.end + Bandwidth;
		if (prevMin == NoScore - Bandwidth - 1) { prevMin = seedBefore; quit = seedBefore + Bandwidth; }
		if (prevMin > si.seed.end) quit = quit > seedQuit ? quit : seedQuit;
		if (si.j > 0 && prev.count == 0) quit = quit > seedQuit ? quit : seedQuit;
		uint32_t used = 0, edges = 0;
		uint8_t why = Pending;
		const auto start = [&](uint32_t node, int32_t score, const Edge& e, bool seed) {
			const uint32_t s = slotSerial(m, z, stamp, node, used);
			if (s == None) { why = Slots; return; }
			if (seed) { if (m.seeded[s]) return; m.seeded[s] = 1; }
			if (m.queued[s] == 0) { m.queued[s] = 1; m.frontier[0][sh.width++] = s; }
			if (!arrive(q, m, z, edges, s, g.component[node], score, e, None)) why = Edges;
		};
		for (uint32_t o = 0; !why && o < prev.count; o++)
		{
			const uint32_t i = prev.order[o], node = prev.node[i];
			const Record& r = prev.record[i];
			if (r.minScore > quit) continue;
			int32_t add = 0;
			if (g.length[node] & 128)
			{
				const uint32_t n = prev.find(g.onlyIn[node]);
				if (n != None && prev.record[n].s.stop.end < quit && prev.record[n].minScore < quit) add = 64;
			}
			start(node, r.minScore + add, Edge { { Ones, 0, r.s.start.end + 64 }, 1, 0 }, false);
		}
		if (seedBefore < quit + 64)
			for (uint32_t s = 0; !why && s < want.seedCount; s++) start(d.seeds[want.seeds + s], seedBefore + (int32_t)(si.seed.VP & 1) - (int32_t)(si.seed.VN & 1), Edge { si.seed, 1, 1 }, true);
		sh.used = used; sh.edgeCount = edges; sh.failed = why; sh.best = NoScore - Bandwidth - 1;
		mine.slices++;
		lap(0);
	}
	__syncthreads();
	const SliceInput& si = sh.in;
	// waves
	uint32_t side = 0;
	for (int wave = 0;; wave++)
	{
		const uint32_t width = sh.width;
		__syncthreads();
		if (width == 0 || wave == 200 || sh.failed) break;
		if (tid == 0) { sh.nextWidth = 0; mine.waves++; mine.spec += width; }
		int32_t best = NoScore;
		for (uint32_t f = tid; f < width; f += 32)
		{
			const uint32_t s = m.frontier[side][f], node = m.node[s];
			Spec& out = m.fresh[f];
			out.s = startState(si, m.seeded[s]);
			out.r = compute(g, si, prev, node, m.seeded[s], m.count[s] + m.spec[s].links, out.s, SpecEdges { m, m.count[s] ? m.first[s] : None, m.linkHead[s], {} });
			if (out.r.minScore < best) best = out.r.minScore;
		}
		atomicMin(&sh.best, best);
		__syncthreads();
		const int32_t cut = sh.best + Bandwidth;
		// commit, then link the targets of changed nodes; a node's first result always counts as changed
		for (uint32_t f = tid; f < width; f += 32)
		{
			const uint32_t s = m.frontier[side][f];
			Spec& out = m.fresh[f]; Spec& sp = m.spec[s];
			m.queued[s] = 0;
			const bool changed = sp.version == 0 || !same(sp.s.stop, out.s.stop);
			sp.s = out.s; sp.r = out.r;
			sp.version += changed ? 2 : 0; // bit 0: linked to its targets
			out.version = changed;
		}
		__syncthreads();
		for (uint32_t f = tid; f < width; f += 32)
		{
			const uint32_t s = m.frontier[side][f];
			Spec& sp = m.spec[s];
			if (!m.fresh[f].version || minScoreOf(sp.s.stop) > cut) continue; // unchanged: its targets need no new calculation
			const uint32_t node = m.node[s];
			const bool linked = sp.version & 1;
			for (uint32_t e = g.outFirst[node]; e < g.outFirst[node + 1]; e++)
			{
				const uint32_t target = slotShared(m, z, stamp, g.out[e], sh);
				if (target == None) break;
				if (!linked)
				{
					const uint32_t l = atomicAdd(&sh.links, 1);
					if (l >= z.E) { sh.failed = Edges; break; }
					m.linkPool[l].source = s; m.linkPool[l].version = 0;
					m.linkPool[l].next = atomicExch(&m.linkHead[target], l);
					atomicAdd(&m.spec[target].links, 1);
				}
				if (atomicExch(&m.queued[target], 1) == 0)
				{
					const uint32_t w = atomicAdd(&sh.nextWidth, 1);
					if (w < z.N) m.frontier[side ^ 1][w] = target; else sh.failed = Slots;
				}
			}
		}
		__syncthreads();
		// mark as linked only after every version was read above
		for (uint32_t f = tid; f < width; f += 32)
		{
			const uint32_t s = m.frontier[side][f];
			if (m.fresh[f].version && !(m.spec[s].version & 1) && minScoreOf(m.spec[s].s.stop) <= cut) m.spec[s].version |= 1;
		}
		side ^= 1;
		__syncthreads();
		if (tid == 0) sh.width = sh.nextWidth;
		__syncthreads();
	}
	if (tid == 0) lap(1);
	// ordered replay
	SliceResult r { NoScore - Bandwidth - 1, None, None, INT32_MIN, 0, 0, 0 };
	if (tid == 0)
	{
		uint32_t used = sh.used, edges = sh.edgeCount, count = 0;
		uint8_t why = sh.failed;
		int32_t rowMin = r.minScore;
		while (!why && q.size > 0)
		{
			const uint32_t s = q.heapSlot[0], node = m.node[s];
			const bool seeded = m.seeded[s];
			uint32_t i = m.curIndex[s];
			const bool firstCalc = i == None;
			WS oldEnd {};
			Result calc;
			bool hit = false;
			const Spec& sp = m.spec[s];
			if (firstCalc)
			{
				if (count == z.N) { why = Slots; break; }
				i = m.curIndex[s] = count++;
				m.setNode[c][i] = node;
				Record& rec = m.setRecord[c][i];
				rec.maxX = 0;
				rec.minScore = seeded ? si.seed.end : NoScore;
				// same inputs: every speculative edge was read at the source's final version, arrived from an unchanged source, and nothing else arrived
				if (sp.version != 0)
				{
					hit = true;
					uint32_t arrived = 0;
					for (uint32_t a = m.first[s], n = m.count[s]; hit && n > 0; n--, a = m.edges[a].next)
					{
						if (m.edges[a].e.skipFirst) continue;
						arrived++;
						hit = m.edges[a].source != None;
					}
					hit = hit && arrived == sp.links;
					for (uint32_t l = m.linkHead[s]; hit && l != None; l = m.linkPool[l].next)
					{
						const uint32_t source = m.linkPool[l].source;
						hit = (m.linkPool[l].version | 1) == (m.spec[source].version | 1);
						bool found = false;
						for (uint32_t a = m.first[s], n = m.count[s]; hit && !found && n > 0; n--, a = m.edges[a].next) found = m.edges[a].source == source;
						hit = hit && found;
					}
				}
				rec.s = hit ? sp.s : startState(si, seeded);
			}
			else oldEnd = m.setRecord[c][i].s.stop;
			Record& rec = m.setRecord[c][i];
			if (hit)
			{
				calc = sp.r; mine.hits++;
				if (Check == 2) // the reused result against a calculation with the edges that really arrived
				{
					State own = startState(si, seeded);
					const Result a = compute(g, si, prev, node, seeded, m.count[s], own, ArriveRef { m.edges, m.first[s] });
					if (!same(own.start, sp.s.start) || !same(own.stop, sp.s.stop) || own.HP != sp.s.HP || own.HN != sp.s.HN || own.exists != sp.s.exists || a.minScore != calc.minScore || a.minOffset != calc.minOffset || a.maxX != calc.maxX || a.columns != calc.columns) mine.wrongHits++;
				}
			}
			else
			{
				if (seeded && !firstCalc) oldEnd = merge<false>(oldEnd, si.seed);
				calc = compute(g, si, prev, node, seeded, m.count[s], rec.s, ArriveRef { m.edges, m.first[s] });
			}
			// pop
			m.count[s] = 0;
			q.count = m.count; q.pop();
			mine.visits++;
			if (calc.maxX > rec.maxX) rec.maxX = calc.maxX;
			if (calc.minScore < rowMin) rowMin = calc.minScore;
			if (calc.minScore < rec.minScore) rec.minScore = calc.minScore;
			const WS end = rec.s.stop;
			if (firstCalc || !same(end, oldEnd))
			{
				const int32_t score = firstCalc ? minScoreOf(end) : changedMinScore(end, oldEnd);
				if (score <= rowMin + Bandwidth)
					for (uint32_t e = g.outFirst[node]; !why && e < g.outFirst[node + 1]; e++)
					{
						const uint32_t n = g.out[e], target = slotSerial(m, z, stamp, n, used);
						if (target == None) why = Slots;
						else if (!arrive(q, m, z, edges, target, g.component[n], score, Edge { end, 0, 0 }, hit ? s : None)) why = Edges;
					}
			}
			if (calc.minScore < r.minScore) { r.minScore = calc.minScore; r.minNode = node; r.minOffset = calc.minOffset; }
			if (calc.maxX > r.maxX) { r.maxX = calc.maxX; r.maxXNode = node; }
			r.columns += calc.columns;
		}
		r.nodes = count;
		sh.go = !why; sh.failed = why; if (used > mine.maxSlots) mine.maxSlots = used; if (edges > mine.maxEdges) mine.maxEdges = edges; sh.width = count; sh.prevCount = st.prevCount;
		mine.columns += r.columns;
		lap(2);
	}
	__syncthreads();
	// lookup table of the old set is released, the new one filled, phmap order computed
	for (uint32_t i = tid; i < sh.prevCount; i += 32) m.setTable[p][m.setPos[p][i]] = 0;
	const uint32_t count = sh.width;
	const bool ok = sh.go;
	if (tid == 0)
	{
		if (r.maxX > st.xBest) st.xBest = r.maxX;
		if (r.maxX < st.xBest - job.xdrop) { r.minScore = before(si.seed); r.minNode = None; r.maxX = INT32_MIN; r.maxXNode = None; r.nodes = 0; st.xBest = 0; }
		sh.width = r.nodes;
	}
	__syncthreads();
	const uint32_t kept = sh.width;
	if (ok && kept)
	{
		for (uint32_t i = tid; i < count; i += 32)
		{
			uint32_t at = NodeSet::home(m.setNode[c][i]) & (z.T - 1);
			while (atomicCAS(&m.setTable[c][at], 0, i + 1) != 0) at = (at + 1) & (z.T - 1);
			m.setPos[c][i] = at;
		}
		__syncthreads();
		if (tid == 0)
		{
			PhmapOrder order { m.slot, m.scratch, z.T };
			if (!order.run(m.setNode[c], count, st.prevCount, m.setOrder[c])) { sh.go = 0; sh.failed = Phmap; }
		}
	}
	__syncthreads();
	if (tid == 0)
	{
		bool good = sh.go;
		if (Check && good)
		{
			const Expected& ex = d.expected[job.slices + st.slice];
			const SliceResult& w = ex.want;
			bool eq = r.minScore == w.minScore && r.minNode == w.minNode && r.minOffset == w.minOffset && r.maxX == w.maxX && r.maxXNode == w.maxXNode && r.nodes == w.nodes && r.columns == w.columns;
			for (uint32_t i = 0; eq && i < r.nodes; i++)
			{
				const uint32_t n = m.setOrder[c][i];
				const Record& a = m.setRecord[c][n]; const Record& b = d.wantRecord[ex.first + i];
				eq = m.setNode[c][n] == d.wantNode[ex.first + i] && same(a.s.start, b.s.start) && same(a.s.stop, b.s.stop) && a.s.HP == b.s.HP && a.s.HN == b.s.HN && a.s.exists == b.s.exists && a.minScore == b.minScore && a.maxX == b.maxX;
			}
			if (!eq) mine.bad++;
		}
		if (good) { st.waiting = 1 + kept; st.outJob = st.job; st.outSlice = st.slice; st.outSet = c; st.result = r; }
		st.prevMin = r.minScore; st.prevBand = Bandwidth; st.prevCount = kept; st.slice++;
		if (!good || st.slice == job.count)
		{
			if (good) mine.done++; else mine.failed++;
			d.status[st.job % d.statusCount] = good ? Done : sh.failed;
			st.slice = 0xffffffffu; // asks for the next job; the set tables are cleaned by all threads
		}
		sh.go = good; sh.width = ok ? kept : 0; sh.prevCount = st.slice == 0xffffffffu;
		lap(3);
	}
	__syncthreads();
	if (sh.prevCount) { for (uint32_t i = tid; i < sh.width; i += 32) m.setTable[c][m.setPos[c][i]] = 0; }
	__syncthreads();
}

// Copies the finished slice of the lane, in the order they were added, to the shared output. Returns false if there is no room before the host empties it.
__device__ bool writeSlice(const Data& d, const LaneMemory& m, LaneState& st, Shared& sh)
{
	const uint32_t tid = threadIdx.x, count = st.waiting - 1;
	const Output& o = d.out;
	__shared__ unsigned long long place;
	if (tid == 0)
	{
		unsigned long long old = *(volatile unsigned long long*)o.used;
		for (;;)
		{
			place = ~0ULL;
			if ((old & 0xffffffffffULL) + count > o.recordCapacity || (old >> 40) == o.sliceCapacity) break;
			const unsigned long long seen = atomicCAS(o.used, old, old + (1ULL << 40) + count);
			if (seen == old) { place = old; break; }
			old = seen;
		}
		if (place != ~0ULL) { o.slices[place >> 40] = OutSlice { st.outJob, st.outSlice, place & 0xffffffffffULL, st.result }; }
	}
	__syncthreads();
	const unsigned long long at = place;
	if (at == ~0ULL) return false;
	const uint64_t first = at & 0xffffffffffULL;
	const uint32_t c = st.outSet;
	for (uint32_t i = tid; i < count; i += 32)
	{
		o.node[first + i] = m.setNode[c][i];
		o.record[first + i] = m.setRecord[c][i];
	}
	__syncthreads();
	if (tid == 0) st.waiting = 0;
	__syncthreads();
	return true;
}

template <class T> __device__ __forceinline__ T* at(char*& p, size_t n) { T* r = (T*)p; p += (n * sizeof(T) + 15) & ~(size_t)15; return r; }
__device__ LaneMemory laneMemory(char* p, const Sizes& z)
{
	LaneMemory m;
	m.order = at<uint64_t>(p, z.N); m.table = at<uint64_t>(p, z.T); m.heapSlot = at<uint32_t>(p, z.N); m.node = at<uint32_t>(p, z.N); m.count = at<uint32_t>(p, z.N);
	m.first = at<uint32_t>(p, z.N); m.last = at<uint32_t>(p, z.N); m.curIndex = at<uint32_t>(p, z.N); m.seeded = at<uint8_t>(p, z.N); m.linkHead = at<uint32_t>(p, z.N);
	m.queued = at<uint32_t>(p, z.N); m.spec = at<Spec>(p, z.N); m.fresh = at<Spec>(p, z.N); m.edges = at<Arrive>(p, z.E); m.linkPool = at<Link>(p, z.E);
	for (int i = 0; i < 2; i++) { m.frontier[i] = at<uint32_t>(p, z.N); m.setNode[i] = at<uint32_t>(p, z.N); m.setRecord[i] = at<Record>(p, z.N); m.setTable[i] = at<uint32_t>(p, z.T); m.setPos[i] = at<uint32_t>(p, z.N); m.setOrder[i] = at<uint32_t>(p, z.N); }
	m.slot = at<uint32_t>(p, z.T); m.scratch = at<uint32_t>(p, z.T);
	return m;
}
static size_t laneBytes(const Sizes& z)
{
	return (size_t)z.N * (8 + 4 * 8 + 1 + 2 * sizeof(Spec) + 2 * (4 * 4 + sizeof(Record))) + (size_t)z.T * (8 + 4 * 4) + (size_t)z.E * (sizeof(Arrive) + sizeof(Link)) + 64 * 32;
}

template <int Check> __global__ void run(Data d, char* memory, size_t laneSize, Sizes z, LaneState* states, Totals* totals, long long budget)
{
	__shared__ Shared sh; __shared__ LaneState st; __shared__ uint32_t live;
	const LaneMemory m = laneMemory(memory + laneSize * blockIdx.x, z);
	const long long begin = clock64();
	Totals mine {};
	if (threadIdx.x == 0) st = states[blockIdx.x];
	__syncthreads();
	for (;;)
	{
		if (st.waiting != 0 && !writeSlice(d, m, st, sh)) break;
		__syncthreads();
		if (threadIdx.x == 0)
		{
			live = clock64() - begin < budget;
			if (live && st.slice == 0xffffffffu)
			{
				uint32_t j = *(volatile uint32_t*)&totals->next;
				while (j < d.total) { const uint32_t seen = atomicCAS(&totals->next, j, j + 1); if (seen == j) break; j = seen; }
				if (j >= d.total) live = 0; else { st.job = j; st.slice = 0; st.prevCount = 0; st.prevMin = 0; st.prevBand = 1; st.xBest = 0; }
			}
		}
		__syncthreads();
		if (!live) break;
		slice<Check>(d, m, z, st, sh, mine);
	}
	if (threadIdx.x == 0)
	{
		states[blockIdx.x] = st;
		atomicAdd(&totals->done, mine.done); atomicAdd(&totals->failed, mine.failed); atomicAdd(&totals->bad, mine.bad); atomicAdd(&totals->wrongHits, mine.wrongHits); atomicMax(&totals->maxSlots, mine.maxSlots); atomicMax(&totals->maxEdges, mine.maxEdges);
		atomicAdd(&totals->visits, mine.visits); atomicAdd(&totals->hits, mine.hits); atomicAdd(&totals->columns, mine.columns); atomicAdd(&totals->spec, mine.spec); atomicAdd(&totals->waves, mine.waves); atomicAdd(&totals->slices, mine.slices);
		for (int i = 0; i < 4; i++) atomicAdd(&totals->cycles[i], mine.cycles[i]);
	}
}
}
