#!/usr/bin/env bash
# G9 D0 + D1 (gpu/DP_PLAN.md). Strictly serial. Same M7 stage modes everywhere; only the host compiler flags of the binary differ.
#   D0: per-job DP profile (instrumented, not a timing result); D0 counts build: chr22 and full-339 only
#   D1: M7 (g8n, upstream flags) / M7n (g8n-native) / nd (-DNDEBUG) / ndn (-DNDEBUG -march=native), interleaved, 3 repetitions
# Exit: 3 PCIe degraded, 1 any failed run.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
O0=runs/gpu-dp-d0; O1=${1:-runs/gpu-dp-d1}
[ -e "$O1" ] && { echo "$O1 exists"; exit 2; }
mkdir -p "$O1" "$O0/tsv"
M=gpu/matrices/dp_d1.json
COMMON="--mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix $M --extra-inputs inputs/genome_sample_manifest.json"
declare -A BIN=([M7]=gpu-build-g8n [M7n]=gpu-build-g8n-native [nd]=gpu-build-g9-ndebug [ndn]=gpu-build-g9-ndebug-native [d0]=gpu-build-g9-d0 [counts]=gpu-build-g9-d0counts)
for b in "${BIN[@]}"; do sha256sum "runs/$b/GraphAligner.gpu"; done > "$O1/inputs.sha256"
sha256sum "$M" gpu/run_dp_d0d1.sh gpu/run_gpu.py >> "$O1/inputs.sha256"
failed=""
run() { # label repetition workload output
  local gbps; gbps=$(gpu/test/pcie/pcie_bw 256 32 1 2>&1 | grep "kind=cudaMallocHost dir=h2d" | grep -o "best_gbps=[0-9.]*" | cut -d= -f2)
  python3 -c "import sys; sys.exit(0 if float(sys.argv[1] or 0) >= 20 else 1)" "${gbps:-0}" || { echo "PCIe degraded ($gbps), stopping" | tee -a "$O1/order.log"; exit 3; }
  python3 gpu/run_gpu.py --binary "runs/${BIN[$1]}/GraphAligner.gpu" $COMMON --workloads "$3" --output "$4" --repetition-from "$2" --repetitions "$2" > "$4-$3-r$2.stdout" 2>&1
  local rc=$?; [ $rc -ne 0 ] && failed="$failed $1/$3/r$2(rc=$rc)"
  echo "$1 $3 r$2 rc=$rc pcie=$gbps $(date +%T)" | tee -a "$O1/order.log"
}
for w in full-339 genome-4000; do export GRAPHALIGNER_D0_TSV=$PWD/$O0/tsv/$w.tsv; run d0 1 $w "$O0/time"; done
for w in chr22-1536 full-339; do export GRAPHALIGNER_D0_TSV=$PWD/$O0/tsv/$w-counts.tsv; run counts 1 $w "$O0/counts"; done
unset GRAPHALIGNER_D0_TSV
for rep in 1 2 3; do
  order=$(python3 -c "import random,sys; m='M7 M7n nd ndn'.split(); random.Random(int(sys.argv[1])).shuffle(m); print(*m)" $rep)
  echo "=== rep $rep order $order" | tee -a "$O1/order.log"
  for w in chr22-1536 full-339 genome-4000; do for m in $order; do run "$m" "$rep" "$w" "$O1/$m"; done; done
done
echo "=== done failed:${failed:- none}" | tee -a "$O1/order.log"
[ -z "$failed" ]
