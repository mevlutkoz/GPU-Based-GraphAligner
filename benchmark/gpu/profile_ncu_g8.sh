#!/usr/bin/env bash
# G8: Nsight Compute on the g8n profiling build (glibc malloc, same sources as runs/gpu-build-g8n), full graph, t20.
# After the reboot of 19 Dec the driver allows counters for users (RmProfilingAdminOnly=0), so no sudo.
# Two runs (each stops the application with --kill after the requested launches):
#   minimizer: count (stripedKernel<.., false>), emit (bitmapEmitKernel) and packRunsKernel of a few chunks;
#   index: every kernel of the first GPU buckets (unpack, CUB radix sort / RLE / select, MPHF levels, scatter, place).
# Usage: bash gpu/profile_ncu_g8.sh [minimizer|index]...
set -uo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../.." && pwd)
binary="$root/benchmark/runs/gpu-build-prof-g8n/GraphAligner.gpu"
ncu="${NCU:-/home/ubuntu/.local/nsight-compute-2025.2.1/ncu}"
base="$root/benchmark/runs/gpu-profile/ncu-g8n"
export GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_INDEXEXTRA_MODE=fast
cd "$root"
for what in ${*:-minimizer index}; do
  out="$base-$what"; mkdir -p "$out"
  sha256sum "$binary" > "$out/binary.sha256"
  case $what in
    minimizer) filter='regex:stripedKernel|bitmapEmitKernel|packRunsKernel'; skip=6; count=9 ;;
    # the minimizer chunks also use CUB upsweep/downsweep radix sort and DeviceScan (bucket partition), so the index filter
    # names the Onesweep sort the index uses and leaves DeviceScan out (in-place inclusive scan, small)
    index) filter='regex:unpackKernel|histogramKernel|unpackFlagKernel|packKernel|iotaKernel|mphf|andNotKernel|popcountKernel|levelTotalKernel|scatterCountsKernel|segmentHeadKernel|placeKernel|Onesweep|DeviceRadixSortHistogram|DeviceRadixSortExclusiveSum|DeviceRle|RunLength|DeviceSelect|DeviceCompact'; skip=0; count=120 ;;
    # the kernels after the sort in one bucket (index-120 ends inside the MPHF levels of the first bucket)
    index2) filter='regex:mphfRankKernel|mphfFinalKernel|scatterCountsKernel|segmentHeadKernel|placeKernel|packKernel|DeviceRle|RunLength|DeviceReduceByKey'; skip=0; count=16 ;;
    # the counting pass is one launch over the whole stream (~0.6 s); may hit the display watchdog under replay
    count) filter='regex:stripedKernel'; skip=0; count=1 ;;
  esac
  start=$(date +%s)
  "$ncu" --set full --import-source yes --kernel-name "$filter" --launch-skip $skip --launch-count $count --kill yes \
      -o "$out/profile" -f \
      taskset --cpu-list 0-19 "$binary" -g hprc-v2.0-mc-chm13.sv.gfa.gz -f data/HG00096/HG00096.chr22-20000001-20100000.fa.gz \
      -a "$out/alignment.gaf" -x vg -t 20 > "$out/ncu.log" 2>&1
  echo "ncu exit status $? (non-zero expected after --kill) seconds=$(( $(date +%s) - start ))" >> "$out/ncu.log"
  LC_ALL=C "$ncu" --import "$out/profile.ncu-rep" --page details --csv > "$out/details.csv" 2> "$out/import.err"
  LC_ALL=C "$ncu" --import "$out/profile.ncu-rep" --page raw --csv > "$out/raw.csv" 2>> "$out/import.err"
  echo "$what: $(tail -1 "$out/ncu.log")"
done
