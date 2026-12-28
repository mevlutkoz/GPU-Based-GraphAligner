"""G9 (D4): connect the GPU DP to the staged sources. Usage: patch_dpgpu.py <staged GraphAligner tree>"""
import shutil
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
root = Path(sys.argv[1])
src = root / "src"
for name in ("GaDpNode.h", "GaDpQueue.h", "GaDpSlice.h", "GaDpKernel.cuh", "GpuDp.h", "GpuDp.cu", "GaDpHost.h"):
    shutil.copy(here / "src" / name, src / name)


def edit(path, pairs):
    raw = path.read_bytes()
    crlf = b"\r\n" in raw
    text = raw.decode().replace("\r\n", "\n")
    for old, new in pairs:
        if text.count(old) != 1:
            raise ValueError(f"Expected one source anchor in {path.name}, found {text.count(old)}: {old!r}")
        text = text.replace(old, new)
    path.write_bytes(text.replace("\n", "\r\n").encode() if crlf else text.encode())


edit(src / "GraphAlignerBitvectorBanded.h", [
    ("#define GraphAlignerBitvectorBanded_h\n", '#define GraphAlignerBitvectorBanded_h\n\n#include "GaDpHost.h"\n'),
    ("\t\tauto nodeAllowanceVectors = getNodeAllowanceVectors(forbiddenNodes, numSlices);\n\t\tfor (size_t slice = 0; slice < numSlices; slice++)\n\t\t{\n\t\t\tint bandwidth = params.alignmentBandwidth;\n#ifdef SLICEVERBOSE\n\t\t\tauto timeStart = std::chrono::system_clock::now();\n#endif\n\t\t\tfixAllowedNodes(reusableState.allowedBigraphNodesThisSlice, nodeAllowanceVectors, slice);\n\t\t\tsize_t nextSeedHit",
     "\t\tDPTable gaGpuTable;\n\t\tgaGpuTable.slices.reserve(numSlices + 1);\n\t\tgaGpuTable.slices.push_back(initialSlice);\n"
     "\t\tconst bool gaOnGpu = gadphost::table<BV>(params, sequence, initialSlice, numSlices, seedHits, forbiddenNodes, reusableState, gaGpuTable);\n"
     "\t\tif (gaOnGpu && !gadphost::verify) return gaGpuTable;\n"
     "\t\tauto nodeAllowanceVectors = getNodeAllowanceVectors(forbiddenNodes, numSlices);\n\t\tfor (size_t slice = 0; slice < numSlices; slice++)\n\t\t{\n\t\t\tint bandwidth = params.alignmentBandwidth;\n#ifdef SLICEVERBOSE\n\t\t\tauto timeStart = std::chrono::system_clock::now();\n#endif\n\t\t\tfixAllowedNodes(reusableState.allowedBigraphNodesThisSlice, nodeAllowanceVectors, slice);\n\t\t\tsize_t nextSeedHit"),
])
text = (src / "GraphAlignerBitvectorBanded.h").read_bytes().decode().replace("\r\n", "\n")
at = text.index("DPTable getMultiseedSlices(")
end = text.index("\t\treturn result;\n", at)
if "\n\tDPTable " in text[at + 10:end]:
    raise ValueError("getMultiseedSlices has no own return")
text = text[:end] + "\t\tif (gaOnGpu) gadphost::compare(gaGpuTable, result);\n" + text[end:]
(src / "GraphAlignerBitvectorBanded.h").write_bytes(text.encode())

edit(src / "GraphAlignerCommon.h", [
    ("\t\tAlignerGraphsizedState(const AlignmentGraph& graph, size_t maxBandwidth) :\n",
     "\t\tAlignerGraphsizedState() {}\n\t\tAlignerGraphsizedState(const AlignmentGraph& graph, size_t maxBandwidth) :\n"),
])
STATE = "\tGraphAlignerCommon<size_t, int64_t, uint64_t>::AlignerGraphsizedState reusableState { alignmentGraph, params.alignmentBandwidth };\n"
edit(src / "Aligner.cpp", [
    ('#include "Aligner.h"\n', '#include "Aligner.h"\n#include "GaDpHost.h"\n'),
    (STATE, """	using GaState = GraphAlignerCommon<size_t, int64_t, uint64_t>::AlignerGraphsizedState;
	// GPU mode has more threads than -t; only the first -t bring a state, the others wait for one
	GaState reusableState = threadnum < params.numThreads ? GaState { alignmentGraph, params.alignmentBandwidth } : GaState {};
	if (threadnum >= params.numThreads) gadphost::States<GaState>::get().take(reusableState, false);
	struct GaGiveBack { GaState& s; ~GaGiveBack() { if (gadphost::lanes) gadphost::States<GaState>::get().give(s); } } gaGiveBack { reusableState };
	bool gaLongRead = false;
"""),
    ("\t\tstd::shared_ptr<FastQ> fastq = nullptr;\n\t\twhile (fastq == nullptr &&",
     "\t\tstd::shared_ptr<FastQ> fastq = nullptr;\n\t\tif (gadphost::lanes)\n\t\t{\n\t\t\tfastq = gadphost::Reads<std::shared_ptr<FastQ>>::get().next(readFastqsQueue, readStreamingFinished, params.numThreads, gaLongRead);\n\t\t\tif (fastq == nullptr) break;\n\t\t}\n\t\twhile (fastq == nullptr &&"),
    ("\tfor (size_t i = 0; i < params.numThreads; i++)\n\t{\n\t\tthreads.emplace_back(",
     "\tgadphost::start(alignmentGraph, params.numThreads);\n\tconst size_t gaThreads = params.numThreads + gadphost::extraThreads();\n\tfor (size_t i = 0; i < gaThreads; i++)\n\t{\n\t\tthreads.emplace_back("),
    ("\tfor (size_t i = 0; i < params.numThreads; i++)\n\t{\n\t\tthreads[i].join();\n\t}\n",
     "\tfor (size_t i = 0; i < gaThreads; i++)\n\t{\n\t\tthreads[i].join();\n\t}\n\tgadphost::finish();\n"),
])
edit(root / "makefile", [
    ("_OBJ = GpuIndex.o ", "_OBJ = GpuDp.o GpuIndex.o "),
    ("_DEPS = ", "_DEPS = GaDpNode.h GaDpQueue.h GaDpSlice.h GpuDp.h GaDpHost.h "),
    ("$(ODIR)/GpuIndex.o: ", "$(ODIR)/GpuDp.o: $(SRCDIR)/GpuDp.cu $(SRCDIR)/GpuDp.h $(SRCDIR)/GaDpKernel.cuh $(SRCDIR)/GaDpSlice.h $(SRCDIR)/GaDpQueue.h $(SRCDIR)/GaDpNode.h\n\t$(NVCC) -c -o $@ $< $(NVCCFLAGS)\n\n$(ODIR)/GpuIndex.o: "),
])
