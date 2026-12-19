#!/usr/bin/env bash
# G3 (GPU minimizer generation) validation series on chr22-384 (t1, t4, t20) + W05, binary runs/gpu-build-g3.
# Every bucket: multiset equality with the upstream generator (MINVERIFY), stream check (MINSTREAMCHECK),
# GPU = CPU generator element-wise (MINORDER), index build equal to upstream (IDXVERIFY).
set -euo pipefail
cd "$(dirname "$0")/.."
B=runs/gpu-build-g3/GraphAligner.gpu
M=gpu/matrices/verify_chr22.json
O=runs/gpu-verify
python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/m0-original --mode original
python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/m1-mincpu-idxcpu-verify --mode cpu --verify --minimizer-mode cpu --minimizer-verify
python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/m2-mingpu-idxgpu-verify --mode gpu --verify --minimizer-mode gpu --minimizer-verify
python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/m3-mingpu-idxoriginal-verify --mode original --minimizer-mode gpu --minimizer-verify
python3 gpu/run_gpu.py --binary $B --matrix $M --output $O/m4-mingpu-multichunk-verify --mode gpu --verify --minimizer-mode gpu --minimizer-verify --max-chunk-records 1000000
GA_INDEX_MODE=gpu GA_INDEX_VERIFY=1 GA_MINIMIZER_MODE=gpu GA_MINIMIZER_VERIFY=1 python3 validate_synthetic.py --binary $B --output $O/m5-w05-mingpu
