#!/usr/bin/env bash
# M6 timing series for G3 (GPU minimizer generation). One binary (runs/gpu-build-g3, jemalloc build),
# modes interleaved per repetition so that slow drift does not bias one mode:
#   original      upstream generator + upstream index (control, compared with S7 and the CPU archive)
#   min-original  upstream generator + GPU index (= S7 "gpu" configuration)
#   min-cpu       new generator on the CPU + GPU index (algorithm / data-layout contribution)
#   min-gpu       new generator on the GPU + GPU index
set -euo pipefail
cd "$(dirname "$0")/.."
B=runs/gpu-build-g3/GraphAligner.gpu
O=runs/gpu-timing-g3
M=gpu/matrices/timing.json
for rep in 1 2 3; do
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/original --mode original --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/min-original --mode gpu --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/min-cpu --mode gpu --minimizer-mode cpu --repetitions $rep
  python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/min-gpu --mode gpu --minimizer-mode gpu --repetitions $rep
done
