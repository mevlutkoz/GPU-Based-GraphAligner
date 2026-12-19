#!/usr/bin/env bash
# chr22-384 validation series for GraphAligner.gpu (t1, t4, t20; every bucket compared with upstream).
set -euo pipefail
cd "$(dirname "$0")/.."
M=gpu/matrices/verify_chr22.json
O=runs/gpu-verify
python3 gpu/run_gpu.py --matrix $M --output $O/c0-original --mode original
python3 gpu/run_gpu.py --matrix $M --output $O/c1-cpu-verify --mode cpu --verify
python3 gpu/run_gpu.py --matrix $M --output $O/c2-gpu-full-verify --mode gpu --verify
GA_GPU_PIPELINE=group python3 gpu/run_gpu.py --matrix $M --output $O/c3-gpu-group-verify --mode gpu --verify
python3 gpu/run_gpu.py --matrix gpu/matrices/verify_chr22_t1_t4.json --output $O/c4-gpu-multibatch-verify --mode gpu --verify --max-records 5000000
