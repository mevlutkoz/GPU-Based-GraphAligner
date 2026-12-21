#!/usr/bin/env bash
# G8 B/C assess: GA_GPUMIN_DEST and GA_GPUIDX_UPLOAD on full-339 t20, verification off, interleaved, strictly serial.
# g7b-ref: last measured binary with the same stage modes (reference); the four g8g modes isolate dest and upload.
set -u
B=$(cd -- "$(dirname -- "$0")/.." && pwd)
OUT=$B/runs/gpu-assess-g8g
M=$B/gpu/matrices/full339_t20_once.json
COMMON="--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --gpumin-pipeline overlap --gpuidx-cache 1"
G8=$B/runs/gpu-build-g8g/GraphAligner.gpu
G7=$B/runs/gpu-build-g7b/GraphAligner.gpu
mkdir -p "$OUT"
for rep in 1 2 3; do
  for mode in g7b-ref zero-sync assign-sync zero-overlap assign-overlap; do
    case $mode in
      g7b-ref) BIN=$G7; EXTRA="" ;;
      zero-sync) BIN=$G8; EXTRA="--gpumin-dest zero --gpuidx-upload sync" ;;
      assign-sync) BIN=$G8; EXTRA="--gpumin-dest assign --gpuidx-upload sync" ;;
      zero-overlap) BIN=$G8; EXTRA="--gpumin-dest zero --gpuidx-upload overlap" ;;
      assign-overlap) BIN=$G8; EXTRA="--gpumin-dest assign --gpuidx-upload overlap" ;;
    esac
    echo "=== $mode r$rep $(date +%T)"
    python3 "$B/gpu/run_gpu.py" --binary "$BIN" --matrix "$M" --output "$OUT/$mode-r$rep" $COMMON $EXTRA > "$OUT/$mode-r$rep.stdout" 2>&1
    echo "rc=$?"
  done
done
echo "=== done $(date +%T)"
