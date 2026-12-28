"""Instrument a staged (copied) GraphAligner source tree for the per-job DP profile D0. Usage: instrument_d0.py <src>"""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from instrument_a0 import after, before, instrument

INCLUDE = '#include "D0Profile.h"\n'


def banded(path):
    instrument(path, [
        after('#include "ArrayPriorityQueue.h"\n', INCLUDE),
        before("\t\tstd::vector<OnewayTrace> traces = getMultiseedTracesOneWay(", "\t\tD0::direction = 0;\n"),
        before("\t\t\tauto bwTraces = getMultiseedTracesOneWay(", "\t\t\tD0::direction = 1;\n"),
        before("\t\tauto initialSlice = BV::getInitialEmptySlice();\n",
               "\t\tD0::Job d0(seedHits.size(), sequence.size(), numSlices);\n"),
        before("\t\tstd::vector<OnewayTrace> results = BV::getLocalMaximaTracesFromTable(", "\t\td0.tableDone();\n"),
        after("\t\tremoveDuplicateTraces(results);\n", "\t\td0.finish(results.size());\n"),
        before("\t\tif (previousMinScore == std::numeric_limits<ScoreType>::max() - bandwidth - 1)\n",
               "\t\tconst uint64_t d0Begin = __rdtsc();\n\t\tuint64_t d0Visits = 0;\n"),
        before("\t\tstd::vector<size_t> clearSeedStarts;\n", "\t\tD0::c.scanTsc += __rdtsc() - d0Begin;\n"),
        before("\t\t\tif (i < params.graph.FirstAmbiguous())\n",
               "\t\t\t++d0Visits;\n\t\t\tD0::c.ambiguousVisits += i >= params.graph.FirstAmbiguous();\n"
               "\t\t\tconst uint64_t d0Node = __rdtsc();\n"),
        before("\t\t\tassert(nodeCalc.minScore != std::numeric_limits<ScoreType>::max());\n",
               "\t\t\tD0::c.nodeTsc += __rdtsc() - d0Node;\n"
               "\t\t\tD0::c.maxScoreEnd = std::max<int64_t>(D0::c.maxScoreEnd, std::max(thisNode.startSlice.scoreEnd, thisNode.endSlice.scoreEnd));\n"
               "\t\t\tD0::c.minX = std::min<int64_t>(D0::c.minX, nodeCalc.maxExactEndposScore);\n"
               "\t\t\tD0::c.maxX = std::max<int64_t>(D0::c.maxX, nodeCalc.maxExactEndposScore);\n"),
        before("\t\tcalculableQueue.clear();\n\n\t\treturn result;\n",
               "\t\t++D0::c.slices;\n\t\tD0::c.emptySlices += currentSlice.size() == 0;\n\t\tD0::c.visits += d0Visits;\n"
               "\t\tD0::c.nodes += currentSlice.size();\n"
               "\t\tD0::c.maxSliceNodes = std::max<uint64_t>(D0::c.maxSliceNodes, currentSlice.size());\n"
               "\t\tD0::c.maxSliceVisits = std::max<uint64_t>(D0::c.maxSliceVisits, d0Visits);\n"
               "\t\tD0::c.cells += result.cellsProcessed;\n"
               "\t\tD0::c.maxSliceCells = std::max<uint64_t>(D0::c.maxSliceCells, result.cellsProcessed);\n"
               "\t\tD0::c.sliceTsc += __rdtsc() - d0Begin;\n"),
        after("\t\t\t\tXDropCurrentBest = 0;\n", "\t\t\t\t++D0::c.xdropResets;\n"),
    ])


def queue(path):
    instrument(path, [
        after("#include <phmap.h>\n", INCLUDE),
        before("\t\textras[index].clear();\n\t\tactive[index] = false;\n\t\tactiveQueues.pop();\n",
               "\t\tconst auto d0Component = activeQueues.top().component;\n\t\tconst auto d0Score = activeQueues.top().score;\n"
               "\t\t++D0::c.pops;\n\t\tD0::c.maxIncoming = std::max<uint64_t>(D0::c.maxIncoming, extras[index].size());\n"
               "\t\tD0::c.liveEdges -= extras[index].size();\n"),
        after("\t\textras[index].clear();\n\t\tactive[index] = false;\n\t\tactiveQueues.pop();\n",
              "\t\tif (activeQueues.size() > 0 && activeQueues.top().component == d0Component && activeQueues.top().score == d0Score) ++D0::c.tiedPops;\n"),
        after("\t\textras[index].push_back(item);\n",
              "\t\t++D0::c.inserts;\n\t\t++D0::c.liveEdges;\n"
              "\t\tD0::c.maxLiveEdges = std::max(D0::c.maxLiveEdges, D0::c.liveEdges);\n"
              "\t\tD0::c.maxHeap = std::max<uint64_t>(D0::c.maxHeap, activeQueues.size());\n"),
        after("\tvoid clear()\n\t{\n", "\t\tD0::c.liveEdges = 0;\n"),
    ])


def words(path):
    instrument(path, [
        after("#include <algorithm>\n", INCLUDE) if "#include <algorithm>\n" in path.read_text() else after("#define WordSlice_h\n", INCLUDE),
        before("\t\tScoreType zeroScore = seqOffset * 100 - scoreBeforeStart * errorCost;\n",
               "#ifdef D0_COUNTS\n\t\t++D0::c.xscoreCalls;\n\t\tD0::c.xscoreIterations += WordConfiguration<Word>::popcount(possibleLocalMinima);\n#endif\n"),
        before("\t\tif (left.getScoreBeforeStart() > right.getScoreBeforeStart()) std::swap(left, right);\n",
               "#ifdef D0_COUNTS\n\t\t++D0::c.mergeCalls;\n#endif\n"),
    ])


def driver(path):
    instrument(path, [
        before("\t\t\tauto alns = getAlignmentsFromMultiseeds(", "\t\t\tD0::read = &seq_id;\n\t\t\tD0::cluster = i;\n"),
    ])


def aligner(path):
    instrument(path, [
        before("void consumeBytesAndWrite(", INCLUDE + "\n"),
        after("\t\tassertSetNoRead(fastq->seq_id);\n", "\t\tD0::Read d0(fastq->seq_id, fastq->sequence.size());\n"),
        before("\t\t\t\tstd::vector<SeedHit> seeds = seeder.getSeeds(", "\t\t\t\tconst auto d0Seed = D0::Clock::now();\n"),
        after("\t\t\t\tstd::vector<SeedHit> seeds = seeder.getSeeds(fastq->seq_id, fastq->sequence);\n",
              "\t\t\t\td0.seedNs = D0::since(d0Seed);\n"),
        before("\t\t\t\tauto processedSeeds = ClusterSeeds(", "\t\t\t\tconst auto d0Cluster = D0::Clock::now();\n"),
        before("\t\t\t\tauto clusterTimeEnd = std::chrono::system_clock::now();\n", "\t\t\t\td0.clusterNs = D0::since(d0Cluster);\n"),
        before("\t\t\t\talignments = AlignClusters(", "\t\t\t\tconst auto d0Extension = D0::Clock::now();\n"),
        before("\t\t\t\tAlignmentSelection::RemoveDuplicateAlignments(", "\t\t\t\td0.extensionNs = D0::since(d0Extension);\n"),
    ])


if __name__ == "__main__":
    source = Path(sys.argv[1])
    shutil.copy(Path(__file__).resolve().parent / "D0Profile.h", source / "D0Profile.h")
    banded(source / "GraphAlignerBitvectorBanded.h")
    queue(source / "ComponentPriorityQueue.h")
    words(source / "WordSlice.h")
    driver(source / "GraphAligner.h")
    aligner(source / "Aligner.cpp")
