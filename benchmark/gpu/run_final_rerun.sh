#!/usr/bin/env bash
# Rerun of the final-matrix runs taken while the PCIe link was stuck at Gen1 (20 Dec, from ~01:23):
#   main: M4 repetition 3 (all workloads), M5 repetition 3 of full-339 (t8, t20)  -> runs/gpu-final-main-rerun
#   scaling: the whole series                                                  -> runs/gpu-final-scaling2
# The degraded originals stay in runs/gpu-final-main and runs/gpu-final-scaling (excluded by summarize_final.py).
# Historical (ran 20 Dec 20:31-21:06). Exit status (G8 post-review): 3 on a failed PCIe check, 1 if any step failed.
set -uo pipefail
cd "$(dirname "$0")/.."
B=runs/gpu-build-g8n/GraphAligner.gpu
O=runs/gpu-final-main-rerun
mkdir -p "$O"
failed=0
check() {
  local gbps; gbps=$(gpu/test/pcie/pcie_bw 256 32 1 2>&1 | grep "kind=cudaMallocHost dir=h2d" | grep -o "best_gbps=[0-9.]*" | cut -d= -f2)
  echo "pcie_check $(date +%T) h2d_best_gbps=${gbps:-none}" | tee -a "$O/order.log"
  python3 -c "import sys; sys.exit(0 if float(sys.argv[1] or 0) >= 20 else 1)" "${gbps:-0}" || { echo "PCIe degraded, stopping" | tee -a "$O/order.log"; exit 3; }
}
check
python3 gpu/run_gpu.py --binary $B --mode gpu --minimizer-mode cpu --matrix gpu/matrices/final_main.json --output $O/M4 \
    --repetition-from 3 --repetitions 3 > "$O/M4-r3.stdout" 2>&1; rc=$?; echo "M4 r3 rc=$rc $(date +%T)" | tee -a "$O/order.log"; [ $rc -ne 0 ] && failed=1
check
python3 gpu/run_gpu.py --binary $B --mode gpu --minimizer-mode gpu --matrix gpu/matrices/final_main.json --output $O/M5 \
    --workloads full-339 --repetition-from 3 --repetitions 3 > "$O/M5-r3.stdout" 2>&1; rc=$?; echo "M5 r3 rc=$rc $(date +%T)" | tee -a "$O/order.log"; [ $rc -ne 0 ] && failed=1
OUT_OVERRIDE=runs/gpu-final-scaling2 bash gpu/run_final_matrix.sh scaling
rc=$?; [ $rc -eq 3 ] && exit 3; [ $rc -ne 0 ] && failed=1
exit $failed
