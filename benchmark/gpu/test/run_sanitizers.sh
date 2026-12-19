#!/usr/bin/env bash
set -u
CS=/home/ubuntu/Masaüstü/moolut/.graphaligner-cuda-env/bin/compute-sanitizer
B=${TEST_BIN:?set TEST_BIN to the directory with test_gpu_index and test_gpu_minimizer}
O=$1
mkdir -p $O
cp $B/test_gpu_index $B/test_gpu_minimizer $O/
for tool in memcheck racecheck initcheck synccheck; do
  extra=""
  [ $tool == memcheck ] && extra="--leak-check full"
  for t in test_gpu_index test_gpu_minimizer; do
    start=$(date +%s)
    $CS --tool $tool $extra --error-exitcode 99 $O/$t --quick > $O/$tool-$t.log 2>&1
    rc=$?
    echo "$tool $t rc=$rc seconds=$(( $(date +%s) - start )) summary: $(grep -E 'ERROR SUMMARY|RACECHECK SUMMARY|LEAK SUMMARY' $O/$tool-$t.log | tr '\n' ' ')" | tee -a $O/summary.txt
  done
done
