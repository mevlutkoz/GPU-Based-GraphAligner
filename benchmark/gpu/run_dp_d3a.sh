#!/usr/bin/env bash
# D3 pre-measurement: D0 time shares on the fair CPU baseline flags (-DNDEBUG -march=native). Alignment runs on the CPU, so the PCIe check is off.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
B=runs/gpu-build-g9-d0-ndn; O=runs/gpu-dp-d3a; mkdir -p $O/tsv
if [ ! -x $B/GraphAligner.gpu ]; then
  GA_STAGE_HOOK=profile/instrument_d0.py GA_CXX_EXTRA="-DNDEBUG -march=native -ffp-contract=off" GPU_BUILD_JOBS=8 bash gpu/build_gpu.sh $B > $O/build.log 2>&1 || { echo "build failed"; exit 2; }
fi
rc=0
for rep in 1 2; do for w in chr22-1536 full-339 genome-4000; do
  case $w in genome-4000) R=runs/genome-sample/series/M1/$w-all-t20-r01;; *) R=runs/gpu-final-main/M1/$w-all-t20-r01;; esac
  [ -e "$R/alignment.gaf" ] && R=$R/alignment.gaf || R=$R/alignment.gaf.gz
  GRAPHALIGNER_D0_TSV=$PWD/$O/tsv/$w-r$rep.tsv python3 gpu/run_gpu.py --binary $B/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --extra-inputs inputs/genome_sample_manifest.json --workloads $w --repetitions 1 --min-pcie-gbps 0 --output $O/$w-r$rep > $O/$w-r$rep.stdout 2>&1
  r=$?; python3 compare_gaf.py "$R" $O/$w-r$rep/$w-all-t20-r01/alignment.gaf --require-exact > $O/$w-r$rep.gaf.json; g=$?
  echo "$w r$rep run_rc=$r gaf_rc=$g" | tee -a $O/results.txt; [ $r -eq 0 ] && [ $g -eq 0 ] || rc=1
done; done
exit $rc
