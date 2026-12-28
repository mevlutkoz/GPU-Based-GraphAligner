#!/usr/bin/env bash
# G9: one workload on the integrated program. Usage: run_dp_check.sh <binary> <output dir> <workload> <cpu|gpu|verify> [extra run_gpu.py arguments]
# LANES (448) and the GA_DP_* variables apply. Exit code of run_gpu.py is passed on.
cd "$(dirname "$0")/.." || exit 1
binary=$1 output=$2 workload=$3 kind=$4; shift 4
export GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast
[[ $kind != cpu ]] && export GA_ALIGN_GPU=${LANES:-448}
[[ $kind == verify ]] && export GA_ALIGN_VERIFY=1
mkdir -p "$output"
python3 gpu/run_gpu.py --binary "$binary" --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast --matrix gpu/matrices/dp_d1.json --repetitions 1 --min-pcie-gbps 0 --workloads "$workload" --output "$output/$kind" "$@" > "$output/$kind.txt" 2>&1
rc=$?
echo "$workload $kind rc=$rc"
lines=$(find "$output/$kind" -path "*$workload-*" -name graphaligner.log -exec grep -h GPUDP {} +)
echo "$lines"
if [[ $rc == 0 && $kind == cpu && -n $lines ]]; then echo "the GPU DP ran in a CPU run"; rc=3; fi
if [[ $rc == 0 && $kind != cpu ]]; then
    jobs=$(sed -n 's/^GPUDPHOST on_gpu=\([0-9]*\).*/\1/p' <<< "$lines")
    if [[ ${jobs:-0} == 0 || $lines == *"GPUDP error"* || $lines == *"GPUDP not used"* ]]; then echo "the GPU DP did not work through the run"; rc=3; fi
    if [[ $kind == verify && $lines != *"GPUDPVERIFY OK"* ]]; then echo "nothing was verified"; rc=3; fi
fi
exit $rc
