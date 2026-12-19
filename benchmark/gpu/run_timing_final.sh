#!/usr/bin/env bash
# Final timing series (G4-G7). One binary (runs/gpu-build-g7b, jemalloc build), modes interleaved per repetition:
#   original  upstream everything (control vs the CPU archive)
#   g4-cpu    GPU index (G2) + GPU minimizers (G3) + fast graph build (G4); G7 switches off
#   g6-fast   g4-cpu + fast GFA loading (G5) + parallel node offsets / frequencies (G6); G7 switches off
#   g7        g6-fast + overlapped minimizer chunks and device block cache / pinned result slots (G7)
set -euo pipefail
cd "$(dirname "$0")/.."
B=runs/gpu-build-g7b/GraphAligner.gpu
O=runs/gpu-timing-final
M=gpu/matrices/timing.json
OFF="--gpumin-pipeline sync --gpuidx-cache 0"
for rep in 1 2 3; do
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/original --mode original --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/g4-cpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu $OFF --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/g6-fast --mode gpu --minimizer-mode gpu --graphbuild-mode cpu \
      --gfaload-mode fast --indexextra-mode fast $OFF --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/g7 --mode gpu --minimizer-mode gpu --graphbuild-mode cpu \
      --gfaload-mode fast --indexextra-mode fast --gpumin-pipeline overlap --gpuidx-cache 1 --repetitions $rep
done
