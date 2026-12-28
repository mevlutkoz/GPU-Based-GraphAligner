#!/usr/bin/env bash
# G9 (D5): reported M7 (g8n), the new CPU alignment and the GPU alignment in one interleaved series, 3 repetitions, about 45 minutes.
# Strictly serial. PCIe is checked before and after every run (a run that ends on a degraded link is not used); the series stops if it is degraded and continues where it stopped when started again.
# GAF comparison is done afterwards (gpu/check_dp_runs.py). Exit: 3 PCIe degraded, 1 failed run.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
O=${1:-runs/gpu-dp-d5final}; mkdir -p $O
unset GA_ALIGN_MODE GA_ALIGN_NODE GA_ALIGN_VERIFY GA_ALIGN_GPU ${!GA_DP_@}
declare -A BIN=([M7]=gpu-build-g8n [cpu]=gpu-build-g9-dpgpu5 [gpu]=gpu-build-g9-dpgpu5)
sha256sum runs/${BIN[M7]}/GraphAligner.gpu runs/${BIN[gpu]}/GraphAligner.gpu gpu/matrices/dp_d1.json gpu/run_gpu.py gpu/run_dp_d5final.sh > $O/inputs.now
if [ -e $O/inputs.sha256 ]; then cmp -s $O/inputs.now $O/inputs.sha256 || { echo "binaries, matrix or scripts changed since the series was started"; exit 2; }; fi
mv $O/inputs.now $O/inputs.sha256
# settle: load below 1.0 (at most 10 minutes), then warm the page cache so the first run is not penalised
for _ in $(seq 60); do awk '{exit !($1 < 1.0)}' /proc/loadavg && break; sleep 10; done
echo "start load $(cat /proc/loadavg) $(date +%T)" | tee -a $O/order.log
python3 - <<'P'
import json, pathlib
for name in ("inputs/manifest.json", "inputs/genome_sample_manifest.json"):
    def walk(v):
        if isinstance(v, dict): [walk(x) for x in v.values()]
        elif isinstance(v, list): [walk(x) for x in v]
        elif isinstance(v, str):
            for base in (pathlib.Path("."), pathlib.Path(".."), pathlib.Path("inputs")):
                p = base / v
                if v and p.is_file():
                    with p.open("rb") as f:
                        while f.read(1 << 24): pass
                    return
    p = pathlib.Path(name)
    if p.exists(): walk(json.loads(p.read_text()))
P
link() { gpu/test/pcie/pcie_bw 256 32 1 | grep "kind=cudaMallocHost dir=h2d" | grep -o "best_gbps=[0-9.]*" | cut -d= -f2; }
healthy() { awk -v g="${1:-0}" 'BEGIN{exit !(g >= 20)}'; }
run() { # kind rep workload
  local out=$O/$3-$1-r$2
  [ -e $out/done ] && return
  [ -e $out ] && mv $out $out.incomplete-$(date +%s)
  local g after; g=$(link)
  healthy "$g" || { echo "PCIe degraded ($g), stopping before $3 $1 r$2" | tee -a $O/order.log; exit 3; }
  local env=(X=1); [ $1 != M7 ] && env=(GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast); [ $1 = gpu ] && env+=(GA_ALIGN_GPU=448)
  env "${env[@]}" python3 gpu/run_gpu.py --binary runs/${BIN[$1]}/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads $3 --repetitions 1 --output $out > $out.stdout 2>&1
  local r=$? n; n=$(cat $out/*/graphaligner.log 2>/dev/null | grep -c "^GPUDPHOST on_gpu=[1-9]")
  if [ $1 = gpu ]; then [ "$n" = 1 ] || r=90; grep -q "GPUDP error" $out/*/graphaligner.log && r=91; else [ "$n" = 0 ] || r=92; fi
  echo "$3 $1 r$2 rc=$r pcie=$g $(date +%T)" | tee -a $O/order.log
  [ $r -eq 0 ] || exit 1
  after=$(link)
  healthy "$after" || { echo "PCIe degraded during $3 $1 r$2 ($after), run not used" | tee -a $O/order.log; mv $out $out.degraded-$(date +%s); exit 3; }
  touch $out/done
}
order=("" "M7 cpu gpu" "gpu M7 cpu" "cpu gpu M7")
for r in 1 2 3; do for w in chr22-1536 full-339 genome-4000; do for k in ${order[$r]}; do run $k $r $w; done; done; done
echo "finished $(date +%T)" | tee -a $O/order.log
