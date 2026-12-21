#!/usr/bin/env bash
# G8 final timing matrix. Verification off, runs strictly serial, modes interleaved inside every repetition in a
# different (seeded) order per repetition. Placements and thread counts follow the CPU archive (cpu_full_gaps_matrix.json,
# gpu/matrices/timing.json).
#   M1 original    upstream everything (control against the CPU archive)
#   M2 cpu-opt     optimized CPU only: CPU index grouping (G2 algorithm on CPU) + CPU minimizer generator (G3 algorithm on
#                  CPU) + fast graph build (G4, G8 Finalize steps) + fast GFA load (G5) + fast index extras (G6); no GPU
#   M3 gidx-omin   GPU index (G2) + upstream minimizer generator; graph build, GFA load, extras upstream
#   M4 gidx-cmin   GPU index + optimized CPU minimizer generator
#   M5 gidx-gmin   GPU index + GPU minimizer generator (G3)
#   M6 gbuild      M5 + fast graph build (G4 + G8 Finalize steps)
#   M7 final       M6 + fast GFA load + fast index extras: the final hybrid (all G7/G8 defaults)
#   M7n final-nat  M7 with the -march=native -ffp-contract=off build of the same sources
# GPU-side G7/G8 switches (overlap pipeline, device cache, bitmap kernel, assign dest, PREPARE_SLOTS=2, parallel stream
# zeroing) are binary defaults and apply wherever the corresponding stage runs on the GPU.
# Usage: bash gpu/run_final_matrix.sh main|scaling
set -uo pipefail
cd "$(dirname "$0")/.."
part=${1:?main or scaling}
B=runs/gpu-build-g8n/GraphAligner.gpu
BN=runs/gpu-build-g8n-native/GraphAligner.gpu
O=${OUT_OVERRIDE:-runs/gpu-final-$part}
M=${MATRIX_OVERRIDE:-gpu/matrices/final_$part.json}
case $part in
  main) modes="M1 M2 M3 M4 M5 M6 M7 M7n" ;;
  scaling) modes="M7 M7n" ;;
  *) echo "unknown part $part"; exit 2 ;;
esac
args() {
  case $1 in
    M1) echo "--binary $B --mode original" ;;
    M2) echo "--binary $B --mode cpu --minimizer-mode cpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast" ;;
    M3) echo "--binary $B --mode gpu --minimizer-mode original" ;;
    M4) echo "--binary $B --mode gpu --minimizer-mode cpu" ;;
    M5) echo "--binary $B --mode gpu --minimizer-mode gpu" ;;
    M6) echo "--binary $B --mode gpu --minimizer-mode gpu --graphbuild-mode cpu" ;;
    M7) echo "--binary $B --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast" ;;
    M7n) echo "--binary $BN --mode gpu --minimizer-mode gpu --graphbuild-mode cpu --gfaload-mode fast --indexextra-mode fast" ;;
  esac
}
mkdir -p "$O"
sha256sum "$B" "$BN" "$M" "$0" > "$O/inputs.sha256"
for rep in ${REPS_OVERRIDE:-1 2 3}; do
  order=$(python3 -c "import random,sys; m=sys.argv[2:]; random.Random(int(sys.argv[1])).shuffle(m); print(' '.join(m))" $rep $modes)
  echo "=== rep $rep order: $order $(date +%T)" | tee -a "$O/order.log"
  for mode in $order; do
    start=$(date +%s)
    python3 gpu/run_gpu.py $(args $mode) --matrix $M --output $O/$mode --repetitions $rep > "$O/$mode-r$rep.stdout" 2>&1
    rc=$?
    echo "$mode r$rep rc=$rc seconds=$(( $(date +%s) - start )) $(date +%T)" | tee -a "$O/order.log"
  done
done
echo "=== done $(date +%T)" | tee -a "$O/order.log"
