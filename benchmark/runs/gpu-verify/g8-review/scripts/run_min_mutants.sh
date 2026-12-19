#!/usr/bin/env bash
# Minimizer mutants: build the unit test for each, run it with every kernel variant (serial).
set -u
RV=/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-verify/g8-review
cd $RV
for m in "$@"; do
  python3 scripts/make_mutant.py pristine/gpu mut/$m/gpu $m > /dev/null || { echo "$m APPLY_FAILED"; continue; }
  bash scripts/build_tests.sh mut/$m/gpu mut/$m/bin min > mut/$m/build.log 2>&1 || { echo "$m BUILD_FAILED"; continue; }
  for v in g7 striped bitmap; do
    start=$(date +%s)
    timeout 600 env GA_GPUMIN_KERNEL=$v mut/$m/bin/test_gpu_minimizer > mut/$m/test-$v.log 2>&1; rc=$?
    echo "$m kernel=$v rc=$rc ok=$(grep -c 'result=OK' mut/$m/test-$v.log) fail=$(grep -c 'result=FAIL' mut/$m/test-$v.log) last=[$(tail -1 mut/$m/test-$v.log | cut -c1-120)] s=$(( $(date +%s) - start ))" | tee -a $RV/mutants-min.txt
  done
done
