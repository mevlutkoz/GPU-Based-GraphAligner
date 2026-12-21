# Independent review: G8 final matrix numbers (20 Dec 2026)

Scope: read-only check of `runs/gpu-final-main/`, `runs/gpu-final-scaling/`, `runs/gpu-final.log`, `runs/gpu-final-summary.csv`, `runs/gpu-final-runs.csv`.
I did not run GraphAligner and did no timing. The only program I ran on the data was `compare_gaf.py`.
`summarize_final.py` was not used. The recomputation comes only from my own scripts in this directory:

- `recompute.py`: parses all 120 `metrics.json` + `graphaligner.log` files, giving `runs.json` / `runs.csv` (per-run bandwidth, VRAM, phases).
- `aggregate.py`: runs `compare_gaf.py --require-exact` for every run and computes the medians. It gives `recomputed_summary.csv`, `compare_gaf.log`, `agg.json` and `runs_with_gaf.json`. It then diffs the result against `gpu-final-summary.csv`.

Definitions I used:
- H2D bandwidth = sum(h2d_bytes)/sum(h2d_ms) over `GPUIDX bucket=` lines, and h2d_bytes/h2d_ms of the `GPUMIN chunks=` line.
- A run is degraded if the smaller of the two is < 5 GB/s.
- Median = statistics.median (mean of the two when n=2).
- VRAM per run = max(GPUMIN process_peak_mib, all GPUIDX bucket process_reserved_peak_mib, GPUIDX summary peak_reserved_mib); the table shows the median over runs.
- RSS GiB = peak_rss_kib/1048576.
- Speedup = M1 median wall / mode median wall (same workload and thread count).

## 1. Series integrity

- 120 run dirs: main 8 modes × 12 runs = 96, plus scaling 2 modes × 12 = 24. Every run has metrics.json, graphaligner.log and alignment.gaf.
- Mode wiring checked from the logs of full-339 t20 r01 for each mode. All 8 match `run_final_matrix.sh`:
  - M1: no MINGEN / IDXB / GPU lines, gb_add_nodes 75.8 s.
  - M2: MINGEN cpu, IDXB cpu, GFALOADFAST, INDEXEXTRA, gb_add_nodes 0.8 s, 0 GPU lines.
  - M3: IDXB gpu, upstream minimizer.
  - M4: MINGEN cpu + IDXB gpu.
  - M5: MINGEN gpu + GPUMIN.
  - M6: M5 + fast build.
  - M7: M6 + GFALOADFAST + INDEXEXTRA.
  - M7n: same as M7, using the `gpu-build-g8n-native` binary.
- Binary and matrix SHA-256 values in both `inputs.sha256` files match the current files (g8n 3c19cd8d…, g8n-native b66b1d8a…, final_main.json, final_scaling.json).
- Interleaved order: the main order.log orders are exactly `random.Random(rep).shuffle(M1..M7n)` for rep 1/2/3. Scaling is M7n,M7 every rep, which is also what the seeded shuffle gives. All 24 + 6 entries have rc=0. `gpu-final.log` is the concatenation of the two order.logs.
- **Anomaly (documentation):** both `inputs.sha256` files record `gpu/run_final_matrix.sh` as `eb46e644…`, but the file on disk is now `399bcc65…`. Neither order.log has any `pcie_check` line.
  - So the `pcie_check` guard in the current script (with its comment "fell back to Gen1 twice on 19-20 Dec") was added after these series ran. The series themselves ran without a PCIe guard.
  - The current script is therefore not byte-identical to the one that produced the data. Say so in REPRODUCE/VALIDATION.

## 2. PCIe incident and excluded set: CONFIRMED, exact

- Healthy runs (66 GPU runs):
  - GPUIDX H2D 13.89–22.53 GB/s (per-bucket up to ~24.5);
  - GPUMIN H2D 8.98–11.06 GB/s.
  - So GPUMIN is ~9–11 GB/s, a bit below the "10–20" you quoted.
- Degraded runs (30): GPUIDX 1.48–1.58 GB/s, GPUMIN 1.57–1.62 GB/s. There are no intermediate values, so the split is unambiguous.
- My degraded set equals your excluded set exactly: 6 main runs + all 24 scaling runs. No other GPU run is degraded, and `gpu-final-runs.csv` status/pcie_min_h2d_gbps/VRAM agree with mine on all 120 rows (0 differences).

| excluded run | idx H2D GB/s | GPUMIN H2D GB/s | wall s (invalid) |
|---|---|---|---|
| main M5 full-339-p-physical-t08-r03 | 1.50 | 1.62 | 176.32 |
| main M5 full-339-all-t20-r03 | 1.50 | 1.58 | 167.34 |
| main M4 chr22-384-all-t20-r03 | 1.57 | – | 10.95 |
| main M4 chr22-1536-all-t20-r03 | 1.56 | – | 26.32 |
| main M4 full-339-p-physical-t08-r03 | 1.50 | – | 192.04 |
| main M4 full-339-all-t20-r03 | 1.48 | – | 178.75 |
| scaling M7/M7n, all 24 runs (t4, t12, t16, full-1536 t20) | 1.48–1.58 | 1.57–1.62 | – |

- **Timing of the drop.** M5 chr22-1536 r03 finished 01:22:30 and was healthy (buckets 15–24.5 GB/s). The next run, M5 full-339 t08 r03, began then; its first GPU transfer came after load+build (~99 s, i.e. ~01:24:10), and every bucket was already degraded.
  - So the link fell between ~01:22:30 and ~01:24:10. That is consistent with "~01:23", but the logs cannot pin it more precisely.
  - Everything after it is degraded, through the end of scaling at 02:15.
- M1/M2: 0 GPUIDX/GPUMIN/GPUIDX-summary lines in all 24 runs, so they are unaffected by construction. In addition, no M1/M2 run fell inside the degraded window: M2 r3 ended 01:19:57 and M1 r3 ended 01:03:32.

## 3. Medians: claim vs recomputed

All 32 (workload, threads, mode) groups in `gpu-final-summary.csv` were recomputed. I checked n, wall med/min/max, load/build/index/align, cpu, RSS, VRAM, invol min/max, GAF and speedup.

- **0 real mismatches.**
- 6 differences of 0.01, all rounding: the summary takes the median of per-run values already rounded to 2 dp, while I take the median of the raw values. They are:
  - chr22-1536 M4 index 1.90 vs 1.89;
  - full-339 t8 M5 load 17.62 vs 17.61, index 20.70 vs 20.71, RSS 26.48 vs 26.47;
  - full-339 t20 M4 load 17.91 vs 17.92;
  - full-339 t20 M5 load 17.55 vs 17.54.
- Speedups agree to ±0.001 (M7n t20 9.016 vs 9.017; M7 t8 9.222 vs 9.221).

| claim | claimed | recomputed | |
|---|---|---|---|
| full-339 t20 wall M1/M2/M3 | 340.22 / 108.93 / 185.96 | 340.22 / 108.93 / 185.96 | match |
| full-339 t20 M4 (n=2) / M5 (n=2) | 163.63 / 140.00 | 163.63 / 140.00 (n=2 each) | match |
| full-339 t20 M6/M7/M7n | 62.79 / 38.67 / 37.73 | 62.79 / 38.67 / 37.73 | match |
| full-339 t8 M1/M2/M3 | 444.66 / 141.42 / 207.52 | 444.66 / 141.42 / 207.52 | match |
| full-339 t8 M4 (n=2) / M5 (n=2) | 181.34 / 149.94 | 181.34 / 149.94 | match |
| full-339 t8 M6/M7/M7n | 72.13 / 48.22 / 47.17 | 72.13 / 48.22 / 47.17 | match |
| chr22-384 t20 M1 … M7 / M7n | 12.12 … 6.75 / 6.39 | 12.12 … 6.75 / 6.39 | match |
| chr22-1536 t20 M1 … M7 / M7n | 28.55 … 22.60 / 21.37 | 28.55 … 22.60 / 21.37 | match |
| M7 full-339 t20 phases load/build/index/align | 4.25 / 3.51 / 9.44 / 21.29 | 4.255 / 3.508 / 9.437 / 21.291 | match |
| M7 full-339 t20 RSS / VRAM | 25.34 GiB / 7797.2 MiB | 25.34 / 7797.2 | match |
| speedup vs M1, full-339 t20 M7 / M7n | 8.798 / 9.017 | 8.798 / 9.016 | match |
| speedup vs M1, full-339 t8 M7 / M7n | 9.221 / 9.427 | 9.222 / 9.426 | match |

The full per-group table is in `recomputed_summary.csv`.

## 4. GAF exactness

- `compare_gaf.py <archive> <run>/alignment.gaf --require-exact` returns rc=0 for all 114 runs of chr22-384, chr22-1536 and full-339 (all 90 valid runs and the 24 excluded ones). The log is `compare_gaf.log`.
- Archive references:
  - chr22-384: cpu-baseline r01;
  - chr22-1536: cpu-postreboot r01;
  - full-339: cpu-full-postreboot r01.
- Not requested, but also checked: the 6 full-1536 scaling runs are exact against `cpu-full-gaps/full-1536-all-t20-r01` (rc=0).
- Within each workload, every run has the same `sorted_gaf_sha256`, M7n's native build included:
  - chr22-384 a38ae08b…;
  - chr22-1536 688fe899…;
  - full-339 6ed2aaff…;
  - full-1536 672d73ea….
- These values equal the archive trials.csv values. I also computed my own sorted-line SHA, using different serialization so the hash differs from metrics.json's: it gives a single value per workload, equal to the reference GAF's.
- Note: cpu-baseline chr22-1536 r01 has a different sha (2c7ad9a7…, the known equal-score alternate path). The chr22-1536 reference correctly uses cpu-postreboot.

## 5. Noise (involuntary_switches, valid runs)

Per mode (min–max, all workloads):

| mode | min | max |
|---|---|---|
| M1 | 3,182 | 161,629 |
| M2 | 3,048 | 91,515 |
| M3 | 2,600 | 52,887 |
| M4 | 5,894 | 264,098 |
| M5 | 2,389 | 22,520 |
| M6 | 2,429 | 23,957 |
| M7 | 2,376 | 25,167 |
| M7n | 2,237 | 24,871 |

Outliers:
- **M4 chr22-1536 r01 264,098 (wall 29.08 s), and M4 chr22-384 r01 56,867 (11.14 s).** These are the very first two runs of the series (23:21). With r03 excluded, M4 chr22 has n=2, so its median (27.66 / 10.67) is the mean of one noisy and one clean run. Treat the M4 chr22 numbers as weak.
- M1 full-339 t20 r01: 161,629 and the max wall 350.03 s (r02/r03 338.9/340.2). The median is unaffected.
- The full-339 t20 counts for M1/M2/M3/M4 are 20k–160k. The "clean ~24–35k" rule from AGENTS.md was derived for GPU-mode runs; the CPU-heavy modes naturally context-switch more at t20. The CPU archive t20 runs show 167k–192k.

## 6. M1 vs CPU archive (full-339)

| | M1 median | archive median | archive source | diff |
|---|---|---|---|---|
| t20 | 340.22 | 350.36 | cpu-full-postreboot r1–3 (351.08, 350.36, 346.76) | −2.89 % |
| t8 | 444.66 | 449.47 | cpu-full-postreboot r1–3 (470.39, 449.47, 448.21) | −1.07 % |

- The archive medians quoted (350.36 / 449.47) are from `cpu-full-postreboot` only.
- If the single cpu-baseline runs are pooled in (t20 354.40, t8 456.21), the medians become 350.72 and 452.84, and the diffs −2.99 % and −1.81 %.
- Either way M1 is within 3 %, slightly faster. GAF is identical.

## 7. Anomalies worth stating in the report

1. **VRAM at t8 > t20.** full-339 t8 VRAM medians are 10,462–11,371 MiB, against 5,077–7,797 MiB at t20. The cause is in the logs: the index bucket count equals the thread count, so t8 has 8 buckets of up to 355 M records (t20 has 20 buckets of ≤133 M).
   - The device has 11,909 MiB total. M4 t8 reaches 11,371 MiB (median; max 11,417 in M6 t8 r03).
   - `oom_events=1` (one failed cudaMalloc, absorbed by the cache: retries=0, fallbacks=0, live_bytes_after_finish=0, mallocs−frees=1 equal to that failed call) appears in M4 t8 r01 and r02, M6 t8 r03 and M5 t8 r03 (excluded).
   - These are valid, exact runs, but t8 runs at the VRAM edge. Report it rather than hide it.
2. **M2 peak RSS.** 46.71 GiB at t20 and 43.00 GiB at t8, against M1 30.18 / 31.01 and M7 25.34 / 27.07. The CPU-only optimized index costs about +55 % RSS at t20. M4 (CPU minimizer + GPU index) is also above M1 at t20 (33.02 vs 30.18).
3. The run script on disk differs from the one hashed at run time; the pcie_check was added afterwards (see section 1).
4. GPUMIN H2D healthy bandwidth is ~9–11 GB/s, not "10–20".
5. With n=2, M4/M5 medians are means of two runs. The M4 chr22 medians include the noisy first run of the series.

## 8. Not verified

- The physical PCIe link generation. I could find no nvidia-smi/lspci record in the series, so "Gen1" is an inference from ~1.5 GB/s. That inference is consistent with the earlier `gpu-profile/pcie-bw/*degraded*` note, which I did not re-run.
- The exact minute of the drop: the logs bound it to 01:22:30–~01:24:10.
- Whether any CPU-side effect of the incident touched runs before 01:22:30. Nothing in the bandwidth or wall data suggests it did.
- I did not re-derive `metrics.json` from raw `/usr/bin/time`-style sources, and I did not check `trials.csv` / `index_summary.csv` inside each mode directory. metrics.json was taken as the primary record.
