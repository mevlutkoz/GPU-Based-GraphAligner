"""Patch a copied GraphAligner tree (after patch_gfaload.py): remaining serial index steps (G6).

GA_INDEXEXTRA_MODE=fast: the node-offset map of initMinimizers and the maxCount quantile of initMaxCount are
computed in parallel (GaIndexExtra.h) with identical results; GA_INDEXEXTRA_VERIFY=1 also runs the upstream code
and compares (INDEXEXTRAVERIFY lines). Default (original) keeps the upstream code.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_minimizer import patch  # noqa: E402


def main():
    build = Path(sys.argv[1])
    patch(build / "src/MinimizerSeeder.cpp", [
        ('#include "GaMinimizer.h"\n', '#include "GaMinimizer.h"\n#include "GaIndexExtra.h"\n'),
        ("\tstd::unordered_map<size_t, size_t> nodeMinimizerStart;\n\tfor (size_t i = 0; i < graph.NodeSize(); i++)\n",
         "\tstd::unordered_map<size_t, size_t> nodeMinimizerStart;\n"
         "\tif (GaIndexExtra::fast()) GaIndexExtra::nodeOffsets(graph, numThreads, nodeMinimizerStart);\n\telse\n"
         "\tfor (size_t i = 0; i < graph.NodeSize(); i++)\n"),
        ('\tGA_RANGE("index_frequencies");\n\tmaxCount = 0;\n',
         '\tGA_RANGE("index_frequencies");\n'
         "\tif (GaIndexExtra::fast())\n\t{\n"
         "\t\tmaxCount = GaIndexExtra::maxCount(buckets.size(), [this](size_t b) { return (size_t)buckets[b].locator->nbKeys(); },\n"
         "\t\t\t[this](size_t b, size_t i) { return getStart(b, i+1) - getStart(b, i); }, keepLeastFrequentFraction);\n"
         "\t\treturn;\n\t}\n"
         "\tmaxCount = 0;\n"),
    ])
    patch(build / "makefile", [
        ("_DEPS = GaGfaLoad.h ", "_DEPS = GaIndexExtra.h GaGfaLoad.h "),
    ])


if __name__ == "__main__":
    main()
