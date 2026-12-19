#!/usr/bin/env bash
# GpuIndex mutants: build the index unit test for each and run it (serial). MODE=--quick or empty (full).
set -u
RV=/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-verify/g8-review
cd $RV
for m in "$@"; do
  python3 scripts/make_mutant.py pristine/gpu mut/$m/gpu $m > /dev/null || { echo "$m APPLY_FAILED"; continue; }
  bash scripts/build_tests.sh mut/$m/gpu mut/$m/bin index > mut/$m/build.log 2>&1 || { echo "$m BUILD_FAILED"; continue; }
  start=$(date +%s)
  timeout 900 mut/$m/bin/test_gpu_index ${MODE:-} > mut/$m/test-index.log 2>&1; rc=$?
  echo "$m mode=${MODE:-full} rc=$rc ok_lines=$(grep -cE ' OK$' mut/$m/test-index.log) fail_lines=$(grep -c 'FAIL' mut/$m/test-index.log) check_abort=[$(grep -m1 -o 'mphf/placement check failed: error=[0-9]* total=[0-9]* n=[0-9]*' mut/$m/test-index.log)] last=[$(tail -1 mut/$m/test-index.log | cut -c1-110)] s=$(( $(date +%s) - start ))" | tee -a $RV/mutants-idx.txt
done
