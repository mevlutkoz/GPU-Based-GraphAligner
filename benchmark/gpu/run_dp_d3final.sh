#!/usr/bin/env bash
# Headline comparison after D3: reported M7 (g8n) against the new alignment code, same series, order alternated, 3 repetitions.
# Strictly serial; PCIe checked before every run; GAF comparison only after all timing. Exit: 3 PCIe degraded, 1 failed run or GAF difference.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
O=runs/gpu-dp-d3final; [ -e $O ] && { echo "$O exists"; exit 2; }; mkdir -p $O; rc=0
declare -A BIN=([M7]=gpu-build-g8n [new]=gpu-build-g9-alignnode2)
sha256sum runs/${BIN[M7]}/GraphAligner.gpu runs/${BIN[new]}/GraphAligner.gpu gpu/matrices/dp_d1.json gpu/run_gpu.py gpu/run_dp_d3final.sh > $O/inputs.sha256
# settle: load below 1.0 (at most 10 minutes), then warm the page cache so the first run is not penalised
for _ in $(seq 60); do awk '{exit !($1 < 1.0)}' /proc/loadavg && break; sleep 10; done
echo "start load $(cat /proc/loadavg) $(date +%T)" | tee $O/order.log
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
run() { # mode rep workload
  local g; g=$(gpu/test/pcie/pcie_bw 256 32 1 | grep "kind=cudaMallocHost dir=h2d" | grep -o "best_gbps=[0-9.]*" | cut -d= -f2)
  awk -v g="${g:-0}" 'BEGIN{exit !(g >= 20)}' || { echo "PCIe degraded ($g), stopping" | tee -a $O/order.log; exit 3; }
  local env=(X=1); [ $1 = new ] && env=(GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast)
  env "${env[@]}" python3 gpu/run_gpu.py --binary runs/${BIN[$1]}/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads $3 --repetitions 1 --output $O/$3-$1-r$2 > $O/$3-$1-r$2.stdout 2>&1
  local r=$?; [ $r -eq 0 ] || rc=1
  echo "$3 $1 r$2 rc=$r pcie=$g $(date +%T)" | tee -a $O/order.log
}
for r in 1 2 3; do for w in chr22-1536 full-339 genome-4000; do
  if [ $((r % 2)) = 1 ]; then run M7 $r $w; run new $r $w; else run new $r $w; run M7 $r $w; fi
done; done
for d in $O/*/*/; do
  w=$(basename $d); case $w in genome-4000*) R=runs/genome-sample/series/M1/genome-4000-all-t20-r01;; *) R=runs/gpu-final-main/M1/${w%-r01}-r01;; esac
  [ -e "$R/alignment.gaf" ] && R=$R/alignment.gaf || R=$R/alignment.gaf.gz
  python3 compare_gaf.py "$R" $d/alignment.gaf --require-exact > /dev/null; g=$?; [ $g -eq 0 ] || rc=1
  n=$(grep -c "ALIGN node=fast" $d/graphaligner.log); f=$(grep -o "ALIGN node fallbacks=[0-9]*" $d/graphaligner.log)
  case $d in *-new-*) [ "$n" = 1 ] && [ "$f" = "ALIGN node fallbacks=0" ] || rc=1;; *) [ "$n" = 0 ] || rc=1;; esac
  echo "$d gaf_rc=$g node_mode=$n $f"
done | tee $O/gaf.txt
grep -qv "gaf_rc=0" $O/gaf.txt && rc=1
echo "done rc=$rc" | tee -a $O/order.log; exit $rc
