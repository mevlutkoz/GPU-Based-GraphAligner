#!/usr/bin/env bash
# G8: g8l vs g8n repeated after reboot (PCIe Gen4 restored; gpu-assess-g8n was taken with PCIe stuck at Gen1).
set -u
B=$(cd -- "$(dirname -- "$0")/.." && pwd)
OUT=$B/runs/gpu-assess-g8n2
M=$B/gpu/matrices/full339_t20_once.json
COMMON="--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --gpumin-pipeline overlap --gpuidx-cache 1"
mkdir -p "$OUT"
for rep in 1 2 3; do
  for mode in g8l g8n; do
    echo "=== $mode r$rep $(date +%T)"
    python3 "$B/gpu/run_gpu.py" --binary "$B/runs/gpu-build-$mode/GraphAligner.gpu" --matrix "$M" --output "$OUT/$mode-r$rep" $COMMON > "$OUT/$mode-r$rep.stdout" 2>&1
    echo "rc=$?"
  done
done
echo "=== done $(date +%T)"
