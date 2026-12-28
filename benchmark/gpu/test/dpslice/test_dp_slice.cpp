// GaDpSlice.h on the host against complete upstream DP tables: every slice value, every node record and the node (iteration) order.
// Usage: test_dp_slice <graph.bin> <job.bin>...   Exit 1 on any difference.
#include "DpJobs.h"
#include <chrono>
using namespace gadp;

struct Storage {
	static constexpr uint32_t N = 1 << 15, T = 1 << 17;
	std::vector<uint32_t> node[2], table[2], order[2], hs, qnode, qcount, first, last, seeds, slot, scratch; std::vector<Record> record[2];
	std::vector<uint64_t> heap, qtable; std::vector<ListEdge> edges;
	NodeSet set[2]; Lane lane;
	Storage() : hs(N), qnode(N * 2), qcount(N * 2), first(N * 2), last(N * 2), seeds(1 << 15), slot(T), scratch(T), heap(N * 2), qtable(T), edges(1 << 18)
	{
		hs.resize(N * 2);
		for (int i = 0; i < 2; i++) { node[i].resize(N); table[i].resize(T); order[i].resize(N); record[i].resize(N); set[i] = { node[i].data(), record[i].data(), table[i].data(), order[i].data(), 0, T - 1, N }; }
		lane.queue = Queue<1> { heap.data(), hs.data(), qtable.data(), qnode.data(), qcount.data(), T - 1, N * 2, N * 2 };
		lane.edges = edges.data(); lane.firstEdge = first.data(); lane.lastEdge = last.data(); lane.edgeCapacity = edges.size();
		lane.seedTable = seeds.data(); lane.seedMask = seeds.size() - 1;
		lane.phmap = { slot.data(), scratch.data(), T };
	}
};

static bool equal(const Record& a, const Record& b) { return same(a.s.start, b.s.start) && same(a.s.stop, b.s.stop) && a.s.HP == b.s.HP && a.s.HN == b.s.HN && a.s.exists == b.s.exists && a.minScore == b.minScore && a.maxX == b.maxX; }

int main(int argc, char** argv)
{
	const GraphData graph(argv[1]);
	const Graph g = graph.view();
	Storage st;
	size_t jobs = 0, failed = 0, slices = 0, nodes = 0, empty = 0, badSlices = 0, badNodes = 0, badOrder = 0;
	uint64_t columns = 0; double seconds = 0; uint32_t stamp = 0;
	for (int a = 2; a < argc; a++)
	{
		const JobData job(argv[a]);
		int32_t prevMin = 0, prevBand = 1, xBest = 0;
		st.set[0].clear(); st.set[1].clear();
		jobs++;
		for (size_t s = 0; s < job.slices.size(); s++)
		{
			const SliceData& want = job.slices[s];
			NodeSet& prev = st.set[s % 2]; NodeSet& cur = st.set[(s + 1) % 2];
			cur.clear();
			SliceInput si; for (int b = 0; b < 4; b++) si.eq[b] = want.h.eq[b];
			si.seed = want.h.seed; si.seeds = want.seeds.data(); si.seedCount = want.seeds.size(); si.j = s * 64; si.errorCost = job.errorCost;
			SliceResult r;
			const auto t = std::chrono::steady_clock::now();
			const bool ok = calculateSlice<2, true>(g, si, prev, prevMin, prevBand, cur, st.lane, r, ++stamp) && finishSlice(si, job.xdrop, xBest, prev.count, cur, st.lane, r);
			seconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - t).count();
			if (!ok) { failed++; printf("%s slice %zu: capacity\n", argv[a], s); break; }
			prevMin = r.minScore; prevBand = Bandwidth;
			slices++; nodes += r.nodes; columns += r.columns; empty += r.nodes == 0;
			const auto& h = want.h;
			const bool same = r.minScore == h.minScore && r.minNode == h.minNode && r.minOffset == h.minOffset && r.maxX == h.maxX && r.maxXNode == h.maxXNode && r.nodes == h.nodes && r.columns == h.columns;
			if (!same && badSlices++ < 3) printf("%s slice %zu: min %d/%d node %u/%u offset %u/%u maxX %d/%d node %u/%u nodes %u/%u columns %llu/%llu\n", argv[a], s, r.minScore, h.minScore, r.minNode, h.minNode,
				r.minOffset, h.minOffset, r.maxX, h.maxX, r.maxXNode, h.maxXNode, r.nodes, h.nodes, (unsigned long long)r.columns, (unsigned long long)h.columns);
			if (r.nodes != h.nodes) break;
			for (uint32_t i = 0; i < r.nodes; i++)
			{
				const uint32_t c = cur.order[i];
				if (cur.node[c] != want.nodes[i]) { badOrder++; continue; }
				if (!equal(cur.record[c], want.records[i])) badNodes++;
			}
		}
	}
	printf("jobs %zu (not run %zu) | slices %zu (empty %zu) | nodes %zu | wrong slices %zu, node records %zu, order positions %zu | %.1f ns/column\n", jobs, failed, slices, empty, nodes, badSlices, badNodes, badOrder, seconds * 1e9 / columns);
	return badSlices + badNodes + badOrder + failed != 0;
}
