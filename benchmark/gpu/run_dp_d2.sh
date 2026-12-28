#!/usr/bin/env bash
# D2 order experiment (profile/D2Order.h). Correctness only, no timing claims; the PCIe check is off (alignment runs on the CPU).
# Usage: run_dp_d2.sh <workload> <output dir> <label:tie:wave>...
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
w=$1; O=$2; shift 2; mkdir -p "$O"
case $w in chr22-1536|full-339) R=runs/gpu-final-main/M1/$w-all-t20-r01;; genome-4000) R=runs/genome-sample/series/M1/$w-all-t20-r01;; *) exit 2;; esac
[ -e "$R/alignment.gaf" ] && R=$R/alignment.gaf || R=$R/alignment.gaf.gz
for spec in "$@"; do
  IFS=: read -r label tie wave <<< "$spec"
  GRAPHALIGNER_D0_TSV=$PWD/$O/$w-$label.tsv GA_D2_TIE=$tie GA_D2_WAVE=$wave python3 gpu/run_gpu.py --binary runs/gpu-build-g9-d2/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads "$w" --repetitions 1 --min-pcie-gbps 0 --output "$O/$label" > "$O/$w-$label.stdout" 2>&1
  rc=$?; g=$(ls "$O/$label/$w"-all*/alignment.gaf)
  diff=$(python3 compare_gaf.py "$R" "$g" --require-exact); grc=$?
  echo "$w $label tie=$tie wave=$wave run_rc=$rc gaf_rc=$grc $(echo "$diff" | grep -E 'exact_common|only_rows|affected' | tr -d ' \n')" | tee -a "$O/results.txt"
done
