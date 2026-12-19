#!/usr/bin/env bash
# Builds the GFA-load Assess harness against the upstream GfaGraph.o / DNAString.o (same objects as the measured binary).
set -euo pipefail
here=$(cd -- "$(dirname -- "$0")" && pwd); root=$(cd -- "$here/../../../.." && pwd)
P=$root/.graphaligner-build-env; U=$root/GraphAligner
export PATH=$P/bin:$PATH
$P/bin/x86_64-conda-linux-gnu-c++ -std=c++17 -O3 -g -I$here/include -I$here/../../src -I$U/src -I$U/zstr/src -I$here/../../third_party/isa-l-2.30.0/include -I$P/include "$here/load_assess.cpp" \
  $U/obj/GfaGraph.o $U/obj/DNAString.o -o "$here/load_assess" -L$P/lib -Wl,-rpath,$P/lib -lz -L$here/../../third_party/isa-l-2.30.0/lib -Wl,-rpath,$here/../../third_party/isa-l-2.30.0/lib -lisal -ljemalloc -pthread
sha256sum $U/obj/GfaGraph.o $U/obj/DNAString.o "$here/load_assess"
