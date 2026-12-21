"""Patch a copied GraphAligner tree (after patch_graphbuild.py): GFA loading (G5).

GA_GFALOAD_MODE=fast: GfaGraph::LoadFromFile in getGraph is replaced by GaGfaLoad::load (GaGfaLoad.h:
ISA-L inflate thread + parallel DNAString encoding, same GfaGraph). GA_GFALOAD_VERIFY=1 also runs the upstream
loader and compares every field (GFALOADVERIFY line). Default (original) calls the upstream loader unchanged.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from patch_minimizer import patch  # noqa: E402


def main():
    build = Path(sys.argv[1])
    isal = Path(sys.argv[2]).resolve()
    patch(build / "src/Aligner.cpp", [
        ('#include "GaTiming.h"\n', '#include "GaTiming.h"\n#include "GaGfaLoad.h"\n'),
        ("\t\t\tauto graph = GfaGraph::LoadFromFile(graphFile);\n", "\t\t\tauto graph = GaGfaLoad::load(graphFile);\n"),
    ])
    patch(build / "makefile", [
        ("_DEPS = GaTiming.h ", "_DEPS = GaGfaLoad.h GaTiming.h "),
        ("CPPFLAGS += $(GA_EXTRA_CPPFLAGS)\n", f"CPPFLAGS += $(GA_EXTRA_CPPFLAGS)\nCPPFLAGS += -I{isal}/include\n"),
        ("LINKFLAGS += $(CUDA_LIBDIR)/libcudart_static.a -ldl -lrt\n",
         f"LINKFLAGS += $(CUDA_LIBDIR)/libcudart_static.a -ldl -lrt\nLINKFLAGS += -L{isal}/lib -Wl,-rpath,{isal}/lib -lisal\n"),
    ])


if __name__ == "__main__":
    main()
