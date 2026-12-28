"""TSC split of one node visit in the banded loop (cluster-5 forward jobs), on top of the D0 instrumentation.
Sections: 0 queue top/lookup, 1 band bit + new node, 2 previous-slice item, 3 node calculation, 4 pop + bookkeeping, 5 neighbor inserts, 6 rest of the visit.
Usage: instrument_d3split.py <src>"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import shutil
import instrument_d0 as d0
from instrument_a0 import after, before, instrument


def main(source):
    shutil.copy(Path(__file__).resolve().parent / "D0Profile.h", source / "D0Profile.h")
    d0.banded(source / "GraphAlignerBitvectorBanded.h")
    d0.queue(source / "ComponentPriorityQueue.h")
    d0.words(source / "WordSlice.h")
    d0.driver(source / "GraphAligner.h")
    d0.aligner(source / "Aligner.cpp")
    lap = "D0::lap({});\n"
    instrument(source / "D0Profile.h", [
        before("struct Counters {", "inline thread_local uint64_t split[7], splitLast;\ninline void lap(int s) { const uint64_t t = __rdtsc(); split[s] += t - splitLast; splitLast = t; }\n"),
    ])
    instrument(source / "GraphAlignerBitvectorBanded.h", [
        after("\t\tD0::Job d0(seedHits.size(), sequence.size(), numSlices);\n", "\t\tfor (auto& s : D0::split) s = 0;\n"),
        after("\t\td0.tableDone();\n", '\t\tif (D0::cluster == 4 && D0::direction == 0) D0::record("split", D0::split[0], D0::split[1], D0::split[2], D0::split[3], D0::split[4], D0::split[5], D0::split[6]);\n'),
        before("\t\twhile (calculableQueue.size() > 0)\n", "\t\tD0::splitLast = __rdtsc();\n"),
        before("\t\t\tbool firstCalc = false;\n", "\t\t\t" + lap.format(0)),
        before("\t\t\tconst std::vector<EdgeWithPriority>* extras;\n", "\t\t\t" + lap.format(1)),
        before("\t\t\tNodeCalculationResult nodeCalc;\n", "\t\t\t" + lap.format(2)),
        before("\t\t\tcalculableQueue.pop();\n\t\t\tif (!calculableQueue.IsComponentPriorityQueue())\n", "\t\t\t" + lap.format(3)),
        before("\t\t\tauto newEnd = thisNode.endSlice;\n", "\t\t\t" + lap.format(4)),
        before("\t\t\tif (nodeCalc.minScore < result.minScore)\n", "\t\t\t" + lap.format(5)),
        before("\t\t\tif (result.cellsProcessed > params.maxCellsPerSlice) break;\n", "\t\t\t" + lap.format(6)),
    ])


if __name__ == "__main__":
    main(Path(sys.argv[1]))
