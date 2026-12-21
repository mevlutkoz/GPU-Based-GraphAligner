# Independent review: 20 Dec reruns (gpu-final-main-rerun, gpu-final-main-rerun2, gpu-final-scaling2)

Reviewed 20 Dec 2026. Nothing was run except reading files, `compare_gaf.py`, and the scripts in this directory.
`summarize_final.py` was not used.

Files in this directory:
- `review.py`: per-run parsing and medians from raw `metrics.json`, `graphaligner.log` and `environment.json`, plus archive `trials.csv`.
- `review_output.txt`: full output of `review.py`.
- `per_run.csv`, `medians.csv`: the same data as tables.
- `gaf_compare.txt`: `compare_gaf.py --require-exact` output for each new run.

## Verdict

Every claimed number checks out against the raw files. The one difference is a 0.01 s rounding in one cell.

- All 30 new runs are GAF-exact against the archive.
- PCIe bandwidth is healthy in every new run.
- Mode wiring is correct in every new run.
- Runs were strictly serial.
- Exactly two runs are degraded: the rejected t8 r03 runs. Both were correctly kept out of the summary.

## 1. Integrity

- **Run directories:** all expected directories exist and each holds `metrics.json`, `graphaligner.log` and `alignment.gaf`.
  - rerun: M4 chr22-384, chr22-1536 and full-339 t8 r03; M5 full-339 t8 r03.
  - rerun2: M4 and M5 full-339 t20 r03.
  - scaling2: M7 and M7n, each with full-339 t4/t12/t16 and full-1536 t20, r01–r03 (24 runs).
  - The two rejected t8 r03 runs have no `index_stats.json`, because `run_gpu.py` raised the error before writing it. Their rows are still in `gpu-final-main-rerun/M{4,5}/trials.csv`. The summary excludes them through the log check.
- **Mode wiring** comes from `environment.json` (`index_mode`) and the binary path in each run's `metrics.json` command. The log lines confirm it.
  - **M4:** g8n binary; INDEX=gpu, MINIMIZER=cpu, GRAPHBUILD/GFALOAD/INDEXEXTRA=original. Logs show `MINGEN mode=cpu`, with no GBUILDFAST, GFALOADFAST or INDEXEXTRA lines.
  - **M5:** the same, with MINIMIZER=gpu and `MINGEN mode=gpu`.
  - **M7:** g8n binary; gpu/gpu/cpu/fast/fast. Logs show GBUILDFAST, GFALOADFAST and 2 INDEXEXTRA lines.
  - **M7n:** the same settings with the `gpu-build-g8n-native` binary.
  - All VERIFY switches are 0.
  - Every run has IDXB lines equal to its worker count.
  - `review.py` found 0 wiring issues.
- **Binary SHA-256 in `environment.json`:** g8n `3c19cd8d…b05a9`, g8n-native `b66b1d8a…ff7a`. Both match the current files and `inputs.sha256` in scaling2 and rerun2.
  - The `final_main.json` (`a90a80c9…`) and `final_scaling.json` (`c19f736c…`) hashes also match.
  - The `run_gpu.py` hash in rerun2 (`aefafc28…`) also matches.
  - The matrix embedded in each `environment.json` equals the current matrix file.
  - `gpu-final-main-rerun` has no `inputs.sha256`; its `environment.json` carries the binary SHA.
  - Kernel is `6.8.0-149-generic` for all runs.
- **order.log return codes:**
  - rerun: M4 r3 rc=1 and M5 r3 rc=1. Both are expected: the t8 r03 run was rejected, so t20 r03 never started.
  - rerun2: M4 rc=0 and M5 rc=0.
  - scaling2: all 6 invocations rc=0, finishing with `=== done 21:06:24`.
- **PCIe check lines (`pcie_bw`, pinned host-to-device):**
  - rerun: 23.43 and 24.39 GB/s.
  - scaling2: 24.01–24.41 GB/s, checked before every invocation.
  - rerun2: 24.17 GB/s, logged only before M5. **No check is recorded before rerun2 M4.** This does not affect the result, because the log-based bandwidth below is normal.
- **Serial execution:** I computed start = log mtime − wall_s for all 30 runs. There is no overlap and no gap longer than 2 s, except 21:06:24 → 21:07:55, the gap before rerun2.
- **Summary order:** `gpu-final-summary.csv` (21:13:14) and the Excel files (21:13:45) were written after the last run finished (21:13:00).

## 2. PCIe health (from logs)

I computed the GB/s figures two ways:
- **Index:** the sum of `GPUIDX bucket` `h2d_bytes`, divided by the sum of `h2d_ms`, and also by the sum of `event_h2d_ms`.
- **Minimizer:** `GPUMIN` `h2d_bytes` divided by `h2d_ms`, and by `event_upload_ms`.

| Runs | Index H2D (h2d_ms) | Index H2D (event) | GPUMIN H2D |
|---|---|---|---|
| scaling2, 24 runs | 14.08–23.05 | 19.14–24.53 | 10.09–11.07 |
| rerun2 M4 / M5 | 15.56 / 16.92 | 20.24 / 22.34 | – / 10.77 |
| rerun M4 chr22-384 / chr22-1536 | 19.61 / 19.01 | 21.33 / 19.83 | – |
| rerun t8 r03 M4 / M5 (rejected) | 16.60 / 16.39 | 22.90 / 23.61 | – / 10.86 |

- **No new run is under 5 GB/s.** The lowest are idx 14.08 (M7 t16 r02) and GPUMIN 10.09 (M7 t16 r03).
- About 10.8 GB/s is the normal GPUMIN figure: the clean main r01/r02 runs show 10.07–10.77.
- For contrast, the excluded `gpu-final-main` r03 runs of M4 (all workloads) and M5 (full-339 t8/t20) show 1.48–1.62 GB/s. That is the Gen1 fault, and those runs are rightly excluded.

## 3. Degraded / fallback

- **Lines containing "degraded":** only `gpu-final-main-rerun/M4/full-339-p-physical-t08-r03` and `.../M5/full-339-p-physical-t08-r03` have them, 2 each.
  - Both read `GPUIDX degraded reason=full_pipeline_does_not_fit` for buckets n=355,240,980 and n=352,420,231.
  - No other run in gpu-final-main, gpu-final-main-rerun, gpu-final-main-rerun2 or gpu-final-scaling2 has one.
- **Non-"none" fallback lines and "out of memory" lines:** none in any run. Every `GPUIDX summary` reports fallbacks=0 and retries=0.
- **IDXB full=0 per run:**
  - t4 (M7 and M7n, 6 runs): **4/4 full=0**. Each bucket has `batches=2`, giving 8 batches per run. There are no degraded lines and oom_events=0.
  - All t12, t16, full-1536 t20 and full-339 t20 runs: **0/N**.
  - Rejected t8 r03 runs: **2/8** each, which are the two degraded buckets.
  - The claim holds.
- **Note: multi-batch is "partial GPU" just like degraded.** The source (`GpuIndex.cu`) explains why.
  - A bucket with n > capacity takes the multi-batch path, which only groups on the GPU.
  - On the GPU side, the t4 logs show `mphf_ms=0 place_ms=0`.
  - On the CPU side, IDXB shows `bbhash_ms` of 7.8–11.1 s and lookup/scatter of 12–18 s per bucket.
  - So t4 does the same CPU work as the degraded path; only the label differs.
  - `run_gpu.py` rejects `degraded` runs but accepts multi-batch runs. This is by design, and the Excel "Kısmi GPU kova 4/4" column discloses it.
  - It explains why t4 index time is 58.8 s, against 10.1 s at t8.
- **Note: t8 full-339 sits at the VRAM edge.**
  - In `gpu-final-main` r01–r03, both large t8 buckets ran with full=1. However, `GPUIDX summary oom_events` was 1 in M4 r01, M4 r02, M5 r03 and M6 r03, and 0 in M7/M7n.
  - In rerun r03, oom_events was 6 (M4) and 5 (M5), and the two buckets degraded. `used_mib_after_context` was 427/414 MiB here, against 373–393 MiB earlier, after the reboot.
  - Whether t8 gets the full GPU pipeline is therefore run-dependent. M4/M5 t8 stay at n=2. The M7/M7n t8 values in the summary (main r01–r03) had no OOM events.

## 4. Medians recomputed from raw metrics.json

Run selection was as specified. Values are the median of raw values, rounded to 2 decimals.

| Workload | t | Mode | n | wall | load | build | index | align | RSS GiB | vs summary.csv |
|---|---|---|---|---|---|---|---|---|---|---|
| full-339 | 4 | M7 | 3 | 122.81 | 4.08 | 3.63 | 58.82 | 55.98 | 35.69 | equal |
| full-339 | 4 | M7n | 3 | 122.24 | 4.06 | 3.66 | 60.21 | 53.94 | 36.78 | equal |
| full-339 | 12 | M7 | 3 | 42.02 | 4.14 | 3.58 | 9.70 | 24.28 | 25.73 | equal |
| full-339 | 12 | M7n | 3 | 41.31 | 4.12 | 3.63 | 9.73 | 23.51 | 25.67 | equal |
| full-339 | 16 | M7 | 3 | 42.66 | 4.23 | 3.54 | 9.70 | 24.90 | 25.48 | equal |
| full-339 | 16 | M7n | 3 | 41.02 | 4.22 | 3.60 | 9.65 | 23.35 | 25.06 | equal |
| full-1536 | 20 | M7 | 3 | 79.94 | 4.27 | 3.51 | **9.37** | 62.46 | 25.20 | index: csv 9.38 |
| full-1536 | 20 | M7n | 3 | 76.95 | 4.25 | 3.55 | 9.40 | 59.45 | 25.14 | equal |
| full-339 | 20 | M4 | 3 | 164.06 | 17.87 | 81.77 | 43.10 | 20.86 | 32.79 | equal |
| full-339 | 20 | M5 | 3 | 140.18 | 17.56 | 81.33 | 20.04 | 20.82 | 24.60 | equal |
| chr22-384 | 20 | M4 | 3 | 10.40 | 0.59 | 2.49 | 1.82 | 5.42 | 2.30 | equal |
| chr22-1536 | 20 | M4 | 3 | 26.32 | 0.56 | 2.49 | 1.81 | 21.32 | 2.32 | equal |
| full-339 | 8 | M4 | 2 | 181.34 | 18.59 | 83.19 | 48.79 | 30.43 | 30.10 | equal |
| full-339 | 8 | M5 | 2 | 149.94 | 17.61 | 81.23 | 20.71 | 30.09 | 26.47 | equal |

- n, wall min/max and invol min/max also match the CSV in every row.
- **One mismatch:** the full-1536 M7 `index_s_med` is 9.37 here and 9.38 in `gpu-final-summary.csv`.
  - The raw median is 9.37497520800025.
  - `summarize_final.py` rounds each run to 4 decimals first (9.375) and then to 2. Python's round-half-even turns 9.375 into 9.38.
  - This is a double-rounding artifact of 0.005 s and has no practical effect.
- All claimed headline values match: 122.81 / 122.24, 42.02 / 41.31, 42.66 / 41.02, 79.94 / 76.95, 164.06, 140.18, 26.32 and 10.40.

## 5. GAF

- **compare_gaf:** `compare_gaf.py --require-exact` was run for all 30 new runs, including the 2 rejected t8 runs. **30/30 have rc=0.** reference_rows = candidate_rows = exact_common_rows in every case, with 0 rows only in the reference and 0 only in the candidate.
  - chr22-384: 2902 rows, against `cpu-baseline/chr22-384-all-t20-r01`.
  - chr22-1536: 13099 rows, against `cpu-postreboot/chr22-1536-all-t20-r01`.
  - full-339: 2647 rows, against `cpu-full-postreboot/full-339-all-t20-r01`.
  - full-1536: 18936 rows, against `cpu-full-gaps/full-1536-all-t20-r01`.
- **sorted_gaf_sha256** across every run in gpu-final-main, rerun, rerun2 and scaling2, rejected and excluded runs included:
  - One value per workload: chr22-1536 `688fe899…` (25 runs), chr22-384 `a38ae08b…` (25), full-339 `6ed2aaff…` (70), full-1536 `672d73ea…` (6).
  - Each equals the archive value.
  - The archive's second chr22-1536 hash, `2c7ad9a7…` from `cpu-baseline` t20 r01, is the known equal-score alternative path. No GPU run produced it.

## 6. Noise (involuntary_switches)

- **scaling2 groups are tight:**
  - t4: 1393–1522.
  - t12: 11753–12692.
  - t16: 4507–6246.
  - full-1536: 94616–111461. This is high in absolute terms but consistent across all 6 runs; the archive full-1536 upstream runs had 225k–645k.
  - Mild outlier: M7 t16 r03, at 6246 against 4996/5075, is also the slowest run of its group (43.34 s against 42.65/42.66). The median is unaffected.
- **Elevated runs in the combined M4/M5 groups:**
  - **gpu-final-main M4 chr22-1536 r01:** invol 264098 against 21454 for r02. It is also the slowest run (29.08 s against 26.25/26.32) and was already included in the earlier review. The median is unaffected.
  - **rerun M4 chr22-1536 r03:** invol 119537, 5.6× r02. Its wall of 26.32 s is in line with the rest and is the median value.
  - **gpu-final-main M4 chr22-384 r01:** invol 56867, wall 11.14 s, the slowest of the three.
  - **rerun M4 chr22-384 r03:** invol 19546, 3.3× r02 (5894). It was the first run after the reboot, started 20:31:03. Its wall of 10.40 s is the median.
  - **rerun2 M4 / M5 t20 r03:** 76850 / 36315, about 1.6× the main r01/r02 runs. Wall is unaffected: 164.06 against 162.98–164.28, and 140.68 against 139.81–140.18.
  - In all of these, the elevated runs do not move the median by more than the spread of the clean runs. I flag them but do not consider any of them disqualifying.

## 7. Archive upstream medians (Excel "Ölçekleme" sheet)

| Key | Source trials.csv | n | Walls (s) | Median | Claimed |
|---|---|---|---|---|---|
| full-339 t4 p-physical | cpu-full-gaps | 3 | 679.24, 718.14, 725.01 | 718.14 | 718.14 |
| full-339 t8 p-physical | cpu-full-postreboot | 3 | 448.21, 449.47, 470.39 | 449.47 | 449.47 |
| full-339 t12 p-and-e-physical | cpu-full-gaps | 3 | 392.26, 407.01, 411.23 | 407.01 | 407.01 |
| full-339 t16 p-smt | cpu-full-gaps | 3 | 383.44, 386.29, 404.08 | 386.29 | 386.29 |
| full-339 t20 all | cpu-full-postreboot | 3 | 346.76, 350.36, 351.08 | 350.36 | 350.36 |
| full-1536 t20 all | cpu-full-gaps | 3 | 389.55, 392.60, 408.17 | 392.60 | 392.60 |

- `cpu-baseline` also has one t8 run (456.21 s) and one t20 run (354.40 s) on the old kernel. They are not used, which is consistent with AGENTS.md.
- Placements and CPU sets match the GPU runs. For t4, both the archive and the GPU runs used CPUs 0,2,…,14, so 8 logical CPUs for `-t 4`.
- **Note on t4:** the fast paths size themselves to the CPU set, not to `-t`. GFALOADFAST and GBUILDFAST threads=8, and INDEXEXTRA frequencies threads=8. So M7 t4 load/build use 8 threads.
- All 12 Excel speedups recompute exactly from these values, for example 718.14 / 122.81 = 5.848.
- **These are cross-series comparisons:** different days and series, same binary and inputs. The sheet note says so.
  - For t20 the sheet gives 9.06× against archive 350.36. The in-series headline (M1 340.22 / M7 38.67) is **8.80×**.
  - For t8 the sheet gives 9.32× (449.47) against an in-series 9.22× (444.66).
  - The two figures should not be quoted interchangeably. Only t8 and t20 have an in-series M1; t4, t12, t16 and full-1536 have only the archive comparison.
- **t12 → t16 → t20 is flat:** M7 runs 42.02 → 42.66 → 38.67 s. t16 (p-smt, 0–15) is slightly slower than t12 (p-and-e-physical) for M7 and slightly faster for M7n. Because the placements differ, it is not a pure thread-count series.

## Mismatches found

1. `runs/gpu-final-summary.csv`, row full-1536 / 20 / M7, `index_s_med` = 9.38. The raw-median value is 9.37 (9.37497520800025). This is double rounding in `summarize_final.py`. Cosmetic.
2. `runs/gpu-final-main-rerun2/order.log` has no PCIe check before M4; one is logged only before M5. This is a process gap. The data are fine (log H2D 15.56/20.24 GB/s).

No other mismatch was found.
