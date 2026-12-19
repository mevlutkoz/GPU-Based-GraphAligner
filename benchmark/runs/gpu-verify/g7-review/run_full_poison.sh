#!/usr/bin/env bash
# One full-graph run: review binary (G7 + hooks) with GA_REVIEW_POISON=1 (every cached/new device block and pinned slot filled
# with garbage before use), overlap pipeline + device cache, all verifies on. GAF vs CPU reference, --require-exact.
set -u
B=/home/ubuntu/Masaüstü/moolut/benchmark
R=$B/runs/gpu-verify/g7-review
out=$R/runs/full-poison-verify
GA_REVIEW_POISON=1 python3 $B/gpu/run_gpu.py --binary $R/build-mut/GraphAligner.gpu --output $out --matrix $B/gpu/matrices/full339_t20_once.json \
  --mode gpu --verify --minimizer-mode gpu --minimizer-verify --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast \
  --gpumin-pipeline overlap --gpuidx-cache 1 > $out.stdout 2>&1
echo "run_gpu rc=$?"
log=$(ls $out/*/graphaligner.log | head -1)
echo "IDXVERIFY_OK=$(grep -c '^IDXVERIFY.*result=OK' $log) MIN_OK=$(grep -c '^MIN.*result=OK' $log) ALL_OK=$(grep -c 'result=OK' $log) FAIL=$(grep -c 'result=FAIL' $log)"
grep -o '^GPUMIN chunks=[0-9]*' $log
grep "^GPUIDX bucket" $log | grep -o 'device_used_peak_mib=[0-9]*\|full=[0-9]\|cache_hits=[0-9]* cache_misses=[0-9]*' | sort | uniq -c | sort -rn | head -5
python3 $B/compare_gaf.py $B/runs/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf $out/*/alignment.gaf --require-exact > $out.gafcmp 2>&1; echo "gaf_exact_rc=$?"; tail -3 $out.gafcmp
