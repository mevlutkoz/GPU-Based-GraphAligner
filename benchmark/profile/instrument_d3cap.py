"""Record real node calculations (input, stored state, upstream result) for gpu/test/dpnode. Usage: instrument_d3cap.py <src>
Environment: GA_CAP_FILE=<path>, GA_CAP_EVERY=<n>: every n-th calculation of each thread (non-ambiguous nodes only)."""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from instrument_a0 import after, before, instrument

BEFORE = r'''			static const char* capPath = std::getenv("GA_CAP_FILE");
			static const uint64_t capEvery = std::getenv("GA_CAP_EVERY") ? std::strtoull(std::getenv("GA_CAP_EVERY"), nullptr, 10) : 997;
			static thread_local uint64_t capCount = 0;
			const bool capture = capPath && i < params.graph.FirstAmbiguous() && ++capCount % capEvery == 0;
			gadp::Input capIn {};
			gadp::State capOwn {};
			std::vector<gadp::Edge> capEdges;
			const auto capWs = [](const WordSlice& s) { return gadp::WS { s.VP, s.VN, s.scoreEnd == std::numeric_limits<ScoreType>::max() ? gadp::NoScore : gadp::checked(s.scoreEnd) }; };
			const auto capState = [&](const auto& n) { return gadp::State { capWs(n.startSlice), capWs(n.endSlice), n.HP[0], n.HN[0], n.exists }; };
			if (capture)
			{
				const auto chunks = params.graph.NodeChunks(i);
				capIn.bases[0] = chunks[0]; capIn.bases[1] = chunks[1];
				for (int b = 0; b < 4; b++) capIn.eq[b] = EqV.getEqI((size_t)b);
				capOwn = capIn.own = capState(thisNode);
				capIn.previous = capState(previousThisNode);
				capIn.extra = capWs(extraSlice);
				capIn.seqOffset = gadp::checked(j);
				capIn.errorCost = gadp::checked(params.XscoreErrorCost);
				capIn.length = params.graph.NodeLength(i);
				const auto& in = params.graph.InNeighbors(i);
				capIn.singleInBand = in.size() == 1 && previousBand[in[0]];
				capIn.edges = extras->size();
				for (const auto& e : *extras) capEdges.push_back({ capWs(e.incoming), e.skipFirst, e.forceCalculation });
			}
'''
AFTER = r'''			if (capture)
			{
				capOwn = capState(thisNode);
				const gadp::Result r { gadp::checked(nodeCalc.minScore), (int32_t)nodeCalc.minScoreNodeOffset, gadp::checked(nodeCalc.maxExactEndposScore), (int32_t)nodeCalc.cellsProcessed };
				static std::mutex capMutex;
				std::lock_guard<std::mutex> lock(capMutex);
				static std::ofstream capOut(capPath, std::ios::binary);
				capOut.write((const char*)&capIn, sizeof capIn);
				capOut.write((const char*)capEdges.data(), capEdges.size() * sizeof(gadp::Edge));
				capOut.write((const char*)&capOwn, sizeof capOwn);
				capOut.write((const char*)&r, sizeof r);
				capOut.flush();
				if (!capOut) std::abort();
			}
'''


def main(source):
    shutil.copy(Path(__file__).resolve().parent.parent / "gpu/src/GaDpNode.h", source / "GaDpNode.h")
    path = source / "GraphAlignerBitvectorBanded.h"
    instrument(path, [
        before("template <typename LengthType, typename ScoreType, typename Word>\nclass GraphAlignerBitvectorBanded",
               '#include <cstdlib>\n#include <fstream>\n#include <mutex>\n#include "GaDpNode.h"\nnamespace gadp { inline int32_t checked(long long v) { if (v >= INT32_MAX || v <= INT32_MIN) std::abort(); return (int32_t)v; } }\n'),
        before("\t\t\tNodeCalculationResult nodeCalc;\n", BEFORE),
        before("\t\t\tcalculableQueue.pop();\n\t\t\tif (!calculableQueue.IsComponentPriorityQueue())\n", AFTER),
    ])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
