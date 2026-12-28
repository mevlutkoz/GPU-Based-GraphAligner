# Independent review of G9_FINAL_RAPOR.md (28 Dec 2026)
Script `recheck.py`, output `recheck.out` (own parsing and hashing of 45 runs; nothing executed on the GPU, no existing file changed).

Verdict: no invented number, no high finding, no rerun needed. Send after correcting M1-M5 (text only).

## Medium
- M1, line 55: "hepsi aynı seride (`runs/gpu-final-main/`, 20 Aralık)" is not true. Repetition 3 of steps 2 (M4) and 3 (M5) comes from `runs/gpu-final-main-rerun2/` (20 Dec 21:10, after a reboot; the originals, 178.75 and 167.34 s, were rejected for PCIe). The printed 164.06 is itself the rerun value. Main series: 19 Dec 23:27 - 20 Dec 01:35. "Orijinal" (step 0) here is g8n with original modes, not the untouched binary of section 1.
- M2, line 31: false for the genome "Orijinal" column: 18.09+81.58+226.53+215.61 = 541.81 > 541.70. Cause: medians are taken per stage.
- M3, line 86: eligible large jobs that ran on the CPU because the GPU queue was full are left out (`gpu_busy` 392-484 per genome run). GPU jobs are 3,203-3,305, not "about 3,300"; small 104,855-105,577; too long 295-305.
- M4, line 76 and the column in line 38: "işlemciye özel derleme" omits -DNDEBUG (asserts off). Compile flags alone gave genome alignment 227.21 -> 195.32 s in `runs/gpu-dp-d1`; the earlier review (DP_PLAN section 12) puts their share of the CPU step at roughly 30 % (chr22), 33-35 % (full), 40 % (genome), estimated across series.
- M5, lines 70-74: "Önce" is the version after part one (M7), not the original. Upstream alignment is 215.61 / 22.28 / 21.07 s against 229.15 / 22.65 / 22.01 here, so genome shows 2.7x here and 2.6x in line 26 without explanation.

## Low
- L1, line 91: GA_ALIGN_GPU=448 only enables GPU alignment. All other new modes also default to the original path; the measured version needs the full setting list in `gpu/run_dp_upstream.sh`.
- L2, line 94: neither command writes summary.csv. d5final has `gpu/summarize_dp_d5final.py`; no script for the upstream summary exists under gpu/. The M7 runs use `gpu-build-g8n`, not dpgpu5.
- L3, lines 11, 88: the 4,000 reads were drawn from the 9,534,180 primary reads mapped to the reference, not from all 10,112,631.
- L4, lines 81-83: table comparison was done in separate verification runs. The 22 mutants were run on dpgpu2; kernel files are unchanged in dpgpu5, GaDpHost.h and GpuDp.cu are not. The CUDA failure was simulated on chr22 and full-339, not genome.
- L5, line 89: correct against the original, but part one had lowered genome peak memory to 25.1 GiB; GPU alignment raises it to 29.8.
- L6, section 1: no ranges. chr22 upstream is 26.98-30.04 s (ratio 3.0-3.5 by repetition); full 12.2-12.5, genome 5.33-5.37.
- L7: upstream is not strictly deterministic: cpu-baseline chr22-1536 t20 r01 has 1 of 13,099 records on another graph path.
- L8, DP_PLAN section 15 and AGENTS.md G9 line: genome 5.34x is computed from rounded values; unrounded 5.3451, i.e. 5.35. The AGENTS.md heading still says "sürüyor".

## Verified
- Upstream runs: SHA 8340038130fa, no GA_ strings in the binary, no GA log line, no CUDA library. Same graph/read hashes, `taskset 0-19`, `-t 20`, `-x vg` and same `run_cpu.run_trial` timing as the gpu runs.
- GPU runs: on_gpu > 0, failed=0, returned=0, no error/fallback line; PCIe 23.83-24.39 GB/s before and after each.
- 45/45 GAFs: one record multiset per workload, upstream and gpu compared directly, genome included.
- Noise: governor performance; involuntary switches upstream 23k-361k, gpu 12k-124k. Highest full-339 value (r2, 228k) is the slowest run, not the median.
- All values in sections 1-3 and their ratios, the 0.8 % series difference (0.84 / 0.04 / 0.80), 83 % (83.2), memory medians, node counts 494.7 / 38.0 / 35.4 M, 19 of 22 mutants (8, 13, 14 not caught), durations 53 and 34 min, replay description (GaDpKernel.cuh).
- Two-series split: acceptable as worded; same evening, 6 minutes apart, stated in the report.
