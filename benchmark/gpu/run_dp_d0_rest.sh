#!/usr/bin/env bash
# D0 timing-build profiles that run_dp_d0d1.sh could not start (output directory already held the chr22 run's metadata). New directory.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
while pgrep -f "gpu/run_dp_d0d1.sh" > /dev/null; do sleep 20; done
grep -q "^=== done" runs/gpu-dp-d1/order.log || { echo "D1 series did not finish"; exit 2; }
O=runs/gpu-dp-d0; rc=0
for w in full-339 genome-4000; do
  GRAPHALIGNER_D0_TSV=$PWD/$O/tsv/$w.tsv python3 gpu/run_gpu.py --binary runs/gpu-build-g9-d0/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads $w --repetitions 1 --output $O/time-full > $O/time-full-$w.stdout 2>&1
  r=$?; echo "$w rc=$r $(date +%T)"; [ $r -ne 0 ] && rc=1
done
tail -5 runs/gpu-dp-d1/order.log; exit $rc
