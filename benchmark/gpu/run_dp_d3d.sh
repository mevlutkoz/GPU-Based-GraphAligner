#!/usr/bin/env bash
# D3: GA_ALIGN_NODE=fast (GaDpNode.h) against AVX2 helpers inside the upstream function, both with GA_ALIGN_MODE=fast, in the same -DNDEBUG -march=native binary, interleaved.
# Alignment runs on the CPU, so the PCIe check is off; index times and wall times are NOT comparable with healthy-link series.
# Usage: run_dp_d3d.sh verify|timing
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
B=${BINARY:-runs/gpu-build-g9-alignnode}/GraphAligner.gpu; O=${OUT:-runs/gpu-dp-d3d/$1}; mkdir -p "$O"; rc=0
one() { # workload mode rep
  local w=$1 m=$2 r=$3 R d
  case $w in genome-4000) R=runs/genome-sample/series/M1/$w-all-t20-r01;; *) R=runs/gpu-final-main/M1/$w-all-t20-r01;; esac
  [ -e "$R/alignment.gaf" ] && R=$R/alignment.gaf || R=$R/alignment.gaf.gz
  d=$O/$w-$m-r$r
  GA_ALIGN_MODE=fast GA_ALIGN_NODE=$m python3 gpu/run_gpu.py --binary $B --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads "$w" --repetitions 1 --min-pcie-gbps 0 --output "$d" > "$d.stdout" 2>&1
  local run=$? g n
  python3 compare_gaf.py "$R" "$d/$w-all-t20-r01/alignment.gaf" --require-exact > "$d.gaf.json"; g=$?
  n=$(grep -rhc "ALIGN node=fast" "$d/$w-all-t20-r01/" --include=*.log --include=*stderr* --include=*stdout* 2>/dev/null | awk '{s+=$1} END {print s+0}')
  local want=0; [ "$m" = fast ] && want=1
  if [ $run -ne 0 ] || [ $g -ne 0 ] || [ "$n" -ne $want ]; then rc=1; fi
  echo "$w $m r$r run_rc=$run gaf_rc=$g fast_lines=$n $(date +%T)" | tee -a "$O/results.txt"
}
if [ "$1" = verify ]; then
  export GA_ALIGN_VERIFY=1; for w in chr22-1536 full-339; do one $w fast 1; done
  for f in "$O"/*/*/graphaligner.log; do grep -h "ALIGNVERIFY OK masks=[1-9][0-9]* xscores=[0-9]* nodes=[1-9]" "$f" || { echo "no comparisons in $f"; rc=1; }; done
else
  for r in 1 2 3; do for w in chr22-1536 full-339 genome-4000; do
    if [ $((r % 2)) = 1 ]; then one $w upstream $r; one $w fast $r; else one $w fast $r; one $w upstream $r; fi
  done; done
fi
exit $rc
