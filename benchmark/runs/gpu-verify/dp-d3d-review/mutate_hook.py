"""Review hook (GA_STAGE_HOOK): GA_MUT mutations of the gaalign::node integration, fallback counters, and a verify reference with the AVX2 helpers off."""
import sys
from pathlib import Path
src = Path(sys.argv[1])
def sub(name, pairs):
    p = src / name; raw = p.read_bytes(); crlf = b"\r\n" in raw; t = raw.decode().replace("\r\n", "\n")
    for a, b, n in pairs:
        if t.count(a) != n: raise ValueError((name, a, t.count(a)))
        t = t.replace(a, b)
    p.write_bytes(t.replace("\n", "\r\n").encode() if crlf else t.encode())
sub("GaAlignFast.h", [
 ("struct Totals {\n", """inline thread_local bool pure = false; // true while the verify reference runs: helpers use the upstream loops
inline const int mut = std::getenv("GA_MUT") ? std::atoi(std::getenv("GA_MUT")) : 0;
struct Fallback { std::atomic<uint64_t> done { 0 }, own { 0 }, prev { 0 }, extra { 0 }, edge { 0 }, off { 0 }, noneEdge { 0 }, noneState { 0 }; std::atomic<long long> maxAbs { 0 };
	~Fallback() { std::fprintf(stderr, "REVIEW mut=%d node_done=%llu fallback own=%llu prev=%llu extra=%llu edge=%llu offcost=%llu none_edge=%llu none_state=%llu max_score=%lld\\n", mut, (unsigned long long)done, (unsigned long long)own, (unsigned long long)prev, (unsigned long long)extra, (unsigned long long)edge, (unsigned long long)off, (unsigned long long)noneEdge, (unsigned long long)noneState, (long long)maxAbs); } };
inline Fallback fb;
struct FbLocal { uint64_t done = 0, own = 0, prev = 0, extra = 0, edge = 0, off = 0, noneEdge = 0, noneState = 0; long long m = 0;
	~FbLocal() { fb.done += done; fb.own += own; fb.prev += prev; fb.extra += extra; fb.edge += edge; fb.off += off; fb.noneEdge += noneEdge; fb.noneState += noneState; long long x = fb.maxAbs; while (m > x && !fb.maxAbs.compare_exchange_weak(x, m)) {} } };
inline thread_local FbLocal fbl;
struct Totals {
""", 1),
 ("	if (!ok) return false;\n", """	{
		gadp::State t; gadp::WS w;
		fbl.own += !toState(own, t); fbl.prev += !toState(previous, t); fbl.extra += !toWs(extra, w); fbl.off += !(cost > 0 && cost <= 400 && seqOffset < Big / 400);
		for (size_t e = 0; e < incoming.size(); e++) { fbl.edge += !toWs(incoming[e].incoming, w); fbl.noneEdge += edges[e].in.end == gadp::NoScore; if (edges[e].in.end != gadp::NoScore && edges[e].in.end > fbl.m) fbl.m = edges[e].in.end; }
		fbl.noneState += (own.exists && (state.start.end == gadp::NoScore || state.stop.end == gadp::NoScore)) || (previous.exists && in.previous.start.end == gadp::NoScore);
		fbl.done += ok;
	}
	if (!ok) return false;
	if (mut == 1) singleInBand = !singleInBand;
	if (mut == 2) for (auto& e : edges) e.skipFirst = 0;
	if (mut == 3) for (auto& e : edges) e.force = 0;
	if (mut == 4 && length > 1) length--;
	if (mut == 5) in.extra.end = gadp::NoScore;
	if (mut == 6) seqOffset += 64;
	if (mut == 7) state.exists = 0;
	if (mut == 8) in.previous.exists = 0;
	if (mut == 9) singleInBand = true;
	if (mut == 10) singleInBand = false;
	if (mut == 11 && edges.size() > 1) edges.pop_back();
""", 1),
 ("	result.minScore = r.minScore; result.minScoreNode = i;", "	if (mut == 12) own.HP[0] ^= 1ULL << 63;\n	if (mut == 13) own.minScore = r.minScore;\n	result.minScore = r.minScore; result.minScoreNode = i;", 1)])
sub("WordSlice.h", [
 ("if (gaalign::fast)\n", "if (gaalign::fast && !gaalign::pure)\n", 1),
 ("if (gaalign::fast && errorCost > 0", "if (gaalign::fast && !gaalign::pure && errorCost > 0", 1),
 ("if (gaalign::verify && errorCost > 0", "if (gaalign::verify && !gaalign::pure && errorCost > 0", 1)])
sub("GraphAlignerBitvectorBanded.h", [
 ("						const NodeCalculationResult w = BV::", "						gaalign::pure = true;\n						const NodeCalculationResult w = BV::", 1),
 ("						gaalign::counts.nodes++;\n", "						gaalign::pure = false;\n						gaalign::counts.nodes++;\n", 1)])
