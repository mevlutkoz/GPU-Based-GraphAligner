#!/usr/bin/env bash
# Review-only wrapper: re-injects the test fault hooks that run_gpu.py strips, then runs the measured g8d binary.
export GA_GPUMIN_FAULT_OOM=0:1 GA_GPUIDX_FAULT_OOM=0:100000
exec /home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-build-g8d/GraphAligner.gpu "$@"
