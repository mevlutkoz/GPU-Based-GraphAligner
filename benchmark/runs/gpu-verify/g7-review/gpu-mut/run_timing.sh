#!/usr/bin/env bash
# S7 timing series: modes interleaved per repetition so that slow drift does not bias one mode.
# full-339 t8 is run for original and gpu only.
set -euo pipefail
cd "$(dirname "$0")/.."
O=runs/gpu-timing
M=gpu/matrices/timing.json
for rep in 1 2 3; do
  python3 gpu/run_gpu.py --matrix $M --output $O/original --mode original --repetitions $rep
  python3 gpu/run_gpu.py --matrix $M --output $O/cpu --mode cpu --repetitions $rep --workers 20
  python3 gpu/run_gpu.py --matrix $M --output $O/gpu --mode gpu --repetitions $rep
done
