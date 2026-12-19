#!/usr/bin/env bash
# usage: run_cases.sh <cmp-binary> <casesdir> [threads...]
# Each loader runs in its own process; outcome = graph digest | exception type+message | signal (abort).
bin=$1; dir=$2; shift 2
one() { local out; out=$("$bin" one "$1" "$2" 2>/dev/null); local rc=$?; if [ $rc -ne 0 ]; then echo "crash rc=$rc"; else echo "${out#ONE }" | sed -E 's/\(next_in.*\)//'; fi; }
for t in "${@:-default}"; do
  for f in "$dir"/*.gfa "$dir"/*.gfa.gz; do
    if [ "$t" = default ]; then unset GA_GFALOAD_THREADS; else export GA_GFALOAD_THREADS=$t; fi
    u=$(one upstream "$f"); x=$(one fast "$f")
    if [ "$u" = "$x" ]; then v=SAME; else v=DIFF; fi
    echo "t=$t $v $(basename "$f") | upstream: $u | fast: $x"
  done
done
