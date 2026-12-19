#!/usr/bin/env bash
# usage: build.sh <header-path> <output-binary>
set -euo pipefail
root=/home/ubuntu/Masaüstü/moolut
here=$(cd -- "$(dirname -- "$0")" && pwd)
P=$root/.graphaligner-build-env; U=$root/GraphAligner; H=$root/benchmark/gpu/test/gfaload
hdr=${1:-$root/benchmark/gpu/src/GaGfaLoad.h}; out=${2:-$here/cmp}
export PATH=$P/bin:$PATH
$P/bin/x86_64-conda-linux-gnu-c++ -std=c++17 -O2 -g -DGFALOAD_HEADER="\"$hdr\"" -I$H/include -I$root/benchmark/gpu/src -I$U/src -I$U/zstr/src \
  -I$root/benchmark/gpu/third_party/isa-l-2.30.0/include -I$P/include "$here/cmp.cpp" $U/obj/GfaGraph.o $U/obj/DNAString.o -o "$out" \
  -L$P/lib -Wl,-rpath,$P/lib -lz -L$root/benchmark/gpu/third_party/isa-l-2.30.0/lib -Wl,-rpath,$root/benchmark/gpu/third_party/isa-l-2.30.0/lib -lisal -pthread
