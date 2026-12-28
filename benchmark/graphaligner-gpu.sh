#!/usr/bin/env bash
# GraphAligner with every accelerated path switched on. Takes the same options as GraphAligner:
#   benchmark/graphaligner-gpu.sh -g graph.gfa -f reads.fastq.gz -a output.gaf -x vg -t 16
# GRAPHALIGNER_GPU_BIN=<file>  another program file (default: benchmark/runs/gpu-build-local/GraphAligner.gpu)
# GA_ALIGN_GPU=<n>             reads aligned on the GPU at the same time (default 448, about 9 MiB of GPU memory each; 0 = align on the CPU only)
set -euo pipefail
here=$(cd -- "$(dirname -- "$(realpath "$0")")" && pwd)
bin=${GRAPHALIGNER_GPU_BIN:-$here/runs/gpu-build-local/GraphAligner.gpu}
[[ -x "$bin" ]] || { echo "program not found: $bin (build it first, see README.md)" >&2; exit 1; }
export GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_INDEXEXTRA_MODE=fast GA_ALIGN_MODE=fast GA_ALIGN_NODE=fast
export GA_ALIGN_GPU=${GA_ALIGN_GPU:-448}
[[ "$GA_ALIGN_GPU" == 0 ]] && unset GA_ALIGN_GPU
exec "$bin" "$@"
