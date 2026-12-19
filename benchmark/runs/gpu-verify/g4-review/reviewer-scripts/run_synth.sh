#!/usr/bin/env bash
# Independent reviewer runner: generate synthetic graphs, run verify (default threads, 1, 20),
# original-mode run, compare GAFs and expected counts. Runs strictly sequentially.
set -u
root=/home/ubuntu/Masaüstü/moolut
bin=$root/benchmark/runs/gpu-build-g4b/GraphAligner.gpu
S=$root/benchmark/runs/gpu-verify/g4-review/synthetic
scr=/tmp/claude-1000/s/885607583208/scratchpad
summary=$S/summary.txt
: > "$summary"
run() { # dir tag env...
    local O=$1 tag=$2; shift 2
    env GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu "$@" taskset -c 0-19 "$bin" -g "$O/graph.gfa" -f "$O/reads.fa" -a "$O/$tag.gaf" -x vg -t 20 > "$O/$tag.log" 2>&1
    echo "$O $tag exit=$?" >> "$summary"
    grep -E "GBUILDFAST|GBUILDVERIFY" "$O/$tag.log" | sed "s|^|  $tag: |" >> "$summary"
}
for seed in "$@"; do
    O=$S/seed$seed
    extra=""
    if (( seed % 3 == 0 )); then extra="--numeric-names"; fi
    nodes=400
    if (( seed % 4 == 1 )); then nodes=1500; fi
    python3 "$scr/gen_gfa.py" "$seed" "$O" $extra --nodes $nodes >> "$summary"
    python3 "$scr/expect_counts.py" "$O/graph.gfa" | sed 's|^|  expected: |' >> "$summary"
    run "$O" cpu-verify GA_GRAPHBUILD_MODE=cpu GA_GRAPHBUILD_VERIFY=1
    run "$O" cpu-verify-t1 GA_GRAPHBUILD_MODE=cpu GA_GRAPHBUILD_VERIFY=1 GA_GRAPHBUILD_THREADS=1
    run "$O" cpu-verify-t20 GA_GRAPHBUILD_MODE=cpu GA_GRAPHBUILD_VERIFY=1 GA_GRAPHBUILD_THREADS=20
    run "$O" original GA_GRAPHBUILD_MODE=original
    run "$O" cpu GA_GRAPHBUILD_MODE=cpu
    for tag in cpu cpu-verify cpu-verify-t1 cpu-verify-t20; do
        python3 "$root/benchmark/compare_gaf.py" "$O/original.gaf" "$O/$tag.gaf" --require-exact > "$O/compare-$tag.txt" 2>&1
        echo "  gaf original vs $tag: exit=$? $(tr -d '\n ' < "$O/compare-$tag.txt")" >> "$summary"
    done
done
