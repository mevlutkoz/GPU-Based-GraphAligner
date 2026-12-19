#!/usr/bin/env bash
# Nsight Compute profile of the G3 minimizer generation kernels on the full graph (profiling build, glibc malloc).
# The driver restricts GPU performance counters to root (RmProfilingAdminOnly=1), so run with sudo:
#   sudo bash benchmark/gpu/profile_ncu.sh
# The GPU also drives the display (Xorg), so the driver enforces a kernel run-time limit (kernelExecTimeoutEnabled=1).
# The 1.08 s counting kernel exceeds it under --set full replay (LaunchFailed, runs/gpu-profile/ncu-attempt-watchdog),
# so it is skipped (--launch-skip 1). The emit kernel is the same code (kEmit=true) on ~36 ms chunks.
# Profiles the next 16 matching launches (two chunks: scan, emit kernel, radix sort partition, two pack kernels),
# then terminates the application (--kill yes). Default clock control (base clocks).
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../.." && pwd)
out="$root/benchmark/runs/gpu-profile/ncu-full339-t20-mingpu"
binary="$root/benchmark/runs/gpu-build-prof-g3/GraphAligner.gpu"
# ncu fails with LibraryNotLoaded when installed under a non-ASCII path (Masaüstü); use an ASCII-path copy.
ncu="${NCU:-/home/ubuntu/.local/nsight-compute-2025.2.1/ncu}"
mkdir -p "$out"
sha256sum "$binary" > "$out/binary.sha256"
cd "$root"
GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu "$ncu" --set full --import-source yes \
    --kernel-name 'regex:minimizerKernel|packRunsKernel|RadixSort|DeviceScan' --launch-skip 1 --launch-count 16 --kill yes \
    -o "$out/profile" -f \
    taskset --cpu-list 0-19 "$binary" -g hprc-v2.0-mc-chm13.sv.gfa.gz -f data/HG00096/HG00096.chr22-20000001-20100000.fa.gz \
    -a "$out/alignment.gaf" -x vg -t 20 > "$out/ncu.log" 2>&1 || echo "ncu exit status $? (expected non-zero after --kill)" >> "$out/ncu.log"
"$ncu" --import "$out/profile.ncu-rep" --page details --csv > "$out/details.csv"
"$ncu" --import "$out/profile.ncu-rep" --page raw --csv > "$out/raw.csv"
if [ -n "${SUDO_UID:-}" ]; then chown -R "$SUDO_UID:$SUDO_GID" "$out"; fi
ls -l "$out"
