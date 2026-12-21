#!/usr/bin/env bash
# G8 correctness checks on chr22-1536 t20 for one binary, strictly serial. Every case runs with all VERIFY modes of
# the stages it uses; run_gpu.py rejects a run on any FAIL line, missing OK line, fallback or leaked device block.
# GAF of every case is compared with the CPU reference (compare_gaf.py --require-exact).
# Usage: run_g8_checks.sh <binary> <output-dir> [case ...]
set -u
B=$(cd -- "$(dirname -- "$0")/.." && pwd)
BIN=$(realpath "$1"); OUT=$2; shift 2
FAILED=""
mkdir -p "$OUT"; OUT=$(realpath "$OUT")
M=$B/gpu/matrices/chr22_1536_t20_once.json
REF=$B/runs/cpu-postreboot/chr22-1536-all-t20-r01/alignment.gaf
ALLV="--mode gpu --verify --minimizer-mode gpu --minimizer-verify --graphbuild-mode cpu --graphbuild-verify --gfaload-mode fast --gfaload-verify --indexextra-mode fast --indexextra-verify"
run() { # name args...
  local name=$1; shift
  local out=$OUT/$name
  local start=$(date +%s)
  python3 "$B/gpu/run_gpu.py" --binary "$BIN" --matrix "$M" --output "$out" "$@" > "$OUT/$name.stdout" 2>&1
  local rc=$?
  local log=$(ls "$out"/*/graphaligner.log 2>/dev/null | head -1)
  local gaf=$(ls "$out"/*/alignment.gaf 2>/dev/null | head -1)
  local gafrc=missing
  if [ -n "$gaf" ]; then python3 "$B/compare_gaf.py" "$REF" "$gaf" --require-exact > "$OUT/$name.gafcmp" 2>&1; gafrc=$?; fi
  local ok=0 fail=0
  if [ -n "$log" ]; then ok=$(grep -cE 'result=OK' "$log"); fail=$(grep -cE 'result=FAIL' "$log"); fi
  if [ "$rc" != 0 ] || [ "$gafrc" != 0 ] || [ "$fail" != 0 ] || [ "$ok" = 0 ]; then FAILED="$FAILED $name"; fi
  echo "$name run_rc=$rc gaf_exact_rc=$gafrc ok_lines=$ok fail_lines=$fail seconds=$(( $(date +%s) - start )) args=[$*]" | tee -a "$OUT/summary.txt"
}
cases=${*:-"allverify multichunk-multibatch sync-nocache group"}
for c in $cases; do
  case $c in
    allverify) run allverify $ALLV ;;
    multichunk-multibatch) run multichunk-multibatch $ALLV --max-chunk-records 499979 --max-records 1000003 ;;
    sync-nocache) run sync-nocache $ALLV --gpumin-pipeline sync --gpuidx-cache 0 --max-chunk-records 3000017 ;;
    group) run group $ALLV --gpu-pipeline group ;;
    minstream-serial) run minstream-serial $ALLV --minstream-zero serial ;;
    junk-alloc) MALLOC_CONF=junk:alloc run junk-alloc $ALLV ;; # review g8hl L1: fresh allocations filled with 0xa5, so a missing zeroing shows up
    prepare-unlimited) run prepare-unlimited $ALLV --gpuidx-prepare-slots 0 ;;
    prepare-one) run prepare-one $ALLV --gpuidx-prepare-slots 1 ;;
    upload-sync) run upload-sync $ALLV --gpuidx-upload sync ;;
    upload-overlap-multichunk) run upload-overlap-multichunk $ALLV --gpuidx-upload overlap --max-chunk-records 499979 ;;
    dest-zero) run dest-zero $ALLV --gpumin-dest zero --max-chunk-records 499979 ;;
    dest-thp) run dest-thp $ALLV --gpumin-dest thp --max-chunk-records 499979 ;;
    dest-assign-sync) run dest-assign-sync $ALLV --gpumin-dest assign --gpumin-pipeline sync --max-chunk-records 499979 ;;
    kernel-g7) run kernel-g7 $ALLV --gpumin-kernel g7 --max-chunk-records 3000017 ;;
    kernel-striped) run kernel-striped $ALLV --gpumin-kernel striped --max-chunk-records 3000017 ;;
    kernel-bitmap) run kernel-bitmap $ALLV --gpumin-kernel bitmap --max-chunk-records 3000017 ;;
    *) echo "unknown case $c"; exit 2 ;;
  esac
done
# Exit status (21 Dec 2026): 1 if any scenario had run_rc != 0, a GAF difference or missing GAF, a FAIL line or no OK line.
echo "overall: ${FAILED:-none failed}" | tee -a "$OUT/summary.txt"
[ -z "$FAILED" ]
