// Checks GaDpNode.h against node calculations recorded from upstream GraphAligner (profile/instrument_d3cap.py), then times the variants.
// Usage: test_dp_node <capture.bin> [timing passes]. Exit code 1 on any difference.
#include "GaDpNode.h"
#include <algorithm>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <vector>
using namespace gadp;

struct Records { std::vector<Input> in; std::vector<size_t> first; std::vector<Edge> edges; std::vector<State> own; std::vector<Result> result; };

static bool equal(const State& a, const State& b) { return a.exists == b.exists && (!a.exists || (same(a.start, b.start) && same(a.stop, b.stop) && a.HP == b.HP && a.HN == b.HN)); }
static bool equal(const Result& a, const Result& b) { return a.minScore == b.minScore && a.minOffset == b.minOffset && a.maxX == b.maxX && a.columns == b.columns; }

template <int X, bool R> size_t check(const Records& r)
{
	size_t bad = 0;
	for (size_t i = 0; i < r.in.size(); i++)
	{
		State own = r.in[i].own;
		const Result out = calculateNode<X, R>(r.in[i], own, r.edges.data() + r.first[i]);
		if (!equal(out, r.result[i]) || !equal(own, r.own[i]))
		{
			if (bad++ < 3) printf("  diff record %zu: min %d/%d off %d/%d x %d/%d cols %d/%d state %d\n", i, out.minScore, r.result[i].minScore, out.minOffset,
				r.result[i].minOffset, out.maxX, r.result[i].maxX, out.columns, r.result[i].columns, equal(own, r.own[i]));
		}
	}
	return bad;
}

template <int X, bool R> double nsPerColumn(const Records& r, uint64_t& sink)
{
	size_t columns = 0;
	const auto t = std::chrono::steady_clock::now();
	for (size_t i = 0; i < r.in.size(); i++)
	{
		State own = r.in[i].own;
		const Result out = calculateNode<X, R>(r.in[i], own, r.edges.data() + r.first[i]);
		columns += out.columns;
		sink += out.maxX + own.stop.VP;
	}
	return std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - t).count() / columns;
}

static Records subset(const Records& r, bool seed)
{
	Records out;
	out.edges = r.edges;
	for (size_t i = 0; i < r.in.size(); i++) if ((r.in[i].extra.end != NoScore) == seed) { out.in.push_back(r.in[i]); out.first.push_back(r.first[i]); }
	return out;
}

int main(int argc, char** argv)
{
	Records r;
	std::ifstream f(argv[1], std::ios::binary);
	Input in;
	size_t early = 0, extra = 0, noPrevious = 0, revisit = 0, multi = 0;
	while (f.read((char*)&in, sizeof in))
	{
		r.first.push_back(r.edges.size());
		r.edges.resize(r.edges.size() + in.edges);
		f.read((char*)(r.edges.data() + r.first.back()), in.edges * sizeof(Edge));
		State own; Result out;
		f.read((char*)&own, sizeof own);
		f.read((char*)&out, sizeof out);
		if (!f) { printf("truncated capture\n"); return 1; }
		r.in.push_back(in); r.own.push_back(own); r.result.push_back(out);
		early += out.columns != in.length; extra += in.extra.end != NoScore; noPrevious += !in.previous.exists; revisit += in.own.exists; multi += in.edges > 1;
	}
	if (r.in.empty()) { printf("empty capture\n"); return 1; }
	printf("records %zu | early return %zu | seed %zu | no previous %zu | state exists %zu | several edges %zu\n", r.in.size(), early, extra, noPrevious, revisit, multi);
	const size_t bad[3] = { check<0, false>(r), check<0, true>(r), check<2, true>(r) };
	printf("differences: port of upstream %zu, wide merge %zu, wide merge + AVX2 X-score %zu\n", bad[0], bad[1], bad[2]);
	// Wide merge against the general merge: consecutive recorded columns at every relative offset, and random slices.
	size_t cases = 0, mergeBad = 0;
	uint64_t seed = 88172645463325252ULL;
	const auto random = [&] { seed ^= seed << 13; seed ^= seed >> 7; seed ^= seed << 17; return seed; };
	for (size_t i = 0; i < r.own.size(); i++) for (int d = -135; d <= 135; d += 1 + random() % 5)
	{
		WS a = r.own[i].stop, b = i % 3 ? r.own[(i + 1) % r.own.size()].stop : WS { random(), random() & (i % 2 ? random() : Ones), 0 };
		if (i % 5 == 0) a = WS { i % 2 ? Ones : 0, i % 2 ? 0 : Ones, 500 };
		b.VN &= ~b.VP;
		b.end = before(a) + d + popc(b.VP) - popc(b.VN);
		cases++;
		mergeBad += !same(merge<true>(a, b), merge<false>(a, b));
	}
	printf("wide vs general merge: %zu cases, %zu differences\n", cases, mergeBad);
	// Negative control: a corrupted expected value and a dropped input must be reported.
	Records m = r;
	m.result[0].maxX++;
	for (size_t i = 0; i < m.in.size(); i++) m.in[i].previous.HP ^= 2;
	printf("negative control (must be > 0): %zu\n", check<2, true>(m));
	const int passes = argc > 2 ? atoi(argv[2]) : 0;
	std::vector<double> t[3];
	uint64_t sink = 0;
	for (int p = 0; p < passes; p++) { t[0].push_back(nsPerColumn<0, false>(r, sink)); t[1].push_back(nsPerColumn<0, true>(r, sink)); t[2].push_back(nsPerColumn<2, true>(r, sink)); }
	for (auto& v : t) if (passes) { std::sort(v.begin(), v.end()); printf("ns/column median %.2f (%.2f-%.2f)\n", v[v.size() / 2], v.front(), v.back()); }
	for (int seed = 1; passes && seed >= 0; seed--)
	{
		const Records part = subset(r, seed);
		std::vector<double> v;
		for (int p = 0; p < passes; p++) v.push_back(nsPerColumn<2, true>(part, sink));
		std::sort(v.begin(), v.end());
		printf("%s nodes, wide: %zu records, ns/column median %.2f\n", seed ? "seed" : "other", part.in.size(), v[v.size() / 2]);
	}
	printf("sink %llu\n", (unsigned long long)sink);
	return bad[0] + bad[1] + bad[2] + mergeBad != 0;
}
