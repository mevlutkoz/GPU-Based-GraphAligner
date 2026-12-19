#!/usr/bin/env bash
# G7 independent review: chr22-1536 t20 verify runs, strictly serial.
set -u
B=/home/ubuntu/Masaüstü/moolut/benchmark
R=/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-verify/g7-review/recheck-g7b
G7=$B/runs/gpu-build-g7b/GraphAligner.gpu
MUT=$R/build-mut/GraphAligner.gpu
M=$B/gpu/matrices/chr22_1536_t20_once.json
REF=$B/runs/cpu-postreboot/chr22-1536-all-t20-r01/alignment.gaf
COMMON="--matrix $M --mode gpu --verify --minimizer-mode gpu --minimizer-verify --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast"
run() { # name binary extra-args... (env via ENVV)
  local name=$1 bin=$2; shift 2
  local out=$R/runs/$name
  echo "=== $name $(date +%T) env=[${ENVV:-}] args=[$*]"
  env ${ENVV:-} python3 $B/gpu/run_gpu.py --binary $bin --output $out $COMMON "$@" > $R/runs/$name.stdout 2>&1
  echo "run_gpu rc=$?"
  local log=$(ls $out/*/graphaligner.log 2>/dev/null | head -1)
  [ -n "$log" ] || { echo "NO LOG"; return; }
  echo "IDXVERIFY_OK=$(grep -c '^IDXVERIFY.*result=OK' $log) MIN_OK=$(grep -c '^MIN.*result=OK' $log) FAILLINES=$(grep -ci 'fail\|mismatch\|abort' $log)"
  grep -o '^GPUMIN chunks=[0-9]* chunk_records=[0-9]*\|overlap=[0-9]' $log | tr '\n' ' '; echo
  grep -o 'pipeline=[a-z]* cache=[0-9]' $log | head -1
  grep -o 'batches=[0-9]*' $log | sort | uniq -c | tr '\n' ' '; echo
  grep -o 'cache_hits=[0-9]* cache_misses=[0-9]*' $log | tail -1
  python3 $B/compare_gaf.py $REF $out/*/alignment.gaf --require-exact > $R/runs/$name.gafcmp 2>&1; echo "gaf_exact_rc=$? $(tail -2 $R/runs/$name.gafcmp | tr '\n' ' ')"
}
mkdir -p $R/runs
case "${1:-all}" in
pristine)
  ENVV="" run p1-overlap-cache1-chunk499979-maxrec1000003 $G7 --gpumin-pipeline overlap --gpuidx-cache 1 --max-chunk-records 499979 --max-records 1000003
  ENVV="" run p2-sync-cache0-chunk499979-maxrec1000003 $G7 --gpumin-pipeline sync --gpuidx-cache 0 --max-chunk-records 499979 --max-records 1000003
  ENVV="GA_GPU_PIPELINE=group" run p3-group-overlap-cache1-chunk3000017 $G7 --gpumin-pipeline overlap --gpuidx-cache 1 --max-chunk-records 3000017
  ;;
mutant)
  ENVV="GA_REVIEW_POISON=1 GA_REVIEW_MERGE_DELAY_MS=2 GA_REVIEW_COPY_DELAY_US=1500" run m1-poison-delays-chunk499979 $MUT --gpumin-pipeline overlap --gpuidx-cache 1 --max-chunk-records 499979
  ENVV="GA_REVIEW_POISON=1" run m2-poison-maxrec1000003 $MUT --gpumin-pipeline overlap --gpuidx-cache 1 --max-records 1000003
  ENVV="GA_REVIEW_POISON=1" run m3-poison-default $MUT --gpumin-pipeline overlap --gpuidx-cache 1
  ENVV="GA_REVIEW_MUT=earlyrelease GA_REVIEW_COPYOUT_DELAY_MS=20" run x1-mut-earlyrelease $MUT --gpumin-pipeline overlap --gpuidx-cache 1
  ENVV="GA_REVIEW_MUT=noevent GA_REVIEW_COPY_DELAY_US=1500" run x2-mut-noevent $MUT --gpumin-pipeline overlap --gpuidx-cache 1 --max-chunk-records 499979
  ENVV="GA_REVIEW_MUT=nomergewait GA_REVIEW_MERGE_DELAY_MS=2" run x3-mut-nomergewait $MUT --gpumin-pipeline overlap --gpuidx-cache 1 --max-chunk-records 499979
  ;;
esac
