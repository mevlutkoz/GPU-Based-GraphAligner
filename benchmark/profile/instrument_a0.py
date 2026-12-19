"""Instrument a copied GraphAligner source tree for the A0 CPU diagnosis."""

import sys
from pathlib import Path


def instrument(path, changes):
    source = path.read_bytes()
    newline = b"\r\n" if b"\r\n" in source else b"\n"
    text = source.decode().replace("\r\n", "\n")
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError(f"Expected one source anchor in {path.name}: {old!r}")
        text = text.replace(old, new, 1)
    path.write_bytes(text.encode().replace(b"\n", newline))


def before(anchor, addition):
    return anchor, addition + anchor


def after(anchor, addition):
    return anchor, anchor + addition


def aligner(path):
    instrument(path, [
        before("void consumeBytesAndWrite(", '#include "A0Profile.h"\n\n'),
        after("\tbool wroteAny = false;\n",
              "\tlong long writeNs = 0;\n\tsize_t writeBytes = 0;\n"),
        before("\t\tfor (size_t i = 0; i < gotAlns; i++)\n",
               "\t\tconst auto writeBegin = A0::Clock::now();\n"),
        after("\t\t\toutfile.write(alns[i]->data(), alns[i]->size());\n",
              "\t\t\twriteBytes += alns[i]->size();\n"),
        before("\t\tdeallocqueue.enqueue_bulk(alns, gotAlns);\n",
               "\t\twriteNs += A0::ns(A0::Clock::now() - writeBegin);\n"),
        before("\tallWriteDone = true;\n",
               "\tconst auto closeBegin = A0::Clock::now();\n\toutfile.close();\n"
               "\twriteNs += A0::ns(A0::Clock::now() - closeBegin);\n"
               "\tA0::record(\"writer\", writeNs, writeBytes);\n"),
        after("\t\tassertSetNoRead(fastq->seq_id);\n",
              "\t\tA0::ReadSample profile(fastq->seq_id, threadnum, fastq->sequence.size());\n"),
        before("\t\t\t\tstd::vector<SeedHit> seeds = seeder.getSeeds(fastq->seq_id, fastq->sequence);\n",
               "\t\t\t\tconst auto seedBegin = A0::Clock::now();\n"),
        after("\t\t\t\tstd::vector<SeedHit> seeds = seeder.getSeeds(fastq->seq_id, fastq->sequence);\n",
              "\t\t\t\tprofile.seedNs = A0::ns(A0::Clock::now() - seedBegin);\n"
              "\t\t\t\tprofile.seeds = seeds.size();\n"),
        before("\t\t\t\tauto processedSeeds = ClusterSeeds(alignmentGraph, seeds, params.seedClusterMinSize);\n",
               "\t\t\t\tconst auto clusterBegin = A0::Clock::now();\n"),
        after("\t\t\t\tauto processedSeeds = ClusterSeeds(alignmentGraph, seeds, params.seedClusterMinSize);\n",
              "\t\t\t\tprofile.clusters = processedSeeds.size();\n"),
        before("\t\t\t\tauto clusterTimeEnd = std::chrono::system_clock::now();\n",
               "\t\t\t\tprofile.clusterNs = A0::ns(A0::Clock::now() - clusterBegin);\n"
               "\t\t\t\tprofile.extendClusters = processedSeeds.size();\n"),
        before("\t\t\t\talignments = AlignClusters(",
               "\t\t\t\tconst auto extensionBegin = A0::Clock::now();\n"),
        before("\t\t\t\tAlignmentSelection::RemoveDuplicateAlignments(alignmentGraph, alignments.alignments);\n",
               "\t\t\t\tprofile.extensionNs = A0::ns(A0::Clock::now() - extensionBegin);\n"
               "\t\t\t\tconst auto selectionBegin = A0::Clock::now();\n"),
        after("\t\t\t\tAlignmentSelection::AddMappingQualities(alignments.alignments);\n"
              "\t\t\t\tauto alntimeEnd = std::chrono::system_clock::now();\n",
              "\t\t\t\tprofile.selectionNs = A0::ns(A0::Clock::now() - selectionBegin);\n"),
        before("\t\tif (alignments.alignments.size() > 0) alignments.alignments = AlignmentSelection::SelectAlignments(alignments.alignments, selectionOptions);\n",
               "\t\tconst auto finalSelectionBegin = A0::Clock::now();\n"),
        after("\t\tif (alignments.alignments.size() > 0) alignments.alignments = AlignmentSelection::SelectAlignments(alignments.alignments, selectionOptions);\n",
              "\t\tprofile.selectionNs += A0::ns(A0::Clock::now() - finalSelectionBegin);\n"
              "\t\tprofile.records = alignments.alignments.size();\n"),
        after('\t\tif (params.outputGAFFile != "")\n\t\t{\n',
              "\t\t\tconst auto gafBegin = A0::Clock::now();\n"),
        after("\t\t\t\tAddGAFLine(alignmentGraph, fastq->seq_id, fastq->sequence, alignments.alignments[i], params.cigarMatchMismatchMerge, params.includeCigar);\n\t\t\t}\n",
              "\t\t\tprofile.gafNs = A0::ns(A0::Clock::now() - gafBegin);\n"),
        ('\t\t\tif (params.outputGAFFile != "") writeGAFToQueue(GAFToken, params, GAFOut, alignments);\n',
         '\t\t\tif (params.outputGAFFile != "")\n\t\t\t{\n'
         "\t\t\t\tconst auto enqueueBegin = A0::Clock::now();\n"
         "\t\t\t\twriteGAFToQueue(GAFToken, params, GAFOut, alignments);\n"
         "\t\t\t\tprofile.enqueueNs = A0::ns(A0::Clock::now() - enqueueBegin);\n\t\t\t}\n"),
        before("\t\t\tauto result = DirectedGraph::BuildFromGFA(graph);\n",
               "\t\t\tconst A0::Timer graphBuild;\n"),
        after("\t\t\tauto result = DirectedGraph::BuildFromGFA(graph);\n",
              '\t\t\tA0::phase("graph_build", -1, graphBuild);\n'),
    ])


def minimizer(path):
    callback_end = "\t\t\t\t\tpositionDistributor[bucket].enqueue(storeThis);\n\t\t\t\t});\n"
    instrument(path, [
        after('#include "MinimizerSeeder.h"\n', '#include "A0Profile.h"\n'),
        before("\tstd::unordered_map<size_t, size_t> nodeMinimizerStart;\n",
               "\tconst A0::Timer nodeOffsets;\n"),
        before("\tsize_t nodeI = 0;\n", '\tA0::phase("index_node_offsets", -1, nodeOffsets, graph.NodeSize());\n'),
        after("\t\t\tsize_t vecPos = 0;\n",
              "\t\t\tconst A0::Timer generation;\n\t\t\tsize_t visitedNodes = 0;\n"
              "\t\t\tsize_t sampleNodes = 0, sampleBases = 0, sampleHits = 0;\n"
              "\t\t\tlong long sampleTotalNs = 0, sampleCallbackNs = 0;\n"),
        before("\t\t\t\tstd::string sequence = graph.BigraphNodeSeq(nodeId);\n",
               "\t\t\t\tconst bool sampled = (++visitedNodes % 256) == 1;\n"
               "\t\t\t\tconst auto sampleStart = sampled ? A0::Clock::now() : A0::Clock::time_point{};\n"),
        ("positionSize, thread, nodeId](size_t pos, size_t kmer)\n\t\t\t\t{\n",
         "positionSize, thread, nodeId, sampled, &sampleHits, &sampleCallbackNs](size_t pos, size_t kmer)\n\t\t\t\t{\n"
         "\t\t\t\t\tconst auto callbackStart = sampled ? A0::Clock::now() : A0::Clock::time_point{};\n"),
        (callback_end, callback_end.split("\t\t\t\t});")[0] +
         "\t\t\t\t\tif (sampled)\n\t\t\t\t\t{\n\t\t\t\t\t\t++sampleHits;\n"
         "\t\t\t\t\t\tsampleCallbackNs += A0::ns(A0::Clock::now() - callbackStart);\n"
         "\t\t\t\t\t}\n\t\t\t\t});\n"
         "\t\t\t\tif (sampled)\n\t\t\t\t{\n\t\t\t\t\t++sampleNodes;\n"
         "\t\t\t\t\tsampleBases += sequence.size();\n"
         "\t\t\t\t\tsampleTotalNs += A0::ns(A0::Clock::now() - sampleStart);\n\t\t\t\t}\n"),
        before("\t\t\tthreadsDone += 1;\n",
               '\t\t\tA0::phase("index_generate_distribute", thread, generation, visitedNodes);\n'
               '\t\t\tA0::record("node_sample", thread, sampleNodes, sampleBases, sampleHits, sampleTotalNs, sampleCallbackNs);\n'
               "\t\t\tconst A0::Timer drain;\n"),
        after("\t\t\tpositionPerBucket[thread].resize(vecPos);\n",
              '\t\t\tA0::phase("index_drain", thread, drain, vecPos);\n'),
        before("\t\t\t\tstd::vector<uint64_t> locatorKeys;\n", "\t\t\t\tconst A0::Timer unique;\n"),
        before("\t\t\t\tbuckets[thread].locator = new boomphf::",
               '\t\t\t\tA0::phase("index_sort_unique", thread, unique, locatorKeys.size());\n'
               "\t\t\t\tconst A0::Timer bbhash;\n"),
        after("\t\t\t\tbuckets[thread].locator = new boomphf::mphf<uint64_t,KmerBucket::hasher_t>(locatorKeys.size(), locatorKeys, 1, 2, true, false);\n",
              '\t\t\t\tA0::phase("index_bbhash", thread, bbhash, locatorKeys.size());\n'),
        before("\t\t\tbuckets[thread].startPos.width(log2(kmerPerBucket[thread].size())+1);\n",
               "\t\t\tconst A0::Timer positions;\n"),
        before("\t\t});\n\t}\n\n\tfor (size_t i = 0; i < threads.size(); i++)\n",
               '\t\t\tA0::phase("index_positions", thread, positions, vecPos);\n'),
        after("void MinimizerSeeder::initMaxCount(double keepLeastFrequentFraction)\n{\n",
              "\tconst A0::Timer frequencies;\n"),
        after("\tstd::sort(counts.begin(), counts.end());\n",
              '\tA0::phase("index_frequencies", -1, frequencies, counts.size());\n'),
    ])


def bitvector(path):
    instrument(path, [
        after('#include "ArrayPriorityQueue.h"\n', '#include "A0Profile.h"\n'),
        before("\t\tauto slice = getMultiseedSlices(sequence, initialSlice, numSlices, reusableState, seedHits, sliceMaxScores, forbiddenNodes);\n",
               "\t\tconst auto tableBegin = A0::Clock::now();\n"),
        before("\t\tstd::vector<OnewayTrace> results = BV::getLocalMaximaTracesFromTable(",
               "\t\tA0::dp.tableNs += A0::ns(A0::Clock::now() - tableBegin);\n"
               "\t\tconst auto traceBegin = A0::Clock::now();\n"),
        after("\t\tremoveDuplicateTraces(results);\n",
              "\t\tA0::dp.traceNs += A0::ns(A0::Clock::now() - traceBegin);\n"),
        before("\t\tauto slice = getSlices(sequence, alignmentBandwidth, numSlices, Xdropcutoff, reusableState, forbiddenNodes);\n",
               "\t\tconst auto tableBegin = A0::Clock::now();\n"),
        after("\t\tauto slice = getSlices(sequence, alignmentBandwidth, numSlices, Xdropcutoff, reusableState, forbiddenNodes);\n",
              "\t\tA0::dp.tableNs += A0::ns(A0::Clock::now() - tableBegin);\n"),
        before("\t\tresult = BV::getReverseTraceFromTableExactEndPos(params, sequence, slice, reusableState, true, false);\n",
               "\t\tconst auto traceBegin = A0::Clock::now();\n"),
        after("\t\tresult = BV::getReverseTraceFromTableExactEndPos(params, sequence, slice, reusableState, true, false);\n",
              "\t\tA0::dp.traceNs += A0::ns(A0::Clock::now() - traceBegin);\n"),
        before("\t\twhile (calculableQueue.size() > 0)\n",
               "\t\tsize_t a0Visits = 0, a0Repeats = 0, a0Branches = 0, a0Edges = 0, a0Queued = 0, a0Far = 0;\n"),
        after("\t\t\tassert(currentBand[i]);\n\t\t\tconst std::vector<EdgeWithPriority>* extras;\n",
              "\t\t\t++a0Visits;\n\t\t\ta0Repeats += !firstCalc;\n"),
        before("\t\t\t\t\tfor (auto neighbor : params.graph.OutNeighbors(i))\n",
               "\t\t\t\t\tsize_t a0Degree = 0;\n"),
        before("\t\t\t\t\t\tif (!allowedBigraphNodesThisSlice[params.graph.BigraphNodeID(neighbor)]) continue;\n",
               "\t\t\t\t\t\t++a0Degree;\n"),
        after("\t\t\t\t\t\tif (!allowedBigraphNodesThisSlice[params.graph.BigraphNodeID(neighbor)]) continue;\n",
              "\t\t\t\t\t\t++a0Queued;\n"
              "\t\t\t\t\t\ta0Far += (neighbor > i ? neighbor - i : i - neighbor) >= 64;\n"),
        before("\t\t\t\t}\n\t\t\t}\n\t\t\tif (nodeCalc.minScore < result.minScore)\n",
               "\t\t\t\t\ta0Edges += a0Degree;\n\t\t\t\t\ta0Branches += a0Degree > 1;\n"),
        after("\t\t\tif (result.cellsProcessed > params.maxCellsPerSlice) break;\n\t\t}\n",
              "\t\t++A0::dp.slices;\n\t\tA0::dp.nodeVisits += a0Visits;\n\t\tA0::dp.repeatedNodes += a0Repeats;\n"
              "\t\tA0::dp.cells += result.cellsProcessed;\n\t\tA0::dp.branchScans += a0Branches;\n"
              "\t\tA0::dp.edges += a0Edges;\n\t\tA0::dp.queuedEdges += a0Queued;\n"
              "\t\tA0::dp.farEdges += a0Far;\n"
              "\t\tA0::dp.cappedSlices += result.cellsProcessed > params.maxCellsPerSlice;\n"),
    ])


if __name__ == "__main__":
    source = Path(sys.argv[1])
    aligner(source / "Aligner.cpp")
    minimizer(source / "MinimizerSeeder.cpp")
    bitvector(source / "GraphAlignerBitvectorBanded.h")
