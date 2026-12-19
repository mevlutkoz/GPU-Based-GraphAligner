#!/usr/bin/env bash
# Build both unit tests from a given gpu/ tree (src/ + test/) into an output dir. Mirrors gpu/test/build_test*.sh,
# but with explicit roots so a copied (mutated) tree can be built without touching benchmark/gpu.
set -euo pipefail
R=/home/ubuntu/Masaüstü/moolut
cuda=$R/.graphaligner-cuda-env
gpu=$(realpath "$1"); out=$2; mkdir -p "$out"; out=$(realpath "$out")
cxx="$cuda/bin/x86_64-conda-linux-gnu-g++"
which=${3:-both}
if [[ $which == both || $which == index ]]; then
"$cuda/bin/nvcc" -O3 -std=c++17 -arch=sm_86 -lineinfo -ccbin "$cxx" -c -o "$out/GpuIndex.o" "$gpu/src/GpuIndex.cu"
"$cxx" -O2 -std=c++17 -I"$gpu/src" -I"$R/GraphAligner/BBHash" -c -o "$out/test_gpu_index.o" "$gpu/test/test_gpu_index.cpp"
"$cxx" -o "$out/test_gpu_index" "$out/test_gpu_index.o" "$out/GpuIndex.o" "$cuda/lib/libcudart_static.a" -ldl -lrt -lpthread
fi
if [[ $which == both || $which == min ]]; then
python3 - "$R/GraphAligner/src/MinimizerSeeder.cpp" "$out/upstream_minimizers.inc" <<'PY'
import sys
text = open(sys.argv[1], encoding="utf-8").read().replace("\r\n", "\n")
begin = text.index("size_t charToInt(char c)")
end = text.index("#ifndef EXTRACORRECTNESSASSERTIONS")
open(sys.argv[2], "w").write("// Extracted verbatim from GraphAligner/src/MinimizerSeeder.cpp\n" + text[begin:end])
PY
"$cuda/bin/nvcc" -O3 -std=c++17 -arch=sm_86 -lineinfo -ccbin "$cxx" -c -o "$out/GpuMinimizer.o" "$gpu/src/GpuMinimizer.cu"
"$cxx" -O2 -std=c++17 -I"$gpu/src" -I"$out" -c -o "$out/test_gpu_minimizer.o" "$gpu/test/test_gpu_minimizer.cpp"
"$cxx" -o "$out/test_gpu_minimizer" "$out/test_gpu_minimizer.o" "$out/GpuMinimizer.o" "$cuda/lib/libcudart_static.a" -ldl -lrt -lpthread
fi
