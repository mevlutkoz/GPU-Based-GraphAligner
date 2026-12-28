#pragma once
// G9 (D4): one slice of the banded DP (calculateSlice / getMultiseedSlices of GraphAlignerBitvectorBanded.h) for one lane, host and device.
// Visit order, tie order and output order are upstream's. Anything outside the capacities
// fails and the whole job goes back to the CPU.
#include "GaDpQueue.h"

namespace gadp {
constexpr uint32_t None = 0xffffffffu;
constexpr int32_t Bandwidth = 10;

struct Graph {
	const uint64_t* bases;     // 2 per node
	const uint32_t* component;
	const uint32_t* onlyIn;    // the in-neighbor if there is exactly one, else None
	const uint32_t* outFirst;  // CSR, nodes + 1
	const uint32_t* out;
	const uint8_t* length;     // bit 7: Linearizable
	uint32_t firstAmbiguous;
	const uint64_t* ambiguous; // 4 per node from firstAmbiguous on: positions matching A, C, G, T
};

struct Record { State s; int32_t minScore, maxX; }; // maxX: nodeMaxExactEndposScore

struct SliceResult { int32_t minScore; uint32_t minNode, minOffset; int32_t maxX; uint32_t maxXNode; uint32_t nodes; uint64_t columns; };

struct ListEdge { Edge e; uint32_t next; };
struct EdgeRef { const ListEdge* pool; mutable uint32_t at; GA_HD const Edge& operator[](uint32_t) const { const ListEdge& l = pool[at]; at = l.next; return l.e; } };

// Nodes of one slice in the order they were added, their records and a lookup table.
struct NodeSet {
	uint32_t* node;
	Record* record;
	uint32_t* table; // local index + 1, 0 = empty; tableMask + 1 entries
	uint32_t* order; // local indices in phmap iteration order
	uint32_t count, tableMask, capacity;
	static GA_HD uint32_t home(uint32_t n) { return (uint32_t)((n * 0x9e3779b97f4a7c15ULL) >> 40); }
	GA_HD uint32_t find(uint32_t n) const
	{
		for (uint32_t at = home(n) & tableMask;; at = (at + 1) & tableMask)
		{
			const uint32_t v = table[at];
			if (v == 0) return None;
			if (node[v - 1] == n) return v - 1;
		}
	}
	GA_HD uint32_t add(uint32_t n)
	{
		if (count == capacity) return None;
		uint32_t at = home(n) & tableMask;
		while (table[at] != 0) at = (at + 1) & tableMask;
		node[count] = n;
		table[at] = count + 1;
		return count++;
	}
	GA_HD void clear() { for (uint32_t i = 0; i < count; i++) { uint32_t at = home(node[i]) & tableMask; while (table[at] != 0) { table[at] = 0; at = (at + 1) & tableMask; } } count = 0; }
};

// Iteration order of phmap::flat_hash_map<size_t, ...> after reserve(reserved) and inserting node[0..count) in this order.
// slots: at least 2 * capacity entries of scratch; capacity is 2^k - 1. Returns false if the scratch is too small.
struct PhmapOrder {
	uint32_t* slot;      // local index + 1, 0 = empty
	uint32_t* scratch;
	uint32_t limit;      // entries available in slot and scratch
	static GA_HD uint64_t mix(uint64_t a)
	{
		const uint64_t k = 0xde5fb9d2630458e9ULL;
#ifdef __CUDA_ARCH__
		return __umul64hi(a, k) + a * k;
#else
		return (uint64_t)(((unsigned __int128)a * k) >> 64) + a * k;
#endif
	}
	static GA_HD uint32_t growth(uint32_t c) { return c - c / 8; }
	static GA_HD void place(uint32_t* slot, uint32_t capacity, uint32_t node, uint32_t value)
	{
		uint64_t offset = (mix(node) >> 7) & capacity;
		for (uint64_t index = 0;;)
		{
			for (uint32_t i = 0; i < 16; i++)
			{
				const uint32_t at = (uint32_t)((offset + i) & capacity);
				if (at != capacity && slot[at] == 0) { slot[at] = value; return; }
			}
			index += 16;
			offset = (offset + index) & capacity;
		}
	}
	GA_HD bool run(const uint32_t* node, uint32_t count, uint32_t reserved, uint32_t* order)
	{
		uint32_t capacity = 0;
		if (reserved > 0)
		{
			const uint32_t want = reserved + (reserved - 1) / 7;
			capacity = 1;
			while (capacity < want) capacity = capacity * 2 + 1;
		}
		if (capacity >= limit) return false;
		for (uint32_t i = 0; i < capacity; i++) slot[i] = 0;
		for (uint32_t n = 0; n < count; n++)
		{
			if (capacity == 0 || n == growth(capacity))
			{
				const uint32_t bigger = capacity * 2 + 1;
				if (bigger >= limit) return false;
				for (uint32_t i = 0; i < bigger; i++) scratch[i] = 0;
				for (uint32_t i = 0; i < capacity; i++) if (slot[i] != 0) place(scratch, bigger, node[slot[i] - 1], slot[i]);
				uint32_t* t = slot; slot = scratch; scratch = t;
				capacity = bigger;
			}
			place(slot, capacity, node[n], n + 1);
		}
		uint32_t o = 0;
		for (uint32_t i = 0; i < capacity; i++) if (slot[i] != 0) order[o++] = slot[i] - 1;
		return o == count;
	}
};

GA_HD int32_t minOver(const WS& s, uint64_t minima, int32_t start, int32_t best)
{
	while (minima != 0)
	{
		const uint64_t m = minima ^ (minima - 1);
		const int32_t here = start + popc(s.VP & m) - popc(s.VN & m);
		best = here < best ? here : best;
		minima &= minima - 1;
	}
	return best;
}
GA_HD uint64_t localMinima(const WS& s)
{
	const uint64_t d = s.VN - s.VP;
	return ((s.VP & d) >> 1) | (Top & (s.VN | ~d) & ~s.VP);
}
GA_HD int32_t minScoreOf(const WS& s) // getMinScore
{
	const int32_t start = before(s);
	return minOver(s, localMinima(s) & ~1ULL, start, start + (int32_t)(s.VP & 1) - (int32_t)(s.VN & 1));
}
GA_HD int32_t changedMinScore(const WS& s, const WS& old) // changedMinScore
{
	const int32_t start = before(s), oldStart = before(old);
	uint64_t minima = localMinima(s);
	if (s.end + popc(s.VN) >= old.end - popc(old.VP))
	{
		uint64_t smaller, bigger;
		if (oldStart >= start) differenceMasks(s.VP, s.VN, old.VP, old.VN, oldStart - start, smaller, bigger);
		else differenceMasks(old.VP, old.VN, s.VP, s.VN, start - oldStart, bigger, smaller);
		if (smaller != Ones)
		{
			minima |= (~smaller) >> 1 | (~smaller) << 1 | 1 | Top;
			minima &= smaller;
		}
	}
	return minOver(s, minima, start, start < oldStart ? start : NoScore);
}

struct SliceInput {
	uint64_t eq[4];
	WS seed;
	const uint32_t* seeds; uint32_t seedCount;
	int32_t j, errorCost;
};

struct Lane {
	Queue<1> queue;       // slot = position in the queue's own table, independent of NodeSet
	ListEdge* edges; uint32_t* firstEdge; uint32_t* lastEdge; // per queue slot
	uint32_t edgeCapacity;
	uint32_t* seedTable; uint32_t seedMask; // node + 1, 0 = empty
	PhmapOrder phmap;
};

GA_HD bool inSeeds(const Lane& l, uint32_t n)
{
	for (uint32_t at = NodeSet::home(n) & l.seedMask;; at = (at + 1) & l.seedMask) { if (l.seedTable[at] == n + 1) return true; if (l.seedTable[at] == 0) return false; }
}

GA_HD bool push(Lane& l, uint32_t& edgeCount, const Graph& g, uint32_t node, int32_t score, const Edge& e)
{
	uint32_t index = 0;
	const uint32_t s = l.queue.insert(node, g.component[node], score, index);
	if (l.queue.failed || edgeCount == l.edgeCapacity) return false;
	const uint32_t at = edgeCount++;
	l.edges[at] = { e, None };
	if (index == 0) l.firstEdge[s] = at; else l.edges[l.lastEdge[s]].next = at;
	l.lastEdge[s] = at;
	return true;
}

GA_HD const uint64_t* ambiguousOf(const Graph& g, uint32_t node) { return node >= g.firstAmbiguous ? g.ambiguous + 4 * (size_t)(node - g.firstAmbiguous) : nullptr; }
GA_HD void nodeInput(Input& in, const Graph& g, const SliceInput& si, const NodeSet& prev, uint32_t node, bool seeded)
{
	in.bases[0] = g.bases[2 * (size_t)node]; in.bases[1] = g.bases[2 * (size_t)node + 1];
	for (int b = 0; b < 4; b++) in.eq[b] = si.eq[b];
	const uint32_t p = prev.find(node);
	if (p != None) in.previous = prev.record[p].s;
	else { in.previous.exists = 0; in.previous.HP = Ones; in.previous.HN = 0; in.previous.start = in.previous.stop = WS { 0, 0, 0 }; }
	if (seeded) in.extra = si.seed; else in.extra = WS { 0, 0, NoScore };
	in.seqOffset = si.j; in.errorCost = si.errorCost; in.length = g.length[node] & 127;
	const uint32_t only = g.onlyIn[node];
	in.singleInBand = only != None && prev.find(only) != None;
}

// Returns false if a capacity was exceeded.
template <int XMode, bool Wide>
GA_HD bool calculateSlice(const Graph& g, const SliceInput& si, const NodeSet& prev, int32_t prevMin, int32_t prevBandwidth, NodeSet& cur, Lane& l, SliceResult& r, uint32_t stamp)
{
	int32_t quit = prevMin + prevBandwidth;
	const int32_t seedBefore = before(si.seed);
	if (prevMin == NoScore - Bandwidth - 1) { prevMin = seedBefore; quit = seedBefore + Bandwidth; }
	if (prevMin > si.seed.end) { prevMin = si.seed.end; quit = quit > si.seed.end + Bandwidth ? quit : si.seed.end + Bandwidth; }
	if (si.j > 0 && prev.count == 0) quit = quit > si.seed.end + Bandwidth ? quit : si.seed.end + Bandwidth;
	r = SliceResult { NoScore - Bandwidth - 1, None, None, INT32_MIN, 0, 0, 0 };
	l.queue.begin(stamp);
	uint32_t edgeCount = 0;
	for (uint32_t o = 0; o < prev.count; o++)
	{
		const uint32_t p = prev.order[o], node = prev.node[p];
		const Record& rec = prev.record[p];
		if (rec.minScore > quit) continue;
		int32_t add = 0;
		if (g.length[node] & 128)
		{
			const uint32_t q = prev.find(g.onlyIn[node]);
			if (q != None && prev.record[q].s.stop.end < quit && prev.record[q].minScore < quit) add = 64;
		}
		if (!push(l, edgeCount, g, node, rec.minScore + add, Edge { { Ones, 0, rec.s.start.end + 64 }, 1, 0 })) return false;
	}
	uint32_t seeded = 0;
	bool ok = true;
	if (seedBefore < quit + 64)
	{
		const int32_t first = seedBefore + (int32_t)(si.seed.VP & 1) - (int32_t)(si.seed.VN & 1);
		for (uint32_t s = 0; s < si.seedCount; s++)
		{
			const uint32_t node = si.seeds[s];
			if (inSeeds(l, node)) continue;
			if (++seeded * 2 > l.seedMask) { ok = false; break; }
			uint32_t at = NodeSet::home(node) & l.seedMask;
			while (l.seedTable[at] != 0) at = (at + 1) & l.seedMask;
			l.seedTable[at] = node + 1;
			if (!push(l, edgeCount, g, node, first, Edge { si.seed, 1, 1 })) { ok = false; break; }
		}
	}
	int32_t rowMin = r.minScore;
	while (ok && l.queue.size > 0)
	{
		const uint32_t slot = l.queue.heapSlot[0], node = l.queue.node[slot];
		const bool isSeed = seeded != 0 && inSeeds(l, node);
		uint32_t c = cur.find(node);
		const bool firstCalc = c == None;
		if (firstCalc)
		{
			c = cur.add(node);
			if (c == None) { ok = false; break; }
			Record& n = cur.record[c];
			n.s = State { { 0, 0, NoScore }, { 0, 0, NoScore }, 0, 0, 0 };
			n.minScore = NoScore;
			n.maxX = 0;
			if (isSeed) { n.s.start = n.s.stop = si.seed; n.s.exists = 1; n.minScore = si.seed.end; }
		}
		Record& rec = cur.record[c];
		WS oldEnd = rec.s.stop;
		if (isSeed) oldEnd = merge<false>(oldEnd, si.seed);
		Input in;
		nodeInput(in, g, si, prev, node, isSeed);
		in.edges = l.queue.count[slot];
		const EdgeRef edges { l.edges, l.firstEdge[slot] };
		const Result calc = node >= g.firstAmbiguous ? calculateNode<XMode, Wide, true>(in, rec.s, edges, ambiguousOf(g, node)) : calculateNode<XMode, Wide>(in, rec.s, edges);
		l.queue.pop();
		if (calc.maxX > rec.maxX) rec.maxX = calc.maxX;
		if (calc.minScore < rowMin) rowMin = calc.minScore;
		if (calc.minScore < rec.minScore) rec.minScore = calc.minScore;
		const WS end = rec.s.stop;
		if (firstCalc || !same(end, oldEnd))
		{
			const int32_t score = firstCalc ? minScoreOf(end) : changedMinScore(end, oldEnd);
			if (score <= rowMin + Bandwidth)
				for (uint32_t e = g.outFirst[node]; e < g.outFirst[node + 1]; e++)
					if (!push(l, edgeCount, g, g.out[e], score, Edge { end, 0, 0 })) { ok = false; break; }
		}
		if (calc.minScore < r.minScore) { r.minScore = calc.minScore; r.minNode = node; r.minOffset = calc.minOffset; }
		if (calc.maxX > r.maxX) { r.maxX = calc.maxX; r.maxXNode = node; }
		r.columns += calc.columns;
	}
	if (seeded != 0) for (uint32_t s = 0; s < si.seedCount; s++)
		for (uint32_t at = NodeSet::home(si.seeds[s]) & l.seedMask; l.seedTable[at] != 0; at = (at + 1) & l.seedMask) l.seedTable[at] = 0;
	r.nodes = cur.count;
	return ok;
}

// Slice bookkeeping of getMultiseedSlices after calculateSlice: X-drop reset, then the iteration order the next slice will use.
GA_HD bool finishSlice(const SliceInput& si, int32_t xdrop, int32_t& xBest, uint32_t previousNodes, NodeSet& cur, Lane& l, SliceResult& r)
{
	if (r.maxX > xBest) xBest = r.maxX;
	if (r.maxX < xBest - xdrop)
	{
		cur.clear();
		r.minScore = before(si.seed);
		r.minNode = None;
		r.maxX = INT32_MIN;
		r.maxXNode = None;
		r.nodes = 0;
		xBest = 0;
		return true;
	}
	return l.phmap.run(cur.node, cur.count, previousNodes, cur.order);
}
}
