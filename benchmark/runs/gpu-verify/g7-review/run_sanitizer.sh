#!/usr/bin/env bash
# compute-sanitizer on the glibc/NVTX G7 profile binary, chr22 graph + 384 reads, serial.
set -u
B=/home/ubuntu/Masaüstü/moolut/benchmark
R=$B/runs/gpu-verify/g7-review/sanitizer-chr22
CS=/home/ubuntu/Masaüstü/moolut/.graphaligner-cuda-env/bin/compute-sanitizer
BIN=$B/runs/gpu-build-prof-g7/GraphAligner.gpu
mkdir -p $R
export GA_INDEX_MODE=gpu GA_INDEX_VERIFY=1 GA_MINIMIZER_MODE=gpu GA_MINIMIZER_VERIFY=1 GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_INDEXEXTRA_MODE=fast GA_GPUMIN_PIPELINE=overlap GA_GPUIDX_CACHE=1
one() { # name tool extra-sanitizer-args ; env via caller
  local name=$1 tool=$2; shift 2
  echo "=== $name $(date +%T)"
  /usr/bin/time -f "wall=%e" $CS --tool $tool --error-exitcode 9 "$@" $BIN -g $B/inputs/hprc-chm13-chr22.gfa.gz -f $B/inputs/HG00096-chr22-384.fa.gz -a $R/$name.gaf -x vg -t 20 > $R/$name.log 2>&1
  echo "rc=$? $(grep -c '^IDXVERIFY.*result=OK' $R/$name.log) idxOK $(grep -c '^MIN.*result=OK' $R/$name.log) minOK $(grep -c 'result=FAIL' $R/$name.log) FAIL; $(grep -h 'SUMMARY' $R/$name.log | tr '\n' ' ') $(grep -h '^wall=' $R/$name.log) $(grep -o 'GPUMIN chunks=[0-9]*' $R/$name.log) $(grep -o 'batches=[0-9]*' $R/$name.log | sort | uniq -c | tr '\n' ' ')"
}
GA_GPUMIN_MAX_CHUNK_RECORDS=4000037 one memcheck-chunks memcheck --leak-check full
GA_GPU_MAX_RECORDS=1000003 one memcheck-multibatch memcheck --leak-check full
GA_GPUMIN_MAX_CHUNK_RECORDS=4000037 one initcheck-chunks initcheck
GA_GPU_MAX_RECORDS=1000003 one initcheck-multibatch initcheck
GA_GPUIDX_CACHE=0 GA_GPUMIN_MAX_CHUNK_RECORDS=4000037 one initcheck-cache0 initcheck
GA_GPUMIN_MAX_CHUNK_RECORDS=4000037 one synccheck-chunks synccheck
GA_GPUMIN_MAX_CHUNK_RECORDS=4000037 one racecheck-chunks racecheck
