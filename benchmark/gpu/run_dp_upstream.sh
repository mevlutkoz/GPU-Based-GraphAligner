#!/usr/bin/env bash
# G9: the untouched upstream binary and the final GPU version in one interleaved series, 3 repetitions, about 1 hour. Same GPU settings and PCIe rules as run_dp_d5final.sh.
# Exit: 3 PCIe degraded, 2 inputs changed on resume, 1 failed run. GAF comparison afterwards with gpu/check_dp_runs.py.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
O=${1:-runs/gpu-dp-upstream}; mkdir -p $O
unset ${!GA_@}
B=runs/gpu-build-g9-dpgpu5/GraphAligner.gpu
sha256sum runs/cpu-baseline/GraphAligner.cpu $B gpu/matrices/dp_d1.json run_cpu.py gpu/run_gpu.py gpu/run_upstream.py gpu/run_dp_upstream.sh > $O/inputs.now
if [ -e $O/inputs.sha256 ]; then cmp -s $O/inputs.now $O/inputs.sha256 || { echo "inputs changed since the series was started"; exit 2; }; fi
mv $O/inputs.now $O/inputs.sha256
for _ in $(seq 60); do awk '{exit !($1 < 1.0)}' /proc/loadavg && break; sleep 10; done
echo "start load $(cat /proc/loadavg) $(date +%T)" | tee -a $O/order.log
link() { gpu/test/pcie/pcie_bw 256 32 1 | grep "kind=cudaMallocHost dir=h2d" | grep -o "best_gbps=[0-9.]*" | cut -d= -f2; }
healthy() { awk -v g="${1:-0}" 'BEGIN{exit !(g >= 20)}'; }
run() { # kind rep workload
  local out=$O/$3-$1-r$2 g=- after=- r
  [ -e $out/done ] && return
  [ -e $out ] && mv $out $out.incomplete-$(date +%s)
  if [ $1 = gpu ]; then
    g=$(link); healthy "$g" || { echo "PCIe degraded ($g), stopping before $3 $1 r$2" | tee -a $O/order.log; exit 3; }
    env GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast GA_ALIGN_GPU=448 python3 gpu/run_gpu.py --binary $B --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads $3 --repetitions 1 --output $out > $out.stdout 2>&1
    r=$?
    [ "$(cat $out/*/graphaligner.log 2>/dev/null | grep -c "^GPUDPHOST on_gpu=[1-9]")" = 1 ] || r=90
    grep -q "GPUDP error" $out/*/graphaligner.log && r=91
    after=$(link)
  else
    python3 gpu/run_upstream.py $3 $out > $out.stdout 2>&1; r=$?
  fi
  echo "$3 $1 r$2 rc=$r pcie=$g/$after $(date +%T)" | tee -a $O/order.log
  [ $r -eq 0 ] || exit 1
  if [ $1 = gpu ] && ! healthy "$after"; then echo "PCIe degraded during $3 r$2, run not used" | tee -a $O/order.log; mv $out $out.degraded-$(date +%s); exit 3; fi
  touch $out/done
}
order=("" "upstream gpu" "gpu upstream" "upstream gpu")
for r in 1 2 3; do for w in chr22-1536 full-339 genome-4000; do for k in ${order[$r]}; do run $k $r $w; done; done; done
echo "finished $(date +%T)" | tee -a $O/order.log
