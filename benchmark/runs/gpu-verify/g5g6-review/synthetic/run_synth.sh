#!/usr/bin/env bash
# G6/G5 reviewer runner: synthetic overlapping graphs (g4 reviewer generator), G6 binary with all fast paths + verify
# vs upstream CPU binary; GAF --require-exact. Strictly sequential.
set -u
root=/home/ubuntu/Masaüstü/moolut
g6=$root/benchmark/runs/gpu-build-g6/GraphAligner.gpu
cpu=$root/benchmark/runs/cpu-baseline/GraphAligner.cpu
S=$root/benchmark/runs/gpu-verify/g5g6-review/synthetic
summary=$S/summary.txt
: > "$summary"
fastenv="GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_GFALOAD_VERIFY=1 GA_INDEXEXTRA_MODE=fast GA_INDEXEXTRA_VERIFY=1 GA_GRAPHBUILD_VERIFY=1"
for seed in "$@"; do
    O=$S/seed$seed
    extra=""; (( seed % 3 == 0 )) && extra="--numeric-names"
    nodes=400; (( seed % 4 == 1 )) && nodes=1500; (( seed % 5 == 2 )) && nodes=4000
    python3 "$S/gen_gfa.py" "$seed" "$O" $extra --nodes $nodes >> "$summary"
    if (( seed % 2 == 0 )); then gzip -c "$O/graph.gfa" > "$O/graphz.gfa.gz"; G=$O/graphz.gfa.gz; else G=$O/graph.gfa; fi
    for freq in default 0 0.5; do
        fa=""; [ "$freq" != default ] && fa="--seeds-minimizer-ignore-frequent $freq"
        for t in 4 20; do
            tag=fast-t$t-f$freq
            env $fastenv "$g6" -g "$G" -f "$O/reads.fa" -a "$O/$tag.gaf" -x vg -t $t $fa > "$O/$tag.log" 2>&1
            echo "$(basename $O) $tag exit=$? $(grep -hE 'GFALOADVERIFY|INDEXEXTRAVERIFY|GBUILDVERIFY' "$O/$tag.log" | awk '{printf "%s %s %s %s|", $1,$2,$3,$NF}')" >> "$summary"
            grep -hE 'INDEXEXTRAVERIFY stage=node_offsets' "$O/$tag.log" | sed 's/^/    /' >> "$summary"
            grep -hE 'INDEXEXTRAVERIFY stage=frequencies' "$O/$tag.log" | sed 's/^/    /' >> "$summary"
        done
        "$cpu" -g "$G" -f "$O/reads.fa" -a "$O/upstream-f$freq.gaf" -x vg -t 4 $fa > "$O/upstream-f$freq.log" 2>&1
        echo "$(basename $O) upstream-f$freq exit=$?" >> "$summary"
        for t in 4 20; do
            python3 "$root/benchmark/compare_gaf.py" "$O/upstream-f$freq.gaf" "$O/fast-t$t-f$freq.gaf" --require-exact > "$O/compare-t$t-f$freq.txt" 2>&1
            echo "  gaf upstream vs fast-t$t-f$freq: exit=$? $(tr -d '\n ' < "$O/compare-t$t-f$freq.txt")" >> "$summary"
        done
    done
done
