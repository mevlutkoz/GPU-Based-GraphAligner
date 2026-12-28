"""D2 part 2 on a staged source tree: speculative waves next to the unchanged upstream loop (cluster-5 forward jobs).

Before the upstream loop of a slice, waves compute every reachable node from all inputs known so far and store
hash(inputs) -> hash(result). The upstream loop then runs unchanged; for each node calculation it is counted whether the
same inputs were already computed, and whether the stored result equals the real one (spec_wrong must stay 0).
Environment: GA_D2_SPEC=1, GA_D2_SLACK=<extra band for the speculative cut>. Usage: instrument_d2spec.py <src>
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instrument_d2
from instrument_a0 import after, before, instrument

SPECULATE = r'''
		using D2Item = typename NodeSlice<LengthType, ScoreType, Word, HasVectorMap>::NodeSliceMapItem;
		const auto d2Edge = [](const EdgeWithPriority& e) {
			uint64_t h = D2::mix(D2::mix(D2::mix(7, e.incoming.VP), e.incoming.VN), (uint64_t)e.incoming.scoreEnd);
			return D2::mix(h, (uint64_t)e.skipFirst * 2 + e.forceCalculation);
		};
		const auto d2State = [](uint64_t h, const D2Item& s) {
			for (uint64_t v : { (uint64_t)s.startSlice.VP, (uint64_t)s.startSlice.VN, (uint64_t)s.startSlice.scoreEnd, (uint64_t)s.endSlice.VP,
			                    (uint64_t)s.endSlice.VN, (uint64_t)s.endSlice.scoreEnd, (uint64_t)s.HP[0], (uint64_t)s.HN[0] }) h = D2::mix(h, v);
			return h;
		};
		// ordered: inputs in arrival order; otherwise as a multiset
		const auto d2Key = [&](size_t node, const D2Item& state, const std::vector<EdgeWithPriority>& edges, bool ordered) {
			uint64_t h = D2::mix(11, node), sum = 0;
			h = state.exists ? d2State(D2::mix(h, 1), state) : D2::mix(h, 0);
			for (const auto& e : edges) { if (ordered) h = D2::mix(h, d2Edge(e)); else sum += d2Edge(e); }
			return D2::mix(D2::mix(h, sum), edges.size());
		};
		const auto d2Result = [&](const D2Item& state, const NodeCalculationResult& r) {
			uint64_t h = d2State(13, state);
			for (uint64_t v : { (uint64_t)r.minScore, (uint64_t)r.minScoreNode, (uint64_t)r.minScoreNodeOffset, (uint64_t)r.maxExactEndposScore,
			                    (uint64_t)r.maxExactEndposNode }) h = D2::mix(h, v);
			return h;
		};
		std::unordered_map<uint64_t, uint64_t> d2Ordered, d2Multiset;
		const bool d2Spec = D2::spec && D0::direction == 0 && D0::cluster == 4 && calculableQueue.IsComponentPriorityQueue();
		if (d2Spec)
		{
			struct Node { D2Item state; std::vector<EdgeWithPriority> initial; std::vector<std::pair<size_t, EdgeWithPriority>> in; bool done = false; bool queued = false; };
			std::unordered_map<size_t, Node> nodes;
			std::vector<size_t> frontier;
			calculableQueue.d2ForEach([&](size_t target, const std::vector<EdgeWithPriority>& edges) { nodes[target].initial = edges; frontier.push_back(target); });
			ScoreType best = currentMinScoreAtEndRowD2;
			const WordSlice none { WordConfiguration<Word>::AllZeros, WordConfiguration<Word>::AllZeros, std::numeric_limits<ScoreType>::max() };
			uint64_t waves = 0;
			while (!frontier.empty())
			{
				if (++waves > 200) { ++D2::s.capped; break; }
				D2::s.maxWidth = std::max<uint64_t>(D2::s.maxWidth, frontier.size());
				std::vector<std::tuple<ScoreType, size_t, EdgeWithPriority>> out;
				for (size_t i : frontier)
				{
					Node& n = nodes[i];
					n.queued = false;
					std::vector<EdgeWithPriority> edges = n.initial;
					for (const auto& e : n.in) edges.push_back(e.second);
					const auto oldEnd = n.state.endSlice;
					n.state = D2Item {};
					WordSlice extra = hasSeedStart[i] ? seedstartSlice : none;
					if (hasSeedStart[i]) { n.state.startSlice = seedstartSlice; n.state.endSlice = seedstartSlice; n.state.exists = true; }
					D2Item previousItem;
					if (previousBand[i]) previousItem = previousSlice.node(i);
					else { previousItem.HP[0] = WordConfiguration<Word>::AllOnes; previousItem.HN[0] = WordConfiguration<Word>::AllZeros; previousItem.exists = false; }
					const uint64_t ordered = d2Key(i, n.state, edges, true), multiset = d2Key(i, n.state, edges, false);
					NodeCalculationResult r = i < params.graph.FirstAmbiguous()
						? BV::calculateNodeClipPrecise(params, i, n.state, EqV, previousItem, edges, previousBand, params.graph.NodeChunks(i), extra, j)
						: BV::calculateNodeClipPrecise(params, i, n.state, EqV, previousItem, edges, previousBand, params.graph.AmbiguousNodeChunks(i), extra, j);
					d2Ordered[ordered] = d2Multiset[multiset] = d2Result(n.state, r);
					++D2::s.calcs;
					D2::s.cells += r.cellsProcessed;
					best = std::min(best, r.minScore);
					const auto end = n.state.endSlice;
					if (n.done && end.VP == oldEnd.VP && end.VN == oldEnd.VN && end.scoreEnd == oldEnd.scoreEnd) continue;
					n.done = true;
					const ScoreType score = end.getMinScore();
					for (auto neighbor : params.graph.OutNeighbors(i)) out.emplace_back(score, i, EdgeWithPriority { neighbor, 0, end, false });
				}
				frontier.clear();
				for (const auto& [score, source, edge] : out)
				{
					if (score > best + bandwidth + D2::slack) continue;
					Node& n = nodes[edge.target];
					bool replaced = false;
					for (auto& e : n.in) if (e.first == source) { e.second.incoming = edge.incoming; replaced = true; }
					if (!replaced) n.in.emplace_back(source, edge);
					if (!n.queued) { n.queued = true; frontier.push_back(edge.target); }
				}
			}
			D2::s.waves += waves;
			D2::s.maxWaves = std::max(D2::s.maxWaves, waves);
			++D2::s.slices;
		}
'''


def main(source):
    instrument_d2.main(source)
    instrument(source / "D2Order.h", [
        before("inline thread_local uint64_t sequence = 0;\n",
               'inline const int spec = env("GA_D2_SPEC");\ninline const int slack = env("GA_D2_SLACK");\n'
               "struct Spec { uint64_t slices = 0, waves = 0, maxWaves = 0, maxWidth = 0, capped = 0, calcs = 0, cells = 0, visits = 0, visitCells = 0, "
               "hitOrdered = 0, hitMultiset = 0, hitCells = 0, wrong = 0; };\ninline thread_local Spec s;\n"),
    ])
    instrument(source / "ComponentPriorityQueue.h", [
        before("\tbool valid() const\n",
               "\ttemplate <typename F>\n\tvoid d2ForEach(F f) const { for (const auto& pair : extras) if (pair.second.size() > 0) f(pair.first, pair.second); }\n"),
    ])
    instrument(source / "ArrayPriorityQueue.h", [
        before("\tsize_t extraSize(size_t index) const\n", "\ttemplate <typename F>\n\tvoid d2ForEach(F) const {}\n"),
    ])
    instrument(source / "GraphAlignerBitvectorBanded.h", [
        after("\t\tD2::t = {};\n", "\t\tD2::s = {};\n"),
        after("D2::t.largestRegion, D2::t.sccVisits, D2::t.tableHash, D2::t.orderHash, D2::t.positionHash, D2::t.nodeSetHash);\n",
              '\t\tif (D2::spec && D0::direction == 0 && D0::cluster == 4) D0::record("spec", *D0::read, D2::s.slices, D2::s.waves, D2::s.maxWaves, D2::s.maxWidth, '
              "D2::s.capped, D2::s.calcs, D2::s.cells, D2::s.visits, D2::s.visitCells, D2::s.hitOrdered, D2::s.hitMultiset, D2::s.hitCells, D2::s.wrong);\n"),
        before("\t\tstd::vector<std::pair<ScoreType, EdgeWithPriority>> d2Deferred;\n",
               SPECULATE.replace("currentMinScoreAtEndRowD2", "currentMinScoreAtEndRow")),
        before("\t\t\tconst uint64_t d0Node = __rdtsc();\n",
               "\t\t\tuint64_t d2K1 = 0, d2K2 = 0;\n\t\t\tif (d2Spec) { d2K1 = d2Key(i, thisNode, *extras, true); d2K2 = d2Key(i, thisNode, *extras, false); }\n"),
        before("\t\t\tcalculableQueue.pop();\n\t\t\tif (!calculableQueue.IsComponentPriorityQueue())\n",
               "\t\t\tif (d2Spec)\n\t\t\t{\n\t\t\t\tconst uint64_t real = d2Result(thisNode, nodeCalc);\n\t\t\t\t++D2::s.visits;\n\t\t\t\tD2::s.visitCells += nodeCalc.cellsProcessed;\n"
               "\t\t\t\tauto a = d2Ordered.find(d2K1);\n\t\t\t\tauto b = d2Multiset.find(d2K2);\n"
               "\t\t\t\tif (a != d2Ordered.end()) { ++D2::s.hitOrdered; D2::s.wrong += a->second != real; }\n"
               "\t\t\t\tif (b != d2Multiset.end()) { ++D2::s.hitMultiset; D2::s.hitCells += nodeCalc.cellsProcessed; D2::s.wrong += b->second != real; }\n\t\t\t}\n"),
    ])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
