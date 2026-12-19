#!/usr/bin/env bash
# Nsight Systems timeline of the profiling build (glibc malloc + NVTX ranges), same command line as run_cpu.py.
# Usage: profile_nsys.sh <name> <graph> <reads> <threads> <cpus> [mode]
# Optional environment: GA_PROFILE_BINARY (default runs/gpu-build-prof); GA_MINIMIZER_MODE, GA_GRAPHBUILD_MODE,
# GA_GFALOAD_MODE, GA_INDEXEXTRA_MODE are passed through (default original).
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../.." && pwd)
name=$1; graph=$2; reads=$3; threads=$4; cpus=$5; mode=${6:-gpu}
out="$root/benchmark/runs/gpu-profile/$name"
mkdir -p "$out"
binary="${GA_PROFILE_BINARY:-$root/benchmark/runs/gpu-build-prof/GraphAligner.gpu}"
minmode="${GA_MINIMIZER_MODE:-original}"
gbmode="${GA_GRAPHBUILD_MODE:-original}"; glmode="${GA_GFALOAD_MODE:-original}"; iemode="${GA_INDEXEXTRA_MODE:-original}"
nsys="$root/.graphaligner-nsys-env/bin/nsys"
sha256sum "$binary" > "$out/binary.sha256"
echo "GA_INDEX_MODE=$mode GA_MINIMIZER_MODE=$minmode GA_GRAPHBUILD_MODE=$gbmode GA_GFALOAD_MODE=$glmode GA_INDEXEXTRA_MODE=$iemode threads=$threads cpus=$cpus" > "$out/settings.txt"
cd "$root"
GA_INDEX_MODE=$mode GA_MINIMIZER_MODE=$minmode GA_GRAPHBUILD_MODE=$gbmode GA_GFALOAD_MODE=$glmode GA_INDEXEXTRA_MODE=$iemode \
    GA_GRAPHBUILD_VERIFY=0 GA_GFALOAD_VERIFY=0 GA_INDEXEXTRA_VERIFY=0 "$nsys" profile --trace=cuda,nvtx --sample=none --cpuctxsw=none \
    -o "$out/profile" --force-overwrite true \
    taskset --cpu-list "$cpus" "$binary" -g "$graph" -f "$reads" -a "$out/alignment.gaf" -x vg -t "$threads" \
    > "$out/graphaligner.log" 2>&1
"$nsys" stats --force-export=true --format csv --output "$out/stats" \
    --report nvtx_sum,cuda_gpu_kern_sum,cuda_gpu_mem_time_sum,cuda_gpu_mem_size_sum,cuda_api_sum "$out/profile.nsys-rep" > /dev/null
ls "$out"
