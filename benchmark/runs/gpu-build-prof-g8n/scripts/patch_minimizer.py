"""Patch a copied GraphAligner tree: route bucket construction through GaIndexAlt.h and link CUDA.

The upstream code path stays in place and is the default (GA_INDEX_MODE=original).
"""

import sys
from pathlib import Path


def patch(path, changes):
    source = path.read_bytes()
    newline = b"\r\n" if b"\r\n" in source else b"\n"
    text = source.decode().replace("\r\n", "\n")
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError(f"Expected one source anchor in {path.name}: {old!r}")
        text = text.replace(old, new, 1)
    path.write_bytes(text.encode().replace(b"\n", newline))


def main():
    build = Path(sys.argv[1])
    patch(build / "src/MinimizerSeeder.cpp", [
        ('#include "MinimizerSeeder.h"\n', '#include "MinimizerSeeder.h"\n#include "GaIndexAlt.h"\n#include "GaMinimizer.h"\n#include "GaNvtx.h"\n'),
        ("\tstd::unordered_map<size_t, size_t> nodeMinimizerStart;\n",
         '\tGA_RANGE_PUSH("index_node_offsets");\n\tstd::unordered_map<size_t, size_t> nodeMinimizerStart;\n'),
        ("\tsize_t nodeI = 0;\n", "\tGA_RANGE_POP();\n\tGaIndex::initialize(numThreads);\n"
         "\tconst bool gaGenerated = GaMinimizer::generate(graph, nodeMinimizerStart, minimizerLength, windowSize, numThreads, kmerPerBucket, positionPerBucket);\n"
         "\tsize_t nodeI = 0;\n"),
        ("\t\t\tsize_t vecPos = 0;\n", '\t\t\tsize_t vecPos = 0;\n\t\t\tGA_RANGE_PUSH("index_generate_distribute");\n'),
        ("threads.emplace_back([this, &nodeMinimizerStart,", "threads.emplace_back([this, gaGenerated, &nodeMinimizerStart,"),
        ("\t\t\tkmerPerBucket[thread].resize(10);\n\t\t\tpositionPerBucket[thread].resize(10);\n",
         "\t\t\tif (!gaGenerated)\n\t\t\t{\n\t\t\t\tkmerPerBucket[thread].resize(10);\n\t\t\t\tpositionPerBucket[thread].resize(10);\n\t\t\t}\n"),
        ("\t\t\twhile (true)\n", "\t\t\twhile (!gaGenerated)\n"),
        ("\t\t\tthreadsDone += 1;\n", '\t\t\tGA_RANGE_POP();\n\t\t\tGA_RANGE_PUSH("index_wait_drain");\n\t\t\tthreadsDone += 1;\n'),
        ("\t\t\tpositionPerBucket[thread].resize(vecPos);\n\t\t\t{\n\t\t\t\tstd::vector<uint64_t> locatorKeys;\n",
         "\t\t\tpositionPerBucket[thread].resize(vecPos);\n"
         "\t\t\tGA_RANGE_POP();\n"
         "\t\t\tif (GaIndex::mode() != GaIndex::Original)\n\t\t\t{\n"
         '\t\t\t\tGA_RANGE("index_bucket_build");\n'
         "\t\t\t\tif (GaIndex::buildBucket(buckets[thread], kmerPerBucket[thread], positionPerBucket[thread], thread, minimizerLength)) return;\n"
         "\t\t\t}\n"
         '\t\t\tGA_RANGE_PUSH("index_bucket_build");\n'
         "\t\t\t{\n\t\t\t\tstd::vector<uint64_t> locatorKeys;\n"),
        ("\t\t\t\t};\n\t\t\t}\n\t\t});\n\t}\n\n\tfor (size_t i = 0; i < threads.size(); i++)\n",
         "\t\t\t\t};\n\t\t\t}\n\t\t\tGA_RANGE_POP();\n\t\t});\n\t}\n\n\tfor (size_t i = 0; i < threads.size(); i++)\n"),
        # Applied after the bucket-build anchor above (which needs the original two resize lines).
        ("\t\t\tkmerPerBucket[thread].resize(vecPos);\n\t\t\tpositionPerBucket[thread].resize(vecPos);\n\t\t\tGA_RANGE_POP();\n",
         "\t\t\tif (gaGenerated) vecPos = kmerPerBucket[thread].size();\n"
         "\t\t\tkmerPerBucket[thread].resize(vecPos);\n\t\t\tpositionPerBucket[thread].resize(vecPos);\n\t\t\tGA_RANGE_POP();\n"
         "\t\t\tGaMinimizer::afterUpstream(thread, kmerPerBucket[thread], positionPerBucket[thread]);\n"),
        # G8 (A2): explicit end of the GPU index work once every bucket thread has joined (no call counting).
        ("\tfor (size_t i = 0; i < threads.size(); i++)\n\t{\n\t\tthreads[i].join();\n\t}\n\tthreads.clear();\n}\n",
         "\tfor (size_t i = 0; i < threads.size(); i++)\n\t{\n\t\tthreads[i].join();\n\t}\n\tthreads.clear();\n\tGaIndex::finish();\n}\n"),
        ("void MinimizerSeeder::initMaxCount(double keepLeastFrequentFraction)\n{\n",
         'void MinimizerSeeder::initMaxCount(double keepLeastFrequentFraction)\n{\n\tGA_RANGE("index_frequencies");\n'),
    ])
    patch(build / "makefile", [
        ("_OBJ = Aligner.o ", "_OBJ = GpuIndex.o GpuMinimizer.o Aligner.o "),
        ("_DEPS = vg.pb.h ", "_DEPS = GaIndexAlt.h GpuIndex.h GaMinimizer.h GpuMinimizer.h GaNvtx.h vg.pb.h "),
        ("CPPFLAGS+=`pkg-config --cflags zlib`/bamtools\n",
         "CPPFLAGS+=`pkg-config --cflags zlib`/bamtools\nCPPFLAGS += $(GA_EXTRA_CPPFLAGS)\n"),
        ("$(BINDIR)/GraphAligner: ",
         "LINKFLAGS += $(CUDA_LIBDIR)/libcudart_static.a -ldl -lrt\n\n"
         "$(ODIR)/GpuIndex.o: $(SRCDIR)/GpuIndex.cu $(SRCDIR)/GpuIndex.h\n"
         "\t$(NVCC) -c -o $@ $< $(NVCCFLAGS)\n\n"
         "$(ODIR)/GpuMinimizer.o: $(SRCDIR)/GpuMinimizer.cu $(SRCDIR)/GpuMinimizer.h\n"
         "\t$(NVCC) -c -o $@ $< $(NVCCFLAGS)\n\n"
         "$(BINDIR)/GraphAligner: "),
    ])


if __name__ == "__main__":
    main()
