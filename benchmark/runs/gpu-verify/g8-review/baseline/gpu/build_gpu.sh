#!/usr/bin/env bash
# Build GraphAligner.gpu: upstream 3c048f2 + GaIndexAlt.h (original/cpu/gpu index modes) + GpuIndex.cu.
set -euo pipefail

gpu_dir=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$gpu_dir/../.." && pwd)
upstream="$root/GraphAligner"
prefix="$root/.graphaligner-build-env"
cuda="$root/.graphaligner-cuda-env"
output=${1:?Specify an output directory}
mkdir -p "$output"
output=$(realpath "$output")
build=$(mktemp -d "${TMPDIR:-/tmp}/moolut-gpu-build.XXXXXXXX")

cp -a "$upstream/src" "$build/src"
cp "$upstream/makefile" "$build/"
cp "$gpu_dir/src/GpuIndex.h" "$gpu_dir/src/GpuIndex.cu" "$gpu_dir/src/GaIndexAlt.h" "$gpu_dir/src/GaNvtx.h" "$gpu_dir/src/GaMinimizer.h" "$gpu_dir/src/GpuMinimizer.h" "$gpu_dir/src/GpuMinimizer.cu" "$gpu_dir/src/GaTiming.h" "$gpu_dir/src/GaGraphBuild.h" "$gpu_dir/src/GaGfaLoad.h" "$gpu_dir/src/GaIndexExtra.h" "$build/src/"
for component in .git BBHash MEMfinder concurrentqueue cxxopts parallel-hashmap zstr; do
    ln -s "$upstream/$component" "$build/$component"
done
mkdir "$build/obj"
for object in "$upstream"/obj/*.o; do
    case ${object##*/} in
        MinimizerSeeder.o) continue ;;
    esac
    ln -s "$object" "$build/obj/${object##*/}"
done
python3 -B "$gpu_dir/patch_minimizer.py" "$build"
python3 -B "$gpu_dir/patch_graphbuild.py" "$build"
python3 -B "$gpu_dir/patch_gfaload.py" "$build" "$gpu_dir/third_party/isa-l-2.30.0"
python3 -B "$gpu_dir/patch_indexextra.py" "$build"
printf 'GPU staging directory %s\n' "$build"

export PATH="$prefix/bin:$PATH"
export PKG_CONFIG_PATH="$prefix/lib/pkgconfig"
export CPLUS_INCLUDE_PATH="$prefix/include:$prefix/include/bamtools"
export LIBRARY_PATH="$prefix/lib"
compiler="$prefix/bin/x86_64-conda-linux-gnu-c++"
nvcc="$cuda/bin/nvcc"
nvcc_flags="-O3 -std=c++17 -arch=sm_86 -lineinfo -ccbin $cuda/bin/x86_64-conda-linux-gnu-g++"
git -C "$upstream" rev-parse HEAD
git -C "$upstream" status --short
"$compiler" --version | head -1
"$nvcc" --version | tail -2

# NO_JEMALLOC=1: profiling-only variant linked with glibc malloc. NVIDIA's injection libraries
# (libcupti under nsys / compute-sanitizer) free thread-local memory with free(), which crashes inside
# jemalloc (backtrace: je_large_dalloc <- libcupti <- __nptl_deallocate_tsd). GPU code is identical;
# CPU timings of this variant are not comparable with the measured jemalloc binary.
extra_make=()
if [[ "${NO_JEMALLOC:-0}" == 1 ]]; then
    # Profiling build: glibc malloc + NVTX ranges (GaNvtx.h) for Nsight Systems.
    # NVTX3 is header-only; the CUDA env ships it with Nsight Compute.
    nvtx_include=$(dirname "$(dirname "$(find "$cuda" -path '*nvtx/include/nvtx3/nvToolsExt.h' | head -1)")")
    extra_make+=("JEMALLOCFLAGS=" "GA_EXTRA_CPPFLAGS=-DGA_NVTX -I$nvtx_include")
    nvcc_flags="$nvcc_flags -DGA_NVTX -I$nvtx_include"
fi
make -C "$build" -j "${GPU_BUILD_JOBS:-4}" -o obj/AlignerMain.o "CXX=$compiler" "NVCC=$nvcc" "NVCCFLAGS=$nvcc_flags" "CUDA_LIBDIR=$cuda/lib" "${extra_make[@]}" bin/GraphAligner
install -m 0755 "$build/bin/GraphAligner" "$output/GraphAligner.gpu"
mkdir -p "$output/source"
cp "$build/src/MinimizerSeeder.cpp" "$build/src/BigraphToDigraph.cpp" "$build/src/AlignmentGraph.cpp" "$build/src/Aligner.cpp" "$build/src/GaTiming.h" "$build/src/GaGraphBuild.h" "$build/src/GaGfaLoad.h" "$build/src/GaIndexExtra.h" "$build/src/DNAString.h" "$build/src/AlignmentGraph.h" "$build/src/GaIndexAlt.h" "$build/src/GaNvtx.h" "$build/src/GaMinimizer.h" "$build/src/GpuMinimizer.h" "$build/src/GpuMinimizer.cu" "$build/src/GpuIndex.h" "$build/src/GpuIndex.cu" "$build/makefile" "$output/source/"
(cd "$output" && sha256sum GraphAligner.gpu source/* > SHA256SUMS)
cat "$output/SHA256SUMS"
ldd "$output/GraphAligner.gpu"
