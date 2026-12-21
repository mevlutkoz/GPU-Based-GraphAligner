#!/usr/bin/env bash
# compute-sanitizer (memcheck with leak check, racecheck, initcheck, synccheck) over both unit tests in --quick mode.
# Usage: TEST_BIN=<dir with test_gpu_index and test_gpu_minimizer> bash gpu/test/run_sanitizers.sh <output dir>
# Exit status: 0 only if every run exits 0, the test prints its PASSED line with 0 failures and the sanitizer reports 0 errors.
# (G8 post-review: before, the script logged rc values but always exited 0.)
set -u
CS=/home/ubuntu/Masaüstü/moolut/.graphaligner-cuda-env/bin/compute-sanitizer
B=${TEST_BIN:?set TEST_BIN to the directory with test_gpu_index and test_gpu_minimizer}
O=${1:?output directory}
mkdir -p "$O"
cp "$B/test_gpu_index" "$B/test_gpu_minimizer" "$O/"
bad=0
for tool in memcheck racecheck initcheck synccheck; do
  extra=""
  [ $tool == memcheck ] && extra="--leak-check full"
  for t in test_gpu_index test_gpu_minimizer; do
    start=$(date +%s)
    log="$O/$tool-$t.log"
    "$CS" --tool $tool $extra --error-exitcode 99 "$O/$t" --quick > "$log" 2>&1
    rc=$?
    passed=$(grep -cE "^PASSED(: 0 failure\(s\)| \(0 failures\))" "$log")
    errors=$(grep -oE "(ERROR|RACECHECK) SUMMARY: [0-9]+" "$log" | grep -oE "[0-9]+$" | awk '{s+=$1} END {print s+0}')
    status=OK
    if [ $rc -ne 0 ] || [ "$passed" -ne 1 ] || [ "$errors" -ne 0 ]; then status=FAIL; bad=1; fi
    echo "$tool $t rc=$rc passed_line=$passed sanitizer_errors=$errors $status seconds=$(( $(date +%s) - start )) summary: $(grep -E 'ERROR SUMMARY|RACECHECK SUMMARY|LEAK SUMMARY' "$log" | tr '\n' ' ')" | tee -a "$O/summary.txt"
  done
done
echo "overall: $([ $bad -eq 0 ] && echo OK || echo FAIL)" | tee -a "$O/summary.txt"
exit $bad
