#!/usr/bin/env bash
# Fast alignment mode at 12 / 16 / 20 threads, configurations interleaved by run_gpu.py repetition. PCIe check off: alignment stage only.
set -uo pipefail
cd "$(dirname "$(realpath "$0")")/.."
O=runs/gpu-dp-d3-threads; mkdir -p $O; rc=0
for w in full-339 genome-4000; do
  GA_ALIGN_MODE=fast python3 gpu/run_gpu.py --binary runs/gpu-build-g9-alignfast/GraphAligner.gpu --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d3_threads.json --extra-inputs inputs/genome_sample_manifest.json --workloads $w --min-pcie-gbps 0 --output $O/$w > $O/$w.stdout 2>&1 || rc=1
  case $w in genome-4000) R=runs/genome-sample/series/M1/$w-all-t20-r01;; *) R=runs/gpu-final-main/M1/$w-all-t20-r01;; esac
  [ -e "$R/alignment.gaf" ] && R=$R/alignment.gaf || R=$R/alignment.gaf.gz
  for d in $O/$w/$w-*/; do
    python3 compare_gaf.py "$R" $d/alignment.gaf --require-exact > /dev/null; g=$?; [ $g -eq 0 ] || rc=1
    python3 -c "import json,sys;m=json.load(open(sys.argv[1]+'metrics.json'));print(sys.argv[1].split('/')[-2],'align_s=%.2f'%m['phases']['alignment']['wall_s'],'involuntary=%d'%m['involuntary_switches'],'gaf_rc='+sys.argv[2])" $d $g
  done
done
exit $rc
