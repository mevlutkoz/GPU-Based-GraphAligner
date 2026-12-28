#pragma once
// G9 (D3): AVX2 versions of two WordSlice.h functions, used inside the unchanged alignment code.
// GA_ALIGN_MODE=fast selects them (default upstream); GA_ALIGN_VERIFY=1 also runs upstream and aborts on any difference.
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <vector>
#include "GaDpNode.h"

namespace gaalign {
inline bool isSet(const char* name, const char* value) { const char* v = std::getenv(name); return v && !std::strcmp(v, value); }
inline const bool fast = [] {
	const bool on = isSet("GA_ALIGN_MODE", "fast");
#ifndef __AVX2__
	if (on) { std::fprintf(stderr, "GA_ALIGN_MODE=fast needs a build with AVX2\n"); std::exit(1); }
#endif
	if (!on && isSet("GA_ALIGN_VERIFY", "1")) { std::fprintf(stderr, "GA_ALIGN_VERIFY=1 needs GA_ALIGN_MODE=fast\n"); std::exit(1); }
	if (on) std::fprintf(stderr, "ALIGN mode=fast verify=%d\n", (int)isSet("GA_ALIGN_VERIFY", "1"));
	return on;
}();
inline const bool verify = fast && isSet("GA_ALIGN_VERIFY", "1");
// GA_ALIGN_NODE=fast: whole node calculation by GaDpNode.h (needs GA_ALIGN_MODE=fast).
inline const bool fastNode = [] {
	const bool on = isSet("GA_ALIGN_NODE", "fast");
	if (on && !isSet("GA_ALIGN_MODE", "fast")) { std::fprintf(stderr, "GA_ALIGN_NODE=fast needs GA_ALIGN_MODE=fast\n"); std::exit(1); }
	if (on) std::fprintf(stderr, "ALIGN node=fast\n");
	return on;
}();
[[noreturn]] inline void mismatch(const char* what) { std::fprintf(stderr, "ALIGNVERIFY FAIL %s\n", what); std::abort(); }

// Comparisons made in verify mode, printed at exit so that a run that compared nothing cannot pass as verified.
struct Totals {
	std::atomic<uint64_t> masks { 0 }, xscores { 0 }, nodes { 0 }, fallbacks { 0 };
	~Totals()
	{
		if (verify) std::fprintf(stderr, "ALIGNVERIFY %s masks=%llu xscores=%llu nodes=%llu\n", masks + xscores + nodes ? "OK" : "NOTHING COMPARED",
			(unsigned long long)masks.load(), (unsigned long long)xscores.load(), (unsigned long long)nodes.load());
		if (fastNode) std::fprintf(stderr, "ALIGN node fallbacks=%llu\n", (unsigned long long)fallbacks.load());
	}
};
inline Totals totals;
struct Counts {
	uint64_t masks = 0, xscores = 0, nodes = 0, fallbacks = 0;
	~Counts() { totals.masks += masks; totals.xscores += xscores; totals.nodes += nodes; totals.fallbacks += fallbacks; }
};
inline thread_local Counts counts;
inline void unsupportedCost(long long cost)
{
	static const bool once = [cost] { std::fprintf(stderr, "ALIGN note: X-score cost %lld is outside the AVX2 range, upstream loop used\n", cost); return true; }();
	(void)once;
}

#ifdef __AVX2__
inline __attribute__((always_inline)) bool masks(uint64_t lVP, uint64_t lVN, uint64_t rVP, uint64_t rVN, long long difference, uint64_t& ls, uint64_t& rs)
{
	if (difference > 128) { ls = gadp::Ones; rs = 0; return true; }
	if (difference < -128) { ls = 0; rs = gadp::Ones; return true; }
	return gadp::differenceMasksWide(gadp::WS { lVP, lVN, 0 }, gadp::WS { rVP, rVN, 0 }, (int32_t)difference, ls, rs);
}

constexpr long long Big = (1LL << 30) / 400; // scores and read offsets below this keep every X-score inside int32 (cost <= 400)
template <class S> inline bool toWs(const S& s, gadp::WS& out, bool mayBeNone = false)
{
	const bool none = mayBeNone && s.scoreEnd == std::numeric_limits<decltype(s.scoreEnd)>::max();
	out = { s.VP, s.VN, none ? gadp::NoScore : (int32_t)s.scoreEnd };
	return none || (s.scoreEnd < Big && s.scoreEnd > -Big);
}
template <class I> inline bool toState(const I& n, gadp::State& out)
{
	out.HP = n.HP[0]; out.HN = n.HN[0]; out.exists = n.exists;
	if (!n.exists) { out.start = out.stop = gadp::WS { 0, 0, 0 }; return true; }
	return toWs(n.startSlice, out.start) & toWs(n.endSlice, out.stop);
}
// One node calculation in place of calculateNodeClipPrecise. False: a value is outside the 32-bit range, nothing was changed.
template <class Item, class Edges, class Eq, class Chunks, class Slice, class Calc>
inline bool node(size_t i, Item& own, const Item& previous, const Edges& incoming, const Eq& eq, const Chunks& chunks, const Slice& extra,
	long long seqOffset, long long cost, size_t length, bool singleInBand, Calc& result)
{
	static thread_local std::vector<gadp::Edge> edges;
	gadp::Input in;
	gadp::State state;
	bool ok = cost > 0 && cost <= 400 && seqOffset < Big && toState(own, state) & toState(previous, in.previous) & toWs(extra, in.extra, true);
	edges.resize(incoming.size());
	for (size_t e = 0; e < incoming.size(); e++)
	{
		ok &= toWs(incoming[e].incoming, edges[e].in);
		edges[e].skipFirst = incoming[e].skipFirst;
		edges[e].force = incoming[e].forceCalculation;
	}
	if (!ok) { counts.fallbacks++; return false; }
	in.bases[0] = chunks[0]; in.bases[1] = chunks[1];
	for (size_t b = 0; b < 4; b++) in.eq[b] = eq.getEqI(b);
	in.seqOffset = (int32_t)seqOffset; in.errorCost = (int32_t)cost; in.length = (int32_t)length; in.singleInBand = singleInBand; in.edges = (uint32_t)edges.size();
	const gadp::Result r = gadp::calculateNode<2, true>(in, state, edges.data());
	own.startSlice = { state.start.VP, state.start.VN, state.start.end };
	own.endSlice = { state.stop.VP, state.stop.VN, state.stop.end };
	own.HP[0] = state.HP; own.HN[0] = state.HN; own.exists = true;
	result.minScore = r.minScore; result.minScoreNode = i; result.minScoreNodeOffset = r.minOffset;
	result.maxExactEndposScore = r.maxX; result.maxExactEndposNode = i; result.cellsProcessed = r.columns;
	return true;
}
#endif
}
