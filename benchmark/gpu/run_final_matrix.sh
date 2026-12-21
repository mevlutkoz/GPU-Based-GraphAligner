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
# Overrides (G8 post-review: binaries and output are chosen explicitly and recorded; nothing defaults silently):
#   BIN_OVERRIDE, BIN_NATIVE_OVERRIDE  binaries for M1-M7 and M7n (default: the measured g8n / g8n-native)
#   OUT_OVERRIDE, MATRIX_OVERRIDE, REPS_OVERRIDE
# Exit status: 3 if the PCIe check fails (the series stops), 1 if any run_gpu.py invocation failed (the series goes on
# and every failure is listed in order.log), 0 otherwise.
set -uo pipefail
SELF=$(realpath "$0")
cd "$(dirname "$SELF")/.."
part=${1:?main or scaling}
B=${BIN_OVERRIDE:-runs/gpu-build-g8n/GraphAligner.gpu}
BN=${BIN_NATIVE_OVERRIDE:-runs/gpu-build-g8n-native/GraphAligner.gpu}
[ -x "$B" ] && [ -x "$BN" ] || { echo "binary missing: $B $BN"; exit 2; }
O=${OUT_OVERRIDE:-runs/gpu-final-$part}
M=${MATRIX_OVERRIDE:-gpu/matrices/final_$part.json}
case $part in
  main) modes="M1 M2 M3 M4 M5 M6 M7 M7n" ;;
  scaling) modes="M7 M7n" ;;
  genome) modes="M1 M2 M7" ;;   # genome-wide random read sample (21 Dec 2026): upstream CPU, optimized CPU, final hybrid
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
pcie_check() { # abort the series if the PCIe link is not at full speed (it fell back to Gen1 twice on 19-20 Dec)
  local line; line=$(gpu/test/pcie/pcie_bw 256 32 1 2>&1 | grep "kind=cudaMallocHost dir=h2d")
  local gbps; gbps=$(echo "$line" | grep -o "best_gbps=[0-9.]*" | cut -d= -f2)
  echo "pcie_check $(date +%T) h2d_best_gbps=${gbps:-none}" | tee -a "$O/order.log"
  python3 -c "import sys; sys.exit(0 if float(sys.argv[1] or 0) >= 20 else 1)" "${gbps:-0}" || { echo "PCIe degraded, stopping" | tee -a "$O/order.log"; exit 3; }
}
mkdir -p "$O"
EXTRA=${EXTRA_INPUTS:-}   # extra input manifest (genome part: inputs/genome_sample_manifest.json)
[ "$part" = genome ] && EXTRA=${EXTRA:-inputs/genome_sample_manifest.json}
sha256sum "$B" "$BN" "$M" "$SELF" gpu/run_gpu.py gpu/summarize_final.py ${EXTRA:+"$EXTRA"} > "$O/inputs.sha256"
echo "=== binaries $B $BN output $O matrix $M $(date -Is)" | tee -a "$O/order.log"
failed=""
for rep in ${REPS_OVERRIDE:-1 2 3}; do
  order=$(python3 -c "import random,sys; m=sys.argv[2:]; random.Random(int(sys.argv[1])).shuffle(m); print(' '.join(m))" $rep $modes)
  echo "=== rep $rep order: $order $(date +%T)" | tee -a "$O/order.log"
  for mode in $order; do
    pcie_check
    start=$(date +%s)
    # exactly this repetition (before G8 post-review: --repetitions $rep ran 1..rep and relied on skipping existing runs)
    python3 gpu/run_gpu.py $(args $mode) --matrix $M ${EXTRA:+--extra-inputs "$EXTRA"} --output $O/$mode --repetition-from $rep --repetitions $rep > "$O/$mode-r$rep.stdout" 2>&1
    rc=$?
    [ $rc -ne 0 ] && failed="$failed $mode/r$rep(rc=$rc)"
    grep -q "^SKIPPED" "$O/$mode-r$rep.stdout" && echo "WARNING $mode r$rep: existing runs skipped, not re-measured" | tee -a "$O/order.log"
    echo "$mode r$rep rc=$rc seconds=$(( $(date +%s) - start )) $(date +%T)" | tee -a "$O/order.log"
  done
done
echo "=== done $(date +%T) failed:${failed:- none}" | tee -a "$O/order.log"
[ -z "$failed" ]
