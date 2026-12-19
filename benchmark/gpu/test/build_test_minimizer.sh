#!/usr/bin/env bash
# Build the GpuMinimizer unit test. The reference generator is extracted verbatim from the pinned upstream source.
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../../.." && pwd)
cuda="$root/.graphaligner-cuda-env"
out=${1:-$here/bin}
mkdir -p "$out"
cxx="$cuda/bin/x86_64-conda-linux-gnu-g++"
python3 - "$root/GraphAligner/src/MinimizerSeeder.cpp" "$out/upstream_minimizers.inc" <<'PY'
import sys
text = open(sys.argv[1], encoding="utf-8").read().replace("\r\n", "\n")
begin = text.index("size_t charToInt(char c)")
end = text.index("#ifndef EXTRACORRECTNESSASSERTIONS")
open(sys.argv[2], "w").write("// Extracted verbatim from GraphAligner/src/MinimizerSeeder.cpp\n" + text[begin:end])
PY
"$cuda/bin/nvcc" -O3 -std=c++17 -arch=sm_86 -lineinfo -ccbin "$cxx" -c -o "$out/GpuMinimizer.o" "$here/../src/GpuMinimizer.cu"
"$cxx" -O2 -std=c++17 -I"$here/../src" -I"$out" -c -o "$out/test_gpu_minimizer.o" "$here/test_gpu_minimizer.cpp"
"$cxx" -o "$out/test_gpu_minimizer" "$out/test_gpu_minimizer.o" "$out/GpuMinimizer.o" "$cuda/lib/libcudart_static.a" -ldl -lrt -lpthread
echo "$out/test_gpu_minimizer"
