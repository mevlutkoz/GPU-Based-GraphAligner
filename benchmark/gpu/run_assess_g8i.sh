#!/usr/bin/env bash
# G8 assess: scatter without CAS + GA_GPUIDX_PREPARE_SLOTS (g8i) against g8h; full-339 t20, verification off, interleaved.
set -u
B=$(cd -- "$(dirname -- "$0")/.." && pwd)
OUT=$B/runs/gpu-assess-g8i
M=$B/gpu/matrices/full339_t20_once.json
COMMON="--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --gpumin-pipeline overlap --gpuidx-cache 1"
mkdir -p "$OUT"
for rep in 1 2 3; do
  for mode in g8h g8i-p0 g8i-p2 g8i-p4; do
    case $mode in
      g8h) BIN=$B/runs/gpu-build-g8h/GraphAligner.gpu; EXTRA="" ;;
      g8i-p0) BIN=$B/runs/gpu-build-g8i/GraphAligner.gpu; EXTRA="--gpuidx-prepare-slots 0" ;;
      g8i-p2) BIN=$B/runs/gpu-build-g8i/GraphAligner.gpu; EXTRA="--gpuidx-prepare-slots 2" ;;
      g8i-p4) BIN=$B/runs/gpu-build-g8i/GraphAligner.gpu; EXTRA="--gpuidx-prepare-slots 4" ;;
    esac
    echo "=== $mode r$rep $(date +%T)"
    python3 "$B/gpu/run_gpu.py" --binary "$BIN" --matrix "$M" --output "$OUT/$mode-r$rep" $COMMON $EXTRA > "$OUT/$mode-r$rep.stdout" 2>&1
    echo "rc=$?"
  done
done
echo "=== done $(date +%T)"
