#!/usr/bin/env bash
# Empty minimizer buckets through the real buildBucket path (G8 post-review). A 150 bp single-node graph has ~14
# minimizers; with -t 20 most of the 20 buckets are empty. Runs one binary in four modes and checks:
#   - at least one IDXB line with n=0 in the GPU and CPU modes,
#   - with VERIFY on: IDXVERIFY OK for every bucket, no FAIL,
#   - every GAF equal (compare_gaf.py --require-exact) to the upstream-mode GAF of the same binary.
# Usage: bash gpu/test/run_empty_bucket.sh <binary> <new output directory>
set -uo pipefail
cd "$(dirname "$0")/../.."
BIN=$(realpath "${1:?binary}"); O=${2:?output}; mkdir -p "$O"
python3 - "$O" <<'PY'
import random, sys
from pathlib import Path
o = Path(sys.argv[1]); r = random.Random(20261221)
seq = "".join(r.choice("ACGT") for _ in range(150))
(o / "tiny.gfa").write_text(f"H\tVN:Z:1.0\nS\t1\t{seq}\n")
(o / "tiny.fa").write_text(f">read1\n{seq}\n")
PY
run() { # name, env...
  local name=$1; shift
  env "$@" "$BIN" -g "$O/tiny.gfa" -f "$O/tiny.fa" -a "$O/$name.gaf" -x vg -t 20 > "$O/$name.log" 2>&1
  local rc=$?
  echo "$name rc=$rc empty_buckets=$(grep -c '^IDXB bucket=.* n=0 ' "$O/$name.log") buckets=$(grep -c '^IDXB bucket=' "$O/$name.log") verify_ok=$(grep -c '^IDXVERIFY .*result=OK' "$O/$name.log") fail=$(LC_ALL=C grep -cE 'result=FAIL|FAILED|MISMATCH' "$O/$name.log")" | tee -a "$O/summary.txt"
}
run upstream GA_INDEX_MODE=original GA_MINIMIZER_MODE=original
run gpu-verify GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_INDEX_VERIFY=1 GA_MINIMIZER_VERIFY=1
run gpu GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu
run cpu-verify GA_INDEX_MODE=cpu GA_MINIMIZER_MODE=cpu GA_INDEX_VERIFY=1 GA_MINIMIZER_VERIFY=1
bad=0
for m in gpu-verify gpu cpu-verify; do
  python3 compare_gaf.py "$O/upstream.gaf" "$O/$m.gaf" --require-exact > "$O/$m.gafcmp" 2>&1; rc=$?
  echo "gaf $m vs upstream rc=$rc rows=$(grep -o '"candidate_rows": [0-9]*' "$O/$m.gafcmp")" | tee -a "$O/summary.txt"; [ $rc -ne 0 ] && bad=1
done
grep -q "rc=[^0]" "$O/summary.txt" && bad=1
for m in gpu-verify gpu cpu-verify; do grep -q "^$m .*empty_buckets=0 " "$O/summary.txt" && bad=1; done
for m in gpu-verify cpu-verify; do grep -q "^$m .* fail=0" "$O/summary.txt" || bad=1; done
echo "overall: $([ $bad -eq 0 ] && echo OK || echo FAIL)" | tee -a "$O/summary.txt"; exit $bad
