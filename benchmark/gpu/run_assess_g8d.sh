#!/usr/bin/env bash
# G8 Aşama D: minimizer kernel variants on full-339 t20 (verification off), interleaved, strictly serial.
set -u
B=$(cd -- "$(dirname -- "$0")/.." && pwd)
BIN=$B/runs/gpu-build-g8d/GraphAligner.gpu
OUT=$B/runs/gpu-assess-g8d
M=$B/gpu/matrices/full339_t20_once.json
COMMON="--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --gpumin-pipeline overlap --gpuidx-cache 1"
for rep in 1 2; do
  for v in g7 striped bitmap; do
    echo "=== $v r$rep $(date +%T)"
    python3 "$B/gpu/run_gpu.py" --binary "$BIN" --matrix "$M" --output "$OUT/$v-r$rep" $COMMON --gpumin-kernel $v > "$OUT/$v-r$rep.stdout" 2>&1
    echo "rc=$?"
  done
done
