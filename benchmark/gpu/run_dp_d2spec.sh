#!/usr/bin/env bash
# D2 part 2: hit rate of speculative node calculations. No timing claims. Usage: run_dp_d2spec.sh <workload> <slack>...
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
w=$1; shift; O=runs/gpu-dp-d2spec; mkdir -p $O
case $w in genome-4000) R=runs/genome-sample/series/M1/$w-all-t20-r01;; *) R=runs/gpu-final-main/M1/$w-all-t20-r01;; esac
[ -e "$R/alignment.gaf" ] && R=$R/alignment.gaf || R=$R/alignment.gaf.gz
for slack in "$@"; do
  GRAPHALIGNER_D0_TSV=$PWD/$O/$w-s$slack.tsv GA_D2_SPEC=1 GA_D2_SLACK=$slack python3 gpu/run_gpu.py --binary runs/gpu-build-g9-d2spec/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads "$w" --repetitions 1 --min-pcie-gbps 0 --output "$O/s$slack" > "$O/$w-s$slack.stdout" 2>&1
  rc=$?; python3 compare_gaf.py "$R" "$O/s$slack/$w-all-t20-r01/alignment.gaf" --require-exact > /dev/null; grc=$?
  echo "$w slack=$slack run_rc=$rc gaf_rc=$grc $(python3 -B profile/summarize_d2spec.py $O/$w-s$slack.tsv)" | tee -a $O/results.txt
done
