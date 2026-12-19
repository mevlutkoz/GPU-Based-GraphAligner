#!/usr/bin/env bash
# Build the GpuIndex unit test (GpuIndex.cu + reference BooPHF.h from the pinned upstream submodule).
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../../.." && pwd)
cuda="$root/.graphaligner-cuda-env"
out=${1:-$here/bin}
mkdir -p "$out"
cxx="$cuda/bin/x86_64-conda-linux-gnu-g++"
"$cuda/bin/nvcc" -O3 -std=c++17 -arch=sm_86 -lineinfo -ccbin "$cxx" -c -o "$out/GpuIndex.o" "$here/../src/GpuIndex.cu"
"$cxx" -O2 -std=c++17 -I"$here/../src" -I"$root/GraphAligner/BBHash" -c -o "$out/test_gpu_index.o" "$here/test_gpu_index.cpp"
"$cxx" -o "$out/test_gpu_index" "$out/test_gpu_index.o" "$out/GpuIndex.o" "$cuda/lib/libcudart_static.a" -ldl -lrt -lpthread
echo "$out/test_gpu_index"
