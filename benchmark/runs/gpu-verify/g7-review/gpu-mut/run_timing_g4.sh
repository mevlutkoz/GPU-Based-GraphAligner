#!/usr/bin/env bash
# G4 timing series (fast graph build, CPU). One binary (runs/gpu-build-g4b, jemalloc build), modes interleaved
# per repetition so that slow drift does not bias one mode:
#   original      upstream everything (control, compared with M6/S7 and the CPU archive)
#   min-gpu       G3 configuration: GPU index + GPU minimizer generation, upstream graph build
#   g4-cpu        min-gpu + fast multi-threaded graph build (GA_GRAPHBUILD_MODE=cpu)
set -euo pipefail
cd "$(dirname "$0")/.."
B=runs/gpu-build-g4b/GraphAligner.gpu
O=runs/gpu-timing-g4
M=gpu/matrices/timing.json
for rep in 1 2 3; do
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/original --mode original --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/min-gpu --mode gpu --minimizer-mode gpu --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/g4-cpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --repetitions $rep
done
