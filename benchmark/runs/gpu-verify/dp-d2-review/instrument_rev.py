"""Reviewer's build: author's D2spec instrumentation + mutations (GA_REV_MUT), purity replay (GA_REV_PURE), stored-result reuse
(GA_REV_USE), independently written wave loop (GA_REV_WAVE), revisit / order-dependent cut counters."""
import sys
from pathlib import Path
B = Path("/home/ubuntu/Masaüstü/moolut/benchmark/profile")
sys.path.insert(0, str(B))
import instrument_d2spec as spec
from instrument_a0 import after, before, instrument

def main(src):
    # one deliberate failure injected in the key/result/inputs, chosen at run time
    s = spec.SPECULATE
    def rep(a, b):
        nonlocal s
        assert s.count(a) == 1, a
        s = s.replace(a, b)
    rep("uint64_t h = D2::mix(D2::mix(D2::mix(7, e.incoming.VP), e.incoming.VN), (uint64_t)e.incoming.scoreEnd);",
        "uint64_t h = D2::mix(D2::mix(D2::mix(7, REV::mut == 1 ? 0 : e.incoming.VP), REV::mut == 1 ? 0 : e.incoming.VN), REV::mut == 2 ? 0 : (uint64_t)e.incoming.scoreEnd);")
    rep("return D2::mix(h, (uint64_t)e.skipFirst * 2 + e.forceCalculation);", "return D2::mix(h, REV::mut == 3 ? 0 : (uint64_t)e.skipFirst * 2 + e.forceCalculation);")
    rep("h = state.exists ? d2State(D2::mix(h, 1), state) : D2::mix(h, 0);", "if (REV::mut != 4) h = state.exists ? d2State(D2::mix(h, 1), state) : D2::mix(h, 0);")
    rep("\t\t\t\t\tconst uint64_t ordered = d2Key(", "\t\t\t\t\tif (REV::mut == 5) { previousItem = D2Item {}; previousItem.HP[0] = WordConfiguration<Word>::AllOnes; }\n"
        "\t\t\t\t\tif (REV::mut == 6) extra = none;\n\t\t\t\t\tconst uint64_t ordered = d2Key(")
    rep("\t\t\t\t\t++D2::s.calcs;\n", "\t\t\t\t\t++D2::s.calcs;\n\t\t\t\t\tif (REV::use) revStore[ordered] = { n.state, r };\n"
        "\t\t\t\t\tif (REV::mut == 7 && D2::s.calcs % 1000 == 0) d2Ordered[ordered] ^= 1;\n")
    rep("std::unordered_map<uint64_t, uint64_t> d2Ordered, d2Multiset;", "std::unordered_map<uint64_t, uint64_t> d2Ordered, d2Multiset;\n\t\tstd::unordered_map<uint64_t, std::pair<D2Item, NodeCalculationResult>> revStore;")
    spec.SPECULATE = s
    spec.main(src)
    instrument(src / "D2Order.h", [before("inline thread_local uint64_t sequence = 0;\n", "}\n"
        "namespace REV {\ninline const int mut = D2::env(\"GA_REV_MUT\"), pure = D2::env(\"GA_REV_PURE\"), use = D2::env(\"GA_REV_USE\"), wave = D2::env(\"GA_REV_WAVE\");\n"
        "struct C { uint64_t first = 0, revisit = 0, hitFirst = 0, hitRevisit = 0, revisitCells = 0, pureChecked = 0, pureWrong = 0, used = 0, slices = 0, nonempty = 0, orderCutSlices = 0, orderCuts = 0, revisitSlices = 0, cleanSlices = 0, cleanVisits = 0; };\n"
        "inline thread_local C c;\n}\nnamespace D2 {\n")])
    f = src / "GraphAlignerBitvectorBanded.h"
    instrument(f, [
        after("\t\tD2::s = {};\n", "\t\tREV::c = {};\n"),
        before("\t\td0.finish(results.size());\n" if False else "\t\tif (D2::spec && D0::direction == 0 && D0::cluster == 4) D0::record(\"spec\"",
               "\t\t{ const auto& c = REV::c; D0::record(\"rev\", D0::read ? *D0::read : std::string(\"?\"), D0::cluster, D0::direction, c.first, c.revisit, c.hitFirst, c.hitRevisit, c.revisitCells, c.pureChecked, c.pureWrong, c.used, c.slices, c.nonempty, c.orderCutSlices, c.orderCuts, c.revisitSlices, c.cleanSlices, c.cleanVisits); }\n"),
        # independent wave loop: runs instead of the upstream loop
        before("\t\twhile (calculableQueue.size() > 0)\n", r'''
		std::vector<ScoreType> revPassed; uint64_t revRe = 0, revVisits = 0;
		if (REV::wave && calculableQueue.IsComponentPriorityQueue())
		{
			std::map<size_t, std::vector<EdgeWithPriority>> work;
			calculableQueue.d2ForEach([&](size_t target, const std::vector<EdgeWithPriority>& edges) { work[target] = edges; });
			calculableQueue.clear();
			while (!work.empty())
			{
				std::vector<std::tuple<ScoreType, size_t, WordSlice>> ends;
				for (auto it = work.rbegin(); it != work.rend(); ++it) // descending node order, unlike the reviewed implementation
				{
					const size_t i = it->first;
					const bool fresh = !currentBand[i];
					if (fresh)
					{
						currentSlice.addNode(i); currentBand[i] = true;
						if (hasSeedStart[i])
						{
							currentSlice.addNodeToMap(i); currentSlice.setMinScore(i, seedstartSlice.scoreEnd);
							auto& n = currentSlice.node(i); n.startSlice = seedstartSlice; n.endSlice = seedstartSlice; n.exists = true;
						}
					}
					auto& n = currentSlice.node(i);
					WordSlice old = n.exists ? n.endSlice : WordSlice { 0, 0, std::numeric_limits<ScoreType>::max() };
					const WordSlice extra = hasSeedStart[i] ? seedstartSlice : fakeSlice;
					if (hasSeedStart[i]) old = old.mergeWith(extra);
					D2Item prev; prev.exists = false; prev.HP[0] = WordConfiguration<Word>::AllOnes;
					if (previousBand[i]) prev = previousSlice.node(i);
					NodeCalculationResult r = i < params.graph.FirstAmbiguous()
						? BV::calculateNodeClipPrecise(params, i, n, EqV, prev, it->second, previousBand, params.graph.NodeChunks(i), extra, j)
						: BV::calculateNodeClipPrecise(params, i, n, EqV, prev, it->second, previousBand, params.graph.AmbiguousNodeChunks(i), extra, j);
					if (storeNodeExactEndposScores) { auto f = nodeMaxExactEndposScore.find(i); if (f == nodeMaxExactEndposScore.end()) nodeMaxExactEndposScore[i] = std::max<ScoreType>(0, r.maxExactEndposScore); else f->second = std::max(f->second, r.maxExactEndposScore); }
					currentSlice.setMinScoreIfSmaller(i, r.minScore);
					if (r.minScore < result.minScore) { result.minScore = r.minScore; result.minScoreNode = i; result.minScoreNodeOffset = r.minScoreNodeOffset; }
					if (r.maxExactEndposScore > result.maxExactEndposScore) { result.maxExactEndposScore = r.maxExactEndposScore; result.maxExactEndposNode = r.maxExactEndposNode; }
					result.cellsProcessed += r.cellsProcessed;
					const WordSlice now = n.endSlice;
					if (fresh || now.scoreEnd != old.scoreEnd || now.VP != old.VP || now.VN != old.VN) ends.emplace_back(fresh ? now.getMinScore() : now.changedMinScore(old), i, now);
				}
				work.clear();
				for (const auto& [score, i, now] : ends)
					if (score <= result.minScore + bandwidth)
						for (auto neighbor : params.graph.OutNeighbors(i)) work[neighbor].push_back(EdgeWithPriority { neighbor, 0, now, false });
			}
			currentMinScoreAtEndRow = result.minScore;
		}
'''),
        # purity: rebuild inputs from the hashed fields only, garbage elsewhere, reversed edge order; compare with the real result
        before("\t\t\tuint64_t d2K1 = 0, d2K2 = 0;\n", "\t\t\tconst bool revRevisit = !firstCalc; const D2Item revOld = thisNode; std::vector<EdgeWithPriority> revEdges; if (REV::pure) revEdges = *extras;\n"),
        before("\t\t\tcalculableQueue.pop();\n\t\t\tif (!calculableQueue.IsComponentPriorityQueue())\n", r'''
			if (calculableQueue.IsComponentPriorityQueue())
			{
				++revVisits;
				if (revRevisit) { ++REV::c.revisit; ++revRe; REV::c.revisitCells += nodeCalc.cellsProcessed; } else ++REV::c.first;
				if (d2Spec && d2Ordered.count(d2K1)) ++(revRevisit ? REV::c.hitRevisit : REV::c.hitFirst);
				if (REV::pure)
				{
					D2Item s; s.exists = revOld.exists; s.minScore = -12345; s.startSlice = { 5, 0, 777 }; s.endSlice = { 0, 9, -777 }; s.HP[0] = 0xdeadbeef; s.HN[0] = 0xbeef0000;
					if (revOld.exists) { s.startSlice = revOld.startSlice; s.endSlice = revOld.endSlice; s.HP[0] = revOld.HP[0]; s.HN[0] = revOld.HN[0]; }
					std::vector<EdgeWithPriority> edges;
					for (auto it = revEdges.rbegin(); it != revEdges.rend(); ++it) { edges.push_back(EdgeWithPriority { i, -999, it->incoming, it->skipFirst, 4242 }); edges.back().forceCalculation = it->forceCalculation; }
					NodeCalculationResult r = i < params.graph.FirstAmbiguous()
						? BV::calculateNodeClipPrecise(params, i, s, EqV, previousThisNode, edges, previousBand, params.graph.NodeChunks(i), extraSlice, j)
						: BV::calculateNodeClipPrecise(params, i, s, EqV, previousThisNode, edges, previousBand, params.graph.AmbiguousNodeChunks(i), extraSlice, j);
					++REV::c.pureChecked;
					REV::c.pureWrong += d2Result(s, r) != d2Result(thisNode, nodeCalc) || r.cellsProcessed != nodeCalc.cellsProcessed;
				}
			}
'''),
        before("\t\t\t\t\tfor (auto neighbor : params.graph.OutNeighbors(i))\n\t\t\t\t\t{\n\t\t\t\t\t\tif (!allowedBigraphNodesThisSlice", "\t\t\t\t\trevPassed.push_back(newEndMinScore);\n"),
        before("\t\tcalculableQueue.clear();\n\n\t\treturn result;\n", r'''
		{
			uint64_t cuts = 0;
			for (auto v : revPassed) cuts += v > currentMinScoreAtEndRow + bandwidth;
			auto& c = REV::c;
			++c.slices; c.nonempty += revVisits > 0; c.orderCuts += cuts; c.orderCutSlices += cuts > 0; c.revisitSlices += revRe > 0;
			if (revVisits > 0 && !cuts && !revRe) { ++c.cleanSlices; c.cleanVisits += revVisits; }
		}
'''),
    ])
    # reuse stored results in the ordered loop
    text = f.read_text()
    call = "\t\t\tif (i < params.graph.FirstAmbiguous())\n"
    assert text.count(call) == 1
    text = text.replace(call, "\t\t\tauto revHit = REV::use && d2Spec ? revStore.find(d2K1) : revStore.end();\n\t\t\tif (revHit != revStore.end())\n\t\t\t{\n"
        "\t\t\t\tconst auto keep = thisNode.minScore; thisNode = revHit->second.first; thisNode.minScore = keep; nodeCalc = revHit->second.second; ++REV::c.used;\n\t\t\t}\n\t\t\telse if (i < params.graph.FirstAmbiguous())\n")
    text = text.replace('#include "D0Profile.h"\n', '#include "D0Profile.h"\n#include <map>\n#include <tuple>\n', 1)
    f.write_text(text)

main(Path(sys.argv[1]))
