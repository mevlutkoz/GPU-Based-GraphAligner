# Independent review: post-G8 fix round (21 Dec 2026)

Reviewer: independent agent. I checked the code, logs and CSVs directly and did not rely on the docs. Nothing outside this
directory was modified. I did not rebuild CUDA, did not run the full graph and did not run any measurement series.

Re-runs (all outputs in this directory):
- `fixtures/` + `test_summarize_final.log`: `python3 gpu/test/test_summarize_final.py` → PASSED, 44/44 OK, rc=0.
- `test_gpu_index.rerun.log`: `post-g8-tests/bin/test_gpu_index` (full mode) → `PASSED: 0 failure(s)`, rc=0.
- `mutant_force_group.rerun.log`: `TEST_FORCE_PIPELINE=group ... --quick` → `FAILED: 35 failure(s)`, rc=1.
  `mutant_force_group.full.log`: same without `--quick` → 64 failures, rc=1.
- `empty-bucket-rerun/`: `bash gpu/test/run_empty_bucket.sh runs/gpu-build-g8q/GraphAligner.gpu` (tr_TR locale) → overall OK, rc=0.
- `empty-bucket-rerun-Clocale/`: same run with `LC_ALL=C.UTF-8` → **overall FAIL, rc=1** (see M1).

## Findings

### Medium

**M1. `gpu/test/run_empty_bucket.sh:23`: the FAIL counter depends on the locale and fails falsely under C/English locales.**
`fail=$(grep -ci 'FAIL' ...)` is case-insensitive. The GPU logs contain `GPUIDX summary ... register_failures=0`.
- Under `LC_ALL=C.UTF-8`, `grep -ci FAIL` matches that line. gpu-verify and gpu then get `fail=1` and the script exits 1 on a clean run. Reproduced in `empty-bucket-rerun-Clocale/summary.txt`.
- Under the machine's `tr_TR.UTF-8`, Turkish case folding (I ↔ ı) means `FAIL` does not match `fail`. The published run therefore passed. In this locale the check also misses any lowercase "fail…" message, although a lowercase abort would still show up as rc≠0.

The published evidence (`post-g8-tests/empty-bucket-g8q`) is valid; my tr_TR re-run reproduces it exactly. Fix: `grep -c 'result=FAIL'`, case-sensitive, or force `LC_ALL=C`.

**M2. `G8_FINAL_RAPOR.md:296` (§17, İndeks row): "g8h nsys profilinde … minimizer akışı + üretim ~4,4 sn" does not match its source.**
- g8h figures: `runs/gpu-profile/full339-t20-g8h/graphaligner.log` MINGEN `stream_ms=1886.9 generate_ms=3367.0 total_ms=5254.0`; NVTX `index_minimizer_generate` 5,349 s (`analyze_nsys.txt`). So g8h ≈ 5,3 s.
- The ~4,2 s figure comes from the g8n M7 final logs (`gpu-final-main/M7/full-339-all-t20-r0?`: total_ms 4157.7–4211.8).
- Either cite the g8n logs (~4,2 s) or give 5,3 s for g8h.

### Low

**L1. "92 vaka" is not a case count, and it is not deterministic** (`gpu/VALIDATION.md:107`, acceptance table in `G8_FINAL_RAPOR.md`).
- The concurrent-stress threads `printf` without synchronisation, so case lines interleave. "Lines ending in OK" came to 92 in `post-g8-tests/test_gpu_index.log` and 95 in my re-run of the same binary.
- Both runs contain exactly 96 runCase calls (`full=[01] batches=` prints) plus 7 other checks, which gives 103 OK tokens and 0 FAIL.
- §12's "72 vaka" for `--quick` counts every OK token (65 runCase + 7), so the two numbers are counted differently.
- Suggest "96 runCase vakası + 7 kontrol" and "65 + 7" for quick mode.

**L2. The mutant claim needs qualification** (`VALIDATION.md:107`, `PLAN.md:729`, acceptance table).
- "35 FAIL" was measured with `--quick` (log: `threads=4 buckets=12`); this is not stated. In full mode it is 64 FAIL, rc=1 (my re-run).
- Only one direction is mutation-tested: forcing group makes the [full] expectations fail. No mutant shows that the `kGroup` / `kMultiBatch` expectations would catch a wrong full path. By code reading they would (`EXPECT(int(result.full) == expect.full)`), so the expectation logic is not vacuous.

**L3. `G8_FINAL_RAPOR.md` §12:** `--quick` also shrinks the concurrent stress from 8×5 to 4×3 buckets (`test_gpu_index.cpp:333`). The text mentions only the omitted 40 M-record case.

**L4. `G8_FINAL_RAPOR.md` §14:** "GPU meşgul 3,39 sn (çekirdek 2,115 + memcpy 1,233)". 2,115 + 1,233 = 3,348. I recomputed the union from `profile.sqlite` over the `gpu_process_bucket` window: busy 3,390, kernels 2,115, memcpy 1,233, memset 0,042 s. The parenthesis omits the memsets.

**L5. `G8_FINAL_RAPOR.md` §11:** "120 koşunun hepsi … eşit" is stale. `runs/gpu-final-runs.csv` has 150 rows (120 original + 6 rerun + 24 scaling2), and all 150 have `gaf_archive=equal`. The statement is understated, not wrong.

**L6. `gpu/summarize_final.py` BINARY_SHA / `MODE_BINARY` hard-code g8n and g8n-native; `run_final_matrix.sh` also defaults to g8n.** §20 says a future measurement should use g8q. Every g8q run would then be excluded as `binary_mismatch` until the table is updated. This is correct behaviour for the existing series, but the docs do not mention the trap.

**L7. Summary presentation:** in the scaling family `gaf_exact_m1` is written as `0/0`, meaning "not applicable" (the per-run CSV says `not applicable`). It can be misread as "0 equal". The Excel scaling sheet does not show it.

**L8. `test_gpu_index.cpp` concurrency (pre-existing):** runCase calls `setenv`/`unsetenv` (`GA_GPU_PIPELINE`, `GA_GPU_MAX_RECORDS`) from 8 threads while the library reads `getenv`. That is a data race on `environ`. The `failures` counter was made atomic, but this race remains. It is harmless in practice because the values are identical.

**L9. ncu count-kernel cause stated as fact in two places.**
- The Excel ncu sheet note says "ekran watchdog'u yüzünden ölçülemedi; olası neden …", which mixes fact and hypothesis in one sentence.
- The `gpu/summarize_ncu.py` docstring says "killed by the display watchdog".
- The report and CUDA_AUDIT correctly say "olası neden; kesin kanıt yok". `ncu-g8n-count/raw.csv` shows Block/Grid Size `(0,0,0)` for that launch and ncu.log has no watchdog message, so the cause is unproven.
- The invalid-row handling itself is correct: count has 1 invalid launch, the other profiles have 0, and the row is excluded from the means.

**L10. `gpu/run_g8_checks.sh` always exits 0.** It has no aggregate status. This is outside the agreed scope, but it is the same class of problem as scope item 3. "chr22 rc=0" in `g8q-checks.log` therefore does not mean pass; the per-case lines do.

**L11. `gpu/REPRODUCE.md` §4 snippet:** it starts with `set -euo pipefail` and contains `exit 1`, so pasting it into an interactive shell closes the terminal on any failure. Also, the mutant line counts any non-zero exit as the expected failure, including a crash or a missing binary.

**L12. `run_final_matrix.sh`:** `sha256sum ... "$0"` runs after `cd "$(dirname "$0")/.."`. If the script is invoked from another directory (e.g. `bash benchmark/gpu/run_final_matrix.sh`), `$0` no longer resolves and `inputs.sha256` is silently incomplete. There is no `set -e` to stop it.

**L13. (informational) `GaIndexAlt.h:458`:** for n == 0 the VERIFY reference and the candidate both use a hard-coded 64. The width comparison is therefore tautological for empty buckets. That is acceptable, because upstream is UB there and the probe documents the measured 64. For n ≥ 1 the reference expression `log2(kmers.size())+1` is identical to upstream `MinimizerSeeder.cpp:444` (`log2(kmerPerBucket[thread].size())+1`), and the production path `startPosWidthFor` uses the same expression through `sdsl::int_vector::width(uint8_t)`.

**L14. (pre-existing, outside scope) `REPORT.md`:** `findChains 1,9 → 0,73 sn`, while PLAN.md 13.6 says 1.947 → 759 ms (0,76).

No high-severity findings. I found no bug that would wrongly accept or wrongly exclude a run in the real series.

## Code review notes (scope A)

- **log2(0) fix:** correct, and n ≥ 1 is unchanged (see L13). The g8q and g8n sources differ only in `GaIndexAlt.h`: a comment and the VERIFY reference width (`diff -r source/`, and the same in `patched-src.tar.gz`). `SHA256SUMS` in both build directories verify. The working-tree `gpu/src/*` equals `gpu-build-g8q/source/*`. The measured (non-VERIFY) path is identical to g8n.
- **test_gpu_index expectations:** they compare `result.full`, `stats.batches` (min/max) and `stats.retries`. `stats` is per call (local), so the checks are sound and not vacuous: the forced-group mutant gives 35 (quick) / 64 (full) FAIL.
- **run_sanitizers.sh:** a test is OK only if rc=0, exactly one PASSED line with 0 failures, and the sum of `ERROR SUMMARY: N` / `RACECHECK SUMMARY: N` is 0. If the sanitizer crashes there is no PASSED line, so it is FAIL. Leaks count through `--leak-check full` into the error summary and exit code. The fake-binary tests in `script-failpaths/` cover rc≠0 with PASSED, and rc=0 with a FAILED line.
- **summarize_final.py GAF handling:** `compare_gaf.py` prints JSON and exits 1 only when `--require-exact` sees a difference. On an exception it prints a traceback with empty stdout and exits 1; argparse errors exit 2. `gaf_compare` maps these cases:
  - JSON with only_rows > 0 and rc=1 → `differs`;
  - rc=0 with no difference → `equal`;
  - anything else → `tool_error`;
  - missing reference / candidate → `reference_missing` / `gaf_compare_error`.

  This is correct. Fixture cases r02, r03 and r04 cover it.
- **Duplicates:** only clean runs enter `seen`, so an excluded first copy does not block a clean rerun. Family regex: `gpu-final-main-rerun2` → `gpu-final-main` and `gpu-final-scaling2` → `gpu-final-scaling`. In the real data there are no duplicates: main M4/M5 r3 are pcie_degraded, so the rerun copies are kept.
- **Bucket classification:** uses the IDXB `mode`, `full` and `n` fields and the GPUIDX `retries` and `batches` fields, all of which exist in the real logs. Results: M2 = cpu 20/20 with partial 0; t4 = `gpu_multibatch` 4/4 (`batches=2 retries=0`, capacity ~446–448 M).
- **Shell exit codes:** `run_final_matrix.sh` collects failures and ends with `[ -z "$failed" ]`. `pcie_check` runs in the main shell and `exit 3` really exits. `run_final_rerun.sh` propagates 3 and 1 correctly. With `set -uo pipefail` and no `-e`, the `rc=$?` captures are correct.

## Confirmed claims

- Index unit test PASSED, 0 failures (96 runCase + 7 checks; see L1 for the "92"). Re-run reproduces it.
- Mutant `TEST_FORCE_PIPELINE=group --quick`: 35 FAIL, rc=1. Re-run reproduces it.
- Sanitizer: 8/8 OK. rc=0, PASSED line, 0 errors, 0 leaks, 0 race hazards. The tested binaries are byte-identical to `post-g8-tests/bin`.
- log2zero probe: gcc 14.1.0 (conda-forge), -O3, run-time n=0 → width 64. UBSan flags n=0 (`-inf is outside the range of … unsigned char`). n=5 is clean; 1023/1024/1025 → 10/11/11.
- Empty bucket (g8q): 1/20 buckets empty in the gpu, gpu-verify and cpu-verify modes. VERIFY gives 20/20 IDXVERIFY OK, including `n=0 … startpos=1`. All 3 GAFs are exactly equal to upstream mode.
- g8q chr22, 5 scenarios (allverify, junk-alloc, multichunk-multibatch, prepare-one, prepare-unlimited): 66 OK / 0 FAIL each, 20 IDXVERIFY each, GAF 13099/13099 exact, binary sha 18b80e52…. Environment and logs confirm `MALLOC_CONF=junk:alloc` and prepare_slots 1 and 0. I re-ran compare_gaf for allverify: rc=0.
- W05 (g8q): 4 expected paths, 12 OK / 0 FAIL, `GAINDEX mode=gpu verify=1`.
- Full allverify (g8q): 66 OK / 0 FAIL (IDXVERIFY 20, MINVERIFY 20, MINORDER 20, MINSTREAMCHECK 1, GBUILDVERIFY 2, GFALOADVERIFY 1, INDEXEXTRAVERIFY 2) and `live_bytes_after_finish=0`. GAF 2647/2647: I re-ran compare_gaf against `cpu-full-postreboot` and got rc=0.
- Summary equivalence:
  - All 40 groups match `summary-before` in n, GAF columns, medians and ranges, apart from rounding (old 2 decimals, new 4).
  - speedup_vs_m1 differs only in the 3rd decimal, because it is now computed from raw medians instead of rounded ones.
  - The set of 118 ok runs is identical. 32 are excluded: 6 main pcie_degraded, 24 scaling pcie_degraded, and 2 rerun t8 M4/M5 r3 (`run_gpu_not_accepted;gpu_degraded_or_fallback`; the logs show `GPUIDX degraded reason=full_pipeline_does_not_fit`).
- Independent medians from `metrics.json`:
  - t20 M1 340.2234, M7 38.6689, M7n 37.7344, M2 108.9261;
  - t8 M1 444.6622, M7 48.2169, M4 181.3431 (n=2), M5 149.9365 (n=2);
  - t20 M4 164.0642 and M5 140.1826 (r3 from rerun2);
  - t4 M7 122.8097; full-1536 M7 79.9417;
  - speedups 8.798 / 3.123 / 9.222 / 2.452 / 2.966.

  All match the summary CSV and §10.
- §9 transfers: bytes 4,92 / 17,29 / 17,29 / 11,35 GB, event medians 452 / 1483 / 819 / 624 ms, busy/idle 2838/212 ms. All match the summary.
- §10 scaling table (archive ratios, 3,18×, 78 %, invol 95–111 k, range 79,75–80,05) matches. GFA load uses `threads=8` at t4.
- §5/§8 scatterCounts nsys figures match `stats_cuda_gpu_kern_sum.csv`: g6b 217 050 085 ns / 20 = 10,85 ms; g8h 353 525 568 ns / 20 = 17,68 ms. ncu single call 11,0 ms with DRAM 27,4 % (`ncu-g8n-index2`, prof-g8n binary).
- §14 g8h figures match: index window 11,48 s, bucket window 4,42 s, H2D 17,29 GB @ 23,0, D2H 28,40 GB @ 13,9.
- CUDA-event spans: the index kKernel span and the minimizer gen span (CUB scan + memset + emit), and the upload span including allocations (`GpuMinimizer.cu:742–752`), are as described. The field rename to `*_kernel_span_ms` is consistent in the code and CSVs; no stale `*_kernel_event_ms` remains in the scripts or docs.
- `live_bytes_after_finish=0` in all 126 GPU-mode logs of the final series.
- Excel: ncu sheet count row has 1 launch, 1 invalid, n/a metrics. Scaling sheet "Kısmi GPU kova" shows t4 4/4 and 0/N elsewhere. The Özet sheet reproduces the summary.
- REPRODUCE.md now has separate `build_test.sh` / `build_test_minimizer.sh` calls.
