// Synthetic jobs in the dump format: cyclic graphs, self loops, double edges, 1..64 bp nodes, many seeds. The expected table comes from the
// host code (checked against upstream by test_dp_slice), so these jobs only test the GPU-specific part. Usage: gen <dir> <seed> <jobs> [ambiguous nodes per 1000]
#include "DpJobs.h"
#include <random>
#include <algorithm>
using namespace gadp;
template <class T> void put(std::ofstream& o, const std::vector<T>& v) { const uint64_t n = v.size(); o.write((const char*)&n, 8); o.write((const char*)v.data(), n * sizeof(T)); }
template <class T> void put(std::ofstream& o, const T& v) { o.write((const char*)&v, sizeof v); }
#define main unused_main
#include "test_dp_slice.cpp"
#undef main
int main(int argc, char** argv)
{
	const std::string dir = argv[1]; std::mt19937_64 rng(atoi(argv[2])); const int jobs = atoi(argv[3]); const int amb = argc > 4 ? atoi(argv[4]) : 0;
	const uint32_t n = 6000, block = 24; const uint32_t firstAmb = n - n * amb / 1000; std::vector<uint64_t> ambiguous; for (uint32_t i = firstAmb; i < n; i++) { uint64_t m[4]; for (auto& x : m) x = rng() & rng(); m[rng() % 4] |= ~(m[0] | m[1] | m[2] | m[3]); for (auto x : m) ambiguous.push_back(x); }
	std::vector<uint64_t> bases(2 * n); std::vector<uint32_t> comp(n), only(n, None), first(n + 1), out; std::vector<uint8_t> len(n); std::vector<std::vector<uint32_t>> o(n); std::vector<uint32_t> in(n), from(n);
	for (uint32_t i = 0; i < n; i++) { bases[2*i] = rng(); bases[2*i+1] = rng(); comp[i] = i / block; len[i] = rng() % 4 == 0 ? 1 + rng() % 4 : rng() % 3 ? 64 : 1 + rng() % 64; }
	const auto add = [&](uint32_t a, uint32_t b) { o[a].push_back(b); in[b]++; from[b] = a; };
	for (uint32_t i = 0; i < n; i++)
	{
		const uint32_t kind = (i / block) % 4;                          // 0 linear, 1 bubbles, 2 cycles, 3 dense
		if (i + 1 < n) add(i, i + 1);
		const uint32_t b = i / block * block, e = std::min(n, b + block);
		if (kind == 1 && i + 3 < n && rng() % 3 == 0) add(i, i + 2 + rng() % 2);
		if (kind == 2 && rng() % 5 == 0) add(i, b + rng() % (e - b));
		if (kind == 2 && rng() % 20 == 0) add(i, i);
		if (kind == 3) for (int k = rng() % 4; k > 0; k--) { const uint32_t t = b + rng() % (e - b); add(i, t); if (rng() % 6 == 0) add(i, t); }
	}
	uint32_t at = 0; for (uint32_t i = 0; i < n; i++) { std::shuffle(o[i].begin(), o[i].end(), rng); first[i] = at; for (uint32_t t : o[i]) { out.push_back(t); at++; } if (in[i] == 1) { only[i] = from[i]; if (rng() % 2) len[i] |= 128; } } first[n] = at;
	// self loop as the only in-edge cannot be linearizable upstream
	for (uint32_t i = 0; i < n; i++) if (only[i] == i) len[i] &= 127;
	{ std::ofstream f(dir + "/graph.bin", std::ios::binary); put(f, bases); put(f, comp); put(f, only); put(f, first); put(f, out); put(f, len); put(f, (uint64_t)firstAmb); put(f, ambiguous); }
	const GraphData gd(dir + "/graph.bin"); const Graph g = gd.view(); Storage st; uint32_t stamp = 0; size_t visits = 0, total = 0, resets = 0;
	for (int j = 0; j < jobs; j++)
	{
		const uint32_t slices = 1 + rng() % 40; std::string read; uint32_t v = rng() % (n - 200), p = 0; const uint32_t startNode = v; std::vector<uint32_t> path;
		while (read.size() < slices * 64) { if (read.size() % 64 == 0) path.push_back(v); int c = (bases[2*v + p / 32] >> (p % 32 * 2)) & 3; const int e = rng() % 100; if (e < 3) c = rng() % 4; if (e != 3) read += (char)c; if (e == 4) read += (char)(rng() % 4); if (++p >= (len[v] & 127u)) { p = 0; if (o[v].empty()) v = startNode; else v = o[v][rng() % o[v].size()]; } if (rng() % 3000 == 0) v = rng() % n; }
		std::ofstream f(dir + "/job" + std::to_string(j + 1) + ".bin", std::ios::binary); const int32_t cost = 567 , xdrop = rng() % 4 ? 20000 : 1500; put(f, slices); put(f, cost); put(f, xdrop); put(f, (int32_t)Bandwidth);
		int32_t prevMin = 0, prevBand = 1, xBest = 0; st.set[0].clear(); st.set[1].clear(); bool dead = false;
		for (uint32_t s = 0; s < slices; s++)
		{
			SliceHeader h {}; std::vector<uint32_t> seeds; for (int i = 0; i < 64; i++) h.eq[(int)read[s * 64 + i]] |= 1ULL << i;
			if (s == 0 || rng() % 4) for (int k = 5 + rng() % 200; k > 0; k--) seeds.push_back(rng() % 4 ? std::min<uint32_t>(n - 1, path[std::min<size_t>(s, path.size() - 1)] + rng() % 6) : rng() % n);
			if (!seeds.empty() && rng() % 3 == 0) seeds.push_back(seeds[0]);
			// seed word as in getSeedSlice: score falls behind the row number by a constant, first step down
			h.seed = { ~1ULL, 1, 0 }; h.seed.end = (int32_t)(s * 64 / 5) + (int32_t)(rng() % 24) + 62;
			SliceInput si; for (int b = 0; b < 4; b++) si.eq[b] = h.eq[b]; si.seed = h.seed; si.seeds = seeds.data(); si.seedCount = seeds.size(); si.j = s * 64; si.errorCost = cost;
			NodeSet& prev = st.set[s % 2]; NodeSet& cur = st.set[(s + 1) % 2]; cur.clear(); SliceResult r {};
			std::vector<uint32_t> nodes; std::vector<Record> recs;
			if (!dead)
			{
				if (!(calculateSlice<2, true>(g, si, prev, prevMin, prevBand, cur, st.lane, r, ++stamp) && finishSlice(si, xdrop, xBest, prev.count, cur, st.lane, r))) { dead = true; r = {}; }
				else { prevMin = r.minScore; prevBand = Bandwidth; resets += r.nodes == 0; for (uint32_t i = 0; i < r.nodes; i++) { nodes.push_back(cur.node[cur.order[i]]); recs.push_back(cur.record[cur.order[i]]); } total += r.nodes; visits += r.columns; }
			}
			h.minScore = r.minScore; h.minNode = r.minNode; h.minOffset = r.minOffset; h.maxX = r.maxX; h.maxXNode = r.maxXNode; h.nodes = r.nodes; h.seeds = seeds.size(); h.columns = r.columns;
			put(f, h); put(f, seeds); put(f, nodes); put(f, recs);
		}
		if (dead) printf("job%d is over the capacity\n", j + 1);
	}
	printf("%d jobs, %zu nodes, %zu columns, %zu empty slices\n", jobs, total, visits, resets);
}
