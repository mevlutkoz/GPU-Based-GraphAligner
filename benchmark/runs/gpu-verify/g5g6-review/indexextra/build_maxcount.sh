#!/usr/bin/env bash
# usage: build_maxcount.sh <header> <out>
set -e
/home/ubuntu/Masaüstü/moolut/.graphaligner-build-env/bin/x86_64-conda-linux-gnu-c++ -std=c++17 -O2 -pthread -DINDEXEXTRA_HEADER="\"$1\"" -I/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-build-g6/source -I/home/ubuntu/Masaüstü/moolut/GraphAligner/src -I/home/ubuntu/Masaüstü/moolut/GraphAligner/MEMfinder/src -I/home/ubuntu/Masaüstü/moolut/GraphAligner/concurrentqueue -I/home/ubuntu/Masaüstü/moolut/GraphAligner/BBHash -I/home/ubuntu/Masaüstü/moolut/GraphAligner/parallel-hashmap/parallel_hashmap -I/home/ubuntu/Masaüstü/moolut/.graphaligner-build-env/include /home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-verify/g5g6-review/indexextra/maxcount_test.cpp -o "$2"
