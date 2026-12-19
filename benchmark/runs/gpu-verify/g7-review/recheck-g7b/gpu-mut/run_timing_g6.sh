#!/usr/bin/env bash
# G5+G6 timing series. One binary (runs/gpu-build-g6b, jemalloc build), modes interleaved per repetition:
#   original  upstream everything (control vs the CPU archive and earlier series)
#   g4-cpu    GPU index + GPU minimizers + fast graph build (the G4 configuration)
#   g6-fast   g4-cpu + fast GFA loading (G5) + parallel node offsets / frequencies (G6)
set -euo pipefail
cd "$(dirname "$0")/.."
B=runs/gpu-build-g6b/GraphAligner.gpu
O=runs/gpu-timing-g6
M=gpu/matrices/timing.json
for rep in 1 2 3; do
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/original --mode original --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/g4-cpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/g6-fast --mode gpu --minimizer-mode gpu --graphbuild-mode cpu \
      --gfaload-mode fast --indexextra-mode fast --repetitions $rep
done
