#!/usr/bin/env bash
# G8: parallel post-Finalize asserts (g8k) + parallel stream zeroing (g8l) against g8j; full-339 t20, interleaved, serial.
set -u
B=$(cd -- "$(dirname -- "$0")/.." && pwd)
OUT=$B/runs/gpu-assess-g8l
M=$B/gpu/matrices/full339_t20_once.json
COMMON="--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --gpumin-pipeline overlap --gpuidx-cache 1"
mkdir -p "$OUT"
for rep in 1 2 3; do
  for mode in g8j g8l-zeroserial g8l; do
    case $mode in
      g8j) BIN=$B/runs/gpu-build-g8j/GraphAligner.gpu; EXTRA="" ;;
      g8l-zeroserial) BIN=$B/runs/gpu-build-g8l/GraphAligner.gpu; EXTRA="--minstream-zero serial" ;;
      g8l) BIN=$B/runs/gpu-build-g8l/GraphAligner.gpu; EXTRA="" ;;
    esac
    echo "=== $mode r$rep $(date +%T)"
    python3 "$B/gpu/run_gpu.py" --binary "$BIN" --matrix "$M" --output "$OUT/$mode-r$rep" $COMMON $EXTRA > "$OUT/$mode-r$rep.stdout" 2>&1
    echo "rc=$?"
  done
done
echo "=== done $(date +%T)"
