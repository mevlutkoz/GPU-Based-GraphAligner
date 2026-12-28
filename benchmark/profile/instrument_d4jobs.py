"""Dump the graph and sampled cluster-5 forward jobs (inputs and the complete upstream table) for gpu/test/dpslice. Usage: instrument_d4jobs.py <src>
Environment: GA_JOB_DIR=<dir>, GA_JOB_EVERY=<n>: jobs whose running number is a multiple of n."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import shutil
import instrument_d0 as d0
from instrument_a0 import before, instrument

HELPERS = r'''
#include <atomic>
#include <cstdlib>
#include <fstream>
#include <mutex>
#include "GaDpSlice.h"
namespace d4 {
inline int32_t score(long long v)
{
	if (v > (1LL << 62)) return (int32_t)(INT32_MAX - (INT64_MAX - v));
	if (v < -(1LL << 62)) return (int32_t)(INT32_MIN + (v - INT64_MIN));
	if (v >= 1LL << 30 || v <= -(1LL << 30)) std::abort();
	return (int32_t)v;
}
inline uint32_t node(size_t v) { if (v == SIZE_MAX) return gadp::None; if (v >= gadp::None) std::abort(); return (uint32_t)v; }
template <class T> void put(std::ofstream& o, const std::vector<T>& v) { const uint64_t n = v.size(); o.write((const char*)&n, 8); o.write((const char*)v.data(), n * sizeof(T)); if (!o) std::abort(); }
template <class T> void put(std::ofstream& o, const T& v) { o.write((const char*)&v, sizeof(T)); if (!o) std::abort(); }
template <class W> gadp::WS ws(const W& s) { return { s.VP, s.VN, score(s.scoreEnd) }; }
struct SliceHeader { uint64_t eq[4]; gadp::WS seed; int32_t minScore; uint32_t minNode, minOffset; int32_t maxX; uint32_t maxXNode, nodes, seeds, seedstarts; uint64_t columns; };
template <class G> void graph(const G& g)
{
	static std::once_flag once;
	std::call_once(once, [&] {
		const size_t n = g.NodeSize();
		std::vector<uint64_t> bases(2 * n); std::vector<uint32_t> component(n), onlyIn(n), first(n + 1), out; std::vector<uint8_t> length(n);
		for (size_t i = 0; i < n; i++)
		{
			if (i < g.FirstAmbiguous()) { const auto c = g.NodeChunks(i); bases[2 * i] = c[0]; bases[2 * i + 1] = c[1]; }
			component[i] = node(g.ComponentNumber(i));
			const auto in = g.InNeighbors(i);
			onlyIn[i] = in.size() == 1 ? node(in[0]) : gadp::None;
			first[i] = out.size();
			for (auto o : g.OutNeighbors(i)) out.push_back(node(o));
			const size_t l = g.NodeLength(i);
			if (l == 0 || l > 64 || (g.Linearizable(i) && in.size() != 1) || out.size() >= gadp::None) std::abort();
			length[i] = l | (g.Linearizable(i) ? 128 : 0);
		}
		first[n] = out.size();
		std::ofstream o(std::string(std::getenv("GA_JOB_DIR")) + "/graph.bin", std::ios::binary);
		put(o, bases); put(o, component); put(o, onlyIn); put(o, first); put(o, out); put(o, length); put(o, (uint64_t)g.FirstAmbiguous());
		std::vector<uint64_t> ambiguous;
		for (size_t i = g.FirstAmbiguous(); i < n; i++) { const auto c = g.AmbiguousNodeChunks(i); for (uint64_t v : { c.A, c.C, c.G, c.T }) ambiguous.push_back(v); }
		put(o, ambiguous);
	});
}
}
'''

DUMP = r'''		{
			static const uint64_t every = std::getenv("GA_JOB_DIR") ? std::strtoull(std::getenv("GA_JOB_EVERY"), nullptr, 10) : 0;
			static std::atomic<uint64_t> number { 0 };
			if (every && D0::cluster == 4 && D0::direction == 0)
			{
				const uint64_t id = ++number;
				if (id % every == 0)
				{
					if (!forbiddenNodes.empty()) std::abort();
					d4::graph(params.graph);
					std::ofstream o(std::string(std::getenv("GA_JOB_DIR")) + "/job" + std::to_string(id) + ".bin", std::ios::binary);
					d4::put(o, (uint32_t)numSlices); d4::put(o, d4::score(params.XscoreErrorCost)); d4::put(o, d4::score(params.Xdropcutoff)); d4::put(o, (int32_t)params.alignmentBandwidth);
					size_t at = 0;
					for (size_t s = 0; s < numSlices; s++)
					{
						const auto& t = result.slices[s + 1];
						const auto eq = BV::getEqVector(sequence, s * 64);
						std::vector<uint32_t> seeds, nodes;
						while (at < seedHits.size() && seedHits[at].seqPos / 64 == s) seeds.push_back(d4::node(seedHits[at++].alignmentGraphNodeId));
						d4::SliceHeader h {};
						for (size_t b = 0; b < 4; b++) h.eq[b] = eq.getEqI(b);
						h.seed = d4::ws(BV::getSeedSlice(s * 64, sequence.size(), params));
						h.minScore = d4::score(t.minScore); h.minNode = d4::node(t.minScoreNode); h.minOffset = d4::node(t.minScoreNodeOffset);
						h.maxX = d4::score(t.maxExactEndposScore); h.maxXNode = t.maxExactEndposNode == std::numeric_limits<LengthType>::min() ? 0 : d4::node(t.maxExactEndposNode);
						h.nodes = t.scores.size(); h.seeds = seeds.size(); h.seedstarts = t.seedstartNodes.size(); h.columns = t.cellsProcessed;
						d4::put(o, h);
						d4::put(o, seeds);
						std::vector<gadp::Record> records;
						for (auto n : t.scores)
						{
							nodes.push_back(d4::node(n.first));
							const auto& r = n.second;
							records.push_back({ { d4::ws(r.startSlice), d4::ws(r.endSlice), r.HP[0], r.HN[0], r.exists }, d4::score(r.minScore), d4::score(t.nodeMaxExactEndposScore.at(n.first)) });
						}
						d4::put(o, nodes); d4::put(o, records);
					}
				}
			}
		}
'''


def main(source):
    here = Path(__file__).resolve().parent
    shutil.copy(here / "D0Profile.h", source / "D0Profile.h")
    for name in ("GaDpNode.h", "GaDpQueue.h", "GaDpSlice.h"):
        shutil.copy(here.parent / "gpu/src" / name, source / name)
    d0.banded(source / "GraphAlignerBitvectorBanded.h")
    d0.queue(source / "ComponentPriorityQueue.h")
    d0.words(source / "WordSlice.h")
    d0.driver(source / "GraphAligner.h")
    d0.aligner(source / "Aligner.cpp")
    instrument(source / "GraphAlignerBitvectorBanded.h", [
        before("template <typename LengthType, typename ScoreType, typename Word>\nclass GraphAlignerBitvectorBanded", HELPERS),
        before("\t\tassert(result.slices.size() == numSlices + 1);\n", DUMP),
    ])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
