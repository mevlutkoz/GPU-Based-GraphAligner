"""Patch a copied GraphAligner tree (after patch_minimizer.py): graph-build phase (G4).

1. Lap timers (GBUILD lines on stderr + NVTX ranges in the profiling build).
2. GA_GRAPHBUILD_MODE=cpu: the AddNode loop of BuildFromGFA is replaced by GaGraphBuild::addNodes
   (GaGraphBuild.h); GA_GRAPHBUILD_VERIFY=1 compares it with the upstream loop field by field.
   Default (original) keeps the upstream loop.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_minimizer import patch  # noqa: E402


def main():
    build = Path(sys.argv[1])
    patch(build / "src/BigraphToDigraph.cpp", [
        ('#include "BigraphToDigraph.h"\n', '#include "BigraphToDigraph.h"\n#include "GaTiming.h"\n#include "GaGraphBuild.h"\n'),
        ("AlignmentGraph DirectedGraph::BuildFromGFA(const GfaGraph& graph)\n{\n",
         'AlignmentGraph DirectedGraph::BuildFromGFA(const GfaGraph& graph)\n{\n\tGaLapTimer gbTimer("gb_breakpoints");\n'),
        ("\tfor (size_t i = 0; i < graph.nodes.size(); i++)\n\t{\n\t\tstd::string name = graph.OriginalNodeName(i);\n",
         '\tgbTimer.lap("gb_breakpoints", "gb_add_nodes");\n'
         "\tif (GaGraphBuild::mode() == GaGraphBuild::Cpu)\n\t{\n"
         "\t\tGaGraphBuild::addNodes(result, graph, breakpoints);\n"
         "\t\tif (GaGraphBuild::verify()) GaGraphBuild::verifyNodes(result, graph, breakpoints, estimatedDigraphNodes);\n"
         "\t}\n\telse\n"
         "\tfor (size_t i = 0; i < graph.nodes.size(); i++)\n\t{\n\t\tstd::string name = graph.OriginalNodeName(i);\n"),
        ("\t\tresult.AddEdgeNodeId(pair.first.fromId, pair.first.toId, pair.first.overlap);\n\t\tresult.AddEdgeNodeId(pair.second.fromId, pair.second.toId, pair.second.overlap);\n",
         "\t\tresult.AddEdgeNodeId(pair.first.fromId, pair.first.toId, pair.first.overlap);\n\t\tresult.AddEdgeNodeId(pair.second.fromId, pair.second.toId, pair.second.overlap);\n"
         "\t\tGaGraphBuild::verifyEdge(pair.first.fromId, pair.first.toId, pair.first.overlap);\n"
         "\t\tGaGraphBuild::verifyEdge(pair.second.fromId, pair.second.toId, pair.second.overlap);\n"),
        ('\tfor (const auto& t : graph.edges)\n\t{\n\t\tauto pair = ConvertGFAEdgeToEdges(std::get<0>(t).id, std::get<0>(t).end ? "+" : "-", std::get<1>(t).id, std::get<1>(t).end ? "+" : "-", std::get<2>(t));\n',
         '\tgbTimer.lap("gb_add_nodes", "gb_add_edges");\n'
         '\tfor (const auto& t : graph.edges)\n\t{\n\t\tauto pair = ConvertGFAEdgeToEdges(std::get<0>(t).id, std::get<0>(t).end ? "+" : "-", std::get<1>(t).id, std::get<1>(t).end ? "+" : "-", std::get<2>(t));\n'),
        ("\tresult.Finalize(64);\n\tassert(result.FirstAmbiguous() < estimatedDigraphNodes);\n",
         '\tgbTimer.lap("gb_add_edges", "gb_finalize");\n'
         "\tresult.Finalize(64);\n"
         '\tgbTimer.lap("gb_finalize");\n'
         "\tGaGraphBuild::verifyFinal(result);\n"
         "\tassert(result.FirstAmbiguous() < estimatedDigraphNodes);\n"),
    ])
    patch(build / "src/AlignmentGraph.cpp", [
        ('#include "AlignmentGraph.h"\n', '#include "AlignmentGraph.h"\n#include "GaTiming.h"\n#include "GaGraphBuild.h"\n'),
        ("void AlignmentGraph::Finalize(int wordSize)\n{\n",
         'void AlignmentGraph::Finalize(int wordSize)\n{\n\tGaLapTimer fTimer("fin_asserts_pre");\n'),
        ("\tRenumberAmbiguousToEnd();\n\tmakeDinodeIntermediateMapping();\n\tdoComponentOrder();\n\tfindChains();\n"
         "\tsparsenComponentNumbers();\n\treplaceIntermediateEdgesWithDinodes();\n\tfinalized = true;\n",
         '\tfTimer.lap("fin_asserts_pre", "fin_renumber_ambiguous");\n'
         '\tRenumberAmbiguousToEnd();\n\tfTimer.lap("fin_renumber_ambiguous", "fin_dinode_mapping");\n'
         '\tmakeDinodeIntermediateMapping();\n\tfTimer.lap("fin_dinode_mapping", "fin_component_order");\n'
         '\tdoComponentOrder();\n\tfTimer.lap("fin_component_order", "fin_find_chains");\n'
         '\tif (GaGraphBuild::fastFinalize()) GaGraphBuild::findChains(*this); else\n'
         '\tfindChains();\n\tfTimer.lap("fin_find_chains", "fin_sparsen_components");\n'
         '\tsparsenComponentNumbers();\n\tfTimer.lap("fin_sparsen_components", "fin_replace_edges");\n'
         '\treplaceIntermediateEdgesWithDinodes();\n\tfTimer.lap("fin_replace_edges", "fin_asserts_post");\n'
         "\tfinalized = true;\n"
         "\tif (GaGraphBuild::fastFinalize())\n\t{\n"
         "\t\t// G8: the same read-only checks as below, on all threads (GaGraphBuild::parallelPostAsserts).\n"
         "\t\tGaGraphBuild::parallelPostAsserts(*this);\n"
         '\t\tfTimer.lap("fin_asserts_post");\n\t\treturn;\n\t}\n'),
        ("\t\t\tassert(std::find(other.begin(), other.end(), i) != other.end());\n\t\t}\n\t}\n}\n\nvoid AlignmentGraph::makeDinodeIntermediateMapping()",
         "\t\t\tassert(std::find(other.begin(), other.end(), i) != other.end());\n\t\t}\n\t}\n"
         '\tfTimer.lap("fin_asserts_post");\n}\n\nvoid AlignmentGraph::makeDinodeIntermediateMapping()'),
    ])
    patch(build / "src/Aligner.cpp", [
        ("#include <sstream>\n#include <iostream>\n#include <fstream>\n",
         '#include <sstream>\n#include <iostream>\n#include <fstream>\n#include "GaTiming.h"\n'),
        ("\t\t\tauto graph = GfaGraph::LoadFromFile(graphFile);\n",
         '\t\t\tGaLapTimer ggTimer("gg_load_gfa");\n\t\t\tauto graph = GfaGraph::LoadFromFile(graphFile);\n'
         '\t\t\tggTimer.lap("gg_load_gfa", "gg_build_from_gfa");\n'),
        ("\t\t\tauto result = DirectedGraph::BuildFromGFA(graph);\n\t\t\treturn result;\n",
         "\t\t\tauto result = DirectedGraph::BuildFromGFA(graph);\n"
         '\t\t\tggTimer.lap("gg_build_from_gfa", "gg_free_gfa");\n\t\t\treturn result;\n'),
        ("\tauto alignmentGraph = getGraph(params.graphFile, &memseeder, params);\n",
         '\tGaLapTimer getGraphTimer("gg_get_graph_total");\n'
         "\tauto alignmentGraph = getGraph(params.graphFile, &memseeder, params);\n"
         '\tgetGraphTimer.lap("gg_get_graph_total");\n'),
    ])
    patch(build / "src/DNAString.h", [
        ("\tvoid rewindIterators(size_t size) const;\n",
         "\tvoid rewindIterators(size_t size) const;\n"
         "\tconst std::vector<uint64_t>& GaRawStorage() const { return storage; }  // G4 fast graph build (read only)\n"
         "\tsize_t GaRawLastCharOffset() const { return lastCharOffset; }\n"),
    ])
    patch(build / "src/AlignmentGraph.h", [
        ("class AlignmentGraph\n{\npublic:\n", "class AlignmentGraph\n{\n\tfriend struct GaGraphBuild;\npublic:\n"),
    ])
    patch(build / "makefile", [
        ("_DEPS = GaIndexAlt.h ", "_DEPS = GaTiming.h GaGraphBuild.h GaIndexAlt.h "),
    ])


if __name__ == "__main__":
    main()
