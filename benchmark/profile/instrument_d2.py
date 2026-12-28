"""D0 instrumentation plus the D2 order experiment (D2Order.h) on a staged source tree. Usage: instrument_d2.py <src>"""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import instrument_d0 as d0
from instrument_a0 import after, before, instrument

INSERT = ("calculableQueue.insert(params.graph.ComponentNumber(neighbor), newEndMinScore, "
          "EdgeWithPriority { neighbor, newEndMinScore - previousMinScore, newEnd, false });\n")


def main(source):
    shutil.copy(Path(__file__).resolve().parent / "D0Profile.h", source / "D0Profile.h")
    shutil.copy(Path(__file__).resolve().parent / "D2Order.h", source / "D2Order.h")
    d0.banded(source / "GraphAlignerBitvectorBanded.h")
    d0.queue(source / "ComponentPriorityQueue.h")
    d0.words(source / "WordSlice.h")
    d0.driver(source / "GraphAligner.h")
    d0.aligner(source / "Aligner.cpp")
    instrument(source / "AlignmentGraph.h", [
        after("\tsize_t ComponentNumber(size_t digraphNodeId) const;\n",
              "\tbool D2InCycle(size_t digraphNodeId) const { return partOfStronglyConnectedComponent[digraphToIntermediate(digraphNodeId)]; }\n"),
    ])
    instrument(source / "ComponentPriorityQueue.h", [
        after('#include "D0Profile.h"\n', '#include "D2Order.h"\n'),
        ("component(component), score(score), index(index) {}",
         "component(component), score(score), index(index), key(D2::tie == 1 ? -(int64_t)++D2::sequence : D2::tie == 2 ? (int64_t)++D2::sequence : "
         "D2::tie == 3 ? (int64_t)index : D2::tie == 4 ? -(int64_t)index : 0) {}"),
        after("\t\tsize_t index;\n", "\t\tint64_t key;\n"),
        ("(component == other.component && score > other.score); }",
         "(component == other.component && (score > other.score || (score == other.score && key > other.key))); }"),
    ])
    instrument(source / "GraphAlignerBitvectorBanded.h", [
        after("\t\tD0::Job d0(seedHits.size(), sequence.size(), numSlices);\n", "\t\tD2::t = {};\n"),
        after("\t\td0.tableDone();\n",
              '\t\tD0::record("d2", D0::read ? *D0::read : std::string("?"), D0::cluster, D0::direction, D2::t.waves, D2::t.maxWaves, D2::t.regions, '
              "D2::t.largestRegion, D2::t.sccVisits, D2::t.tableHash, D2::t.orderHash, D2::t.positionHash, D2::t.nodeSetHash);\n"),
        before("\t\twhile (calculableQueue.size() > 0)\n",
               "\t\tstd::vector<std::pair<ScoreType, EdgeWithPriority>> d2Deferred;\n\t\tScoreType d2WaveMin = currentMinScoreAtEndRow;\n"
               "\t\tuint64_t d2Waves = 1;\n\t\tD2::Regions d2Regions;\n"),
        after("\t\t\tconst uint64_t d0Node = __rdtsc();\n", "\t\t\td2Regions.find(i);\n\t\t\tD2::t.sccVisits += params.graph.D2InCycle(i);\n"),
        ("\t\t\t\tif (newEndMinScore <= currentMinScoreAtEndRow + bandwidth)\n",
         "\t\t\t\tif (D2::wave == 2 || newEndMinScore <= (D2::wave == 1 ? d2WaveMin : currentMinScoreAtEndRow) + bandwidth)\n"),
        ("\t" * 7 + INSERT,
         "\t" * 7 + "if (D2::wave) d2Deferred.emplace_back(newEndMinScore, EdgeWithPriority { neighbor, newEndMinScore - previousMinScore, newEnd, false });\n"
         + "\t" * 7 + "else { d2Regions.join(i, neighbor); " + INSERT.rstrip("\n") + " }\n"),
        before("\t\t\tif (result.cellsProcessed > params.maxCellsPerSlice) break;\n",
               "\t\t\tif (D2::wave && calculableQueue.size() == 0 && calculableQueue.IsComponentPriorityQueue())\n\t\t\t{\n"
               "\t\t\t\tfor (const auto& d2Edge : d2Deferred)\n\t\t\t\t{\n"
               "\t\t\t\t\tif (D2::wave == 2 && d2Edge.first > currentMinScoreAtEndRow + bandwidth) continue;\n"
               "\t\t\t\t\tcalculableQueue.insert(params.graph.ComponentNumber(d2Edge.second.target), d2Edge.first, d2Edge.second);\n\t\t\t\t}\n"
               "\t\t\t\td2Deferred.clear();\n\t\t\t\td2WaveMin = currentMinScoreAtEndRow;\n\t\t\t\td2Waves += calculableQueue.size() > 0;\n\t\t\t}\n"),
        before("\t\tcalculableQueue.clear();\n\n\t\treturn result;\n",
               "\t\t{\n\t\t\tconst uint64_t d2Slice = D2::mix(1, j);\n"
               "\t\t\tfor (const auto& node : currentSlice)\n\t\t\t{\n"
               "\t\t\t\tuint64_t h = D2::mix(d2Slice, node.first);\n\t\t\t\tD2::t.nodeSetHash += h;\n\t\t\t\tD2::t.orderHash = D2::mix(D2::t.orderHash, h);\n"
               "\t\t\t\tconst auto& s = node.second;\n"
               "\t\t\t\tfor (uint64_t v : { (uint64_t)s.startSlice.VP, (uint64_t)s.startSlice.VN, (uint64_t)s.startSlice.scoreEnd, (uint64_t)s.endSlice.VP, "
               "(uint64_t)s.endSlice.VN, (uint64_t)s.endSlice.scoreEnd, (uint64_t)s.HP[0], (uint64_t)s.HN[0], (uint64_t)s.minScore }) h = D2::mix(h, v);\n"
               "\t\t\t\tif (storeNodeExactEndposScores) h = D2::mix(h, (uint64_t)nodeMaxExactEndposScore[node.first]);\n"
               "\t\t\t\tD2::t.tableHash += h;\n\t\t\t}\n"
               "\t\t\tfor (uint64_t v : { (uint64_t)result.minScore, (uint64_t)result.maxExactEndposScore }) D2::t.tableHash += D2::mix(d2Slice, v);\n"
               "\t\t\tfor (uint64_t v : { (uint64_t)result.minScoreNode, (uint64_t)result.minScoreNodeOffset, (uint64_t)result.maxExactEndposNode }) D2::t.positionHash = D2::mix(D2::t.positionHash, D2::mix(d2Slice, v));\n"
               "\t\t\tD2::t.waves += d2Waves;\n\t\t\tD2::t.maxWaves = std::max(D2::t.maxWaves, d2Waves);\n"
               "\t\t\tstd::unordered_map<uint64_t, uint64_t> d2Sizes;\n\t\t\tuint64_t d2Largest = 0;\n"
               "\t\t\tif (!D2::wave) for (const auto& node : currentSlice) d2Largest = std::max(d2Largest, ++d2Sizes[d2Regions.find(node.first)]);\n"
               "\t\t\tD2::t.regions += d2Sizes.size();\n\t\t\tD2::t.largestRegion += d2Largest;\n\t\t}\n"),
    ])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
