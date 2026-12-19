# G8 independent review (g8d)

Review target: the frozen g8d sources `runs/gpu-build-g8d/source/` (GpuIndex.cu/.h, GaIndexAlt.h, GpuMinimizer.cu/.h,
GaMinimizer.h). These are byte-identical (`cmp`) to `pristine/gpu/src/` in this directory, copied 19 Dec 00:01. The
coordinator's later edits to gpu/src (GA_GPUMIN_DEST) are **not** covered. The baseline is
`runs/source-snapshots/gpu-g7b-baseline.tar.gz`, unpacked in `baseline/`. The binary is
`runs/gpu-build-g8d/GraphAligner.gpu`, sha256 f83ab2bf…b3c0, which matches its SHA256SUMS.
run_gpu.py: the g8d-era fallback/leak logic, taken from `gpu/run_gpu.py` (copy: `rungpu/run_gpu.current-at-review.py`).
That copy already contains the new `--gpumin-dest` flag, which does not touch the checks reviewed here.
Every GPU job in this directory ran one at a time.

## 1. Bugs and weaknesses found (no correctness bug in the measured path)

| # | Sev | Where | Finding / concrete scenario |
|---|-----|-------|-----------------------------|
| 1 | Medium (robustness) | GpuMinimizer.cu 658-675 (mergeChunk), 1077-1084 (final check) | The host destination arrays are sized from the **counting** pass, but each merge writes using the **emit** pass's per-chunk `chunkCounts`. The `written != counts` check runs only after every merge. If the two passes ever disagree, the host heap overflows before the clean abort. In bitmap mode the emit is a separate computation (bitmapEmitKernel), not a rerun of the count kernel. Demonstrated: mutant `bitmap_read_index` ends in `corrupted size vs. prev_size` (glibc abort), not in the GPUMIN message. Fix: before merging chunk c, check `issued[b] + chunkCounts[b] <= counts[b]` for every b (and the sum against the tileOffsets total), then abort. |
| 2 | Low (latent) | GpuMinimizer.cu 28-30, 194-195, 304-318, 363-376 | No static_assert. The warp-0 shuffle scan assumes `kWords == 32` (one word per lane). The word order assumes `kTile == kPer*kBlock` and `kBlock % 32 == 0`. With kTile=2048, only 32 of 64 words would be scanned and the output would be silently wrong. Add `static_assert(kWords == 32 && kTile == kPer * kBlock && kBlock % 32 == 0)`. |
| 3 | Low (test coverage) | test_gpu_minimizer.cpp 270-277 | The comment says "8 resident allocations precede the chunk buffers". In the default **bitmap** variant there are 9: `flags` is the 9th. So `GA_GPUMIN_FAULT_OOM=8:1` hits the flags bitmap (falls back to striped), not the chunk buffers. Measured: bitmap `OOM once on chunk buffers: retry … retries=0`; g7 gives `retries=1`. The chunk-retry path of the default kernel is only partly exercised (8:3 → retries=2), and the test never asserts `retries > 0`. |
| 4 | Low (reporting) | GaMinimizer.h 482 vs 523 | After `MINGEN fallback=cpu`, the summary line still prints `MINGEN mode=gpu …`, so the parsed `minimizer_mode` is "gpu". The run is only identified through the `fallbacks` list or `gpu_fallback=1` in index_summary.csv (it is not in trials.csv). Observed in `rungpu/out-fallback-allverify`. |
| 5 | Low (harness) | run_gpu.py:232 | The leak check is skipped when the `GPUIDX summary` line is missing (`is not None`). Simulated in `rungpu/leakcheck-sim.txt`: a log with the summary removed is accepted, while live_bytes=4096 is rejected. The binary itself aborts on live≠0 (GaIndexAlt::finish), so this is a second layer only. Require the summary when `--mode gpu`. |
| 6 | Low (silent downgrade, partly pre-existing) | GpuIndex.cu:1139, GpuMinimizer.cu 752-758 | In both cases the run passes and is not counted as a fallback. (a) "full pipeline does not fit … grouping only" and the multi-batch path give `full=0`: the CPU BBHash tail runs. (b) If the bitmap allocation fails, the code switches to striped (only the `kernel=` field shows it). This matters for timing claims, not correctness. In all 7 measured full-graph logs checked, IDXB has full=1 in 20/20 buckets and kernel=2 for bitmap, so they were not affected. |
| 7 | Info | GpuMinimizer.cu:754 | `resident.ok = true` after the flags allocation fails is dead code: nothing allocates from `resident` afterwards. The mutant that removes it survives (equivalent). |
| 8 | Info | slotValue (GpuMinimizer.cu 205-217) | The `word - 1` underflow needs `word==0 && atOrBefore==0`. That happens only for positions before the first slot start, i.e. separator positions. A candidate j lies inside a valid window, so it is a non-separator node position and has a slot start ≤ j within 63 positions. slotValue is only called for candidates (short-circuit `minimizer && …`; bitmap: flagged bits only). The case is unreachable. |
| 9 | Info | bitmap memory | Bitmap adds `length/8` bytes of resident VRAM. On the full graph: process_peak 7797 MiB vs 6883 (g7/striped); device_used_peak 8268 vs 7346 MiB. |

Checked and found correct:
- Ballot word index `r*kWarps+warp` = local/32, since local = 32·(r·8+warp)+lane.
- Exclusive prefix + `popc(word & ((1<<lane)-1))`.
- `__ballot_sync` reached by all lanes: no early break in the striped loop.
- Shared-memory bounds: halo ≤ 31 → index ≤ kTile+61 < kTile+64.
- Tile-end/length guards; tileOffsets are 32 bit but bounded by kMaxChunkRecords = 2^26; `tile*kWords` is 64 bit.
- sBucket flush without a final sync is safe, because each thread reads only the entries it zeroed.
- In-place `cub::DeviceScan::InclusiveScan(segment, segment, …)`: CUB 2.8.2 (`CUB_VERSION 200802`) device_scan.cuh 1122-1124 documents d_in == d_out as in-place.
- Error-flag readback (GpuIndex.cu:1238) happens before segmentHead/place use minimal[]/startByMinimal.
- `minimal` is memset to 0xFF, so an unsettled key is flagged with bit 4.
- The CK_ALLOC classification keeps sticky errors fatal.
- RAII arena/accounting destruction order is correct: accounting runs before the lock is released.
- No partial sink output on minimizer fallback: overlap sink.allocate is on the merger thread, after planning.
- registerHost/unregisterHost pairing is guarded.

## 2. Unit tests (my builds: `unit-pristine/`, built by `scripts/build_tests.sh` from the frozen sources)

- `test_gpu_index` full: **PASSED: 0 failure(s)**, rc=0, 37 s (`unit-pristine/index-full.log`).
- `test_gpu_minimizer` full mode: **31/31 OK** with GA_GPUMIN_KERNEL=g7, with striped, with bitmap, and with the unset default (`unit-pristine/min-full-*.log`).

## 3. Mutation tests (`scripts/make_mutant.py`, results `mutants-min.txt`, `mutants-idx.txt`, logs `mut/*/`)

| Mutant | Caught by | Evidence |
|---|---|---|
| ballot_index (`warp*kPer+r` store+reads) | min unit test | striped 20 FAIL, bitmap 20 FAIL (g7 untouched: pass) |
| bitmap_read_index (emit decodes word wrongly) | min unit test (crash) | bitmap rc=134 `corrupted size vs. prev_size`; this crash is finding 1 |
| striped_inclusive (inclusive word prefix) | min unit test | striped 20 FAIL; bitmap 2 FAIL (only the OOM→striped cases) |
| bitmap_inclusive | min unit test | bitmap 18 FAIL |
| lane_mask_inclusive (`(2u<<lane)-1`) | min unit test | striped 20 FAIL, bitmap 20 FAIL |
| halo_short (last halo hash not computed) | min unit test | striped/bitmap FAIL then abort rc=134 |
| no_flags_fallback_reset | not caught | equivalent (dead statement, finding 7) |
| scan_exclusive (in-place scan → exclusive) | index unit test | abort: illegal memory access GpuIndex.cu:1255 |
| no_error_check / cas_nocheck / no_rank_guard / no_scatter_range (alone) | not caught | equivalent on correct input (defensive code); tested with injected corruption below |
| corrupt_dup (duplicate minimal index injected) | CAS detector | abort `error=8 total=999 n=1000` |
| corrupt_dup + cas_nocheck | total check | abort `error=0 total=999` |
| corrupt_dup + cas_nocheck + no_error_check | reference compare | FAILED: 19 failure(s) |
| corrupt_rank (rank ≥ unique injected) | rank guard | abort `error=5` (1 rank + 4 unsettled index) |
| corrupt_rank + no_rank_guard | scatter range check | abort `error=4` |
| … + no_scatter_range | total check | abort `error=0 total=0 n=1` |
| … + no_error_check | crash | illegal memory access GpuIndex.cu:1255 |
| run_gpu ignore-fallback (`rungpu/run_gpu_mut_ignore_fallback.py`) | run_gpu check | Same chr22 run with faults injected through `rungpu/wrapper_fault.sh` (GA_GPUMIN_FAULT_OOM=0:1, GA_GPUIDX_FAULT_OOM=0:100000): pristine rc=1 "A GPU stage fell back…", mutant rc=0. The log has 20 GPUIDX fallback, 20 cpu_group, 1 MINGEN fallback lines. |

Fallback output is correct on real data. In `rungpu/out-fallback-allverify` (pristine run_gpu, `--allow-fallback`, all VERIFY):
- IDXVERIFY 20/20, MINVERIFY 20/20, MINORDER 20/20 and the other VERIFY lines OK; 0 FAIL;
- GAF `--require-exact` rc=0 against cpu-postreboot chr22-1536.

## 4. Confirmation of the claimed numbers (raw logs)

- `g8d-allverify-full/full-339-all-t20-r01/graphaligner.log` (binary sha f83ab2bf…):
  - IDXVERIFY 20/20, MINVERIFY 20/20, MINORDER 20/20, GBUILDVERIFY 2/2, INDEXEXTRAVERIFY 2/2, GFALOADVERIFY 1/1, MINSTREAMCHECK 1/1 (7,667,694,946 positions, mismatches 0);
  - no FAIL line;
  - `GPUIDX summary … retries=0 fallbacks=0 … live_bytes_after_finish=0 busy_pinned_slots=0`;
  - 40× `fallback=none`; GPUMIN kernel=2, retries=0.
  - **Confirmed.**
- GAF vs `cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf`: `compare_gaf.py --require-exact` rc=0, 2647/2647 exact rows, 0 reference-only / candidate-only rows. The file sha differs only through row order. **Confirmed.**
- `g8d-chr22/summary.txt`: 7 cases (allverify, multichunk-multibatch, sync-nocache, group, kernel-g7/striped/bitmap), each run_rc=0, gaf_exact_rc=0, ok_lines=66, fail_lines=0. **Confirmed** (as written; I did not rerun them).
- `g8d-sanitizer-minimizer/summary.txt`: memcheck/racecheck/initcheck/synccheck × striped/bitmap all report 0 errors / 0 hazards, and every log ends PASSED (29 cases). These are `--quick` runs and the g7 kernel is not included. **Confirmed.**
- `g8a-sanitizer/`: 4 tools × 2 tests rc=0, 0 errors, 0 leaks; logs PASSED (index 46 OK lines, minimizer 29). These used the **g8a** test binaries (quick mode). They do not cover the bitmap/striped kernels; g8d-sanitizer-minimizer covers those. I could not prove the g8a index source is byte-identical to g8d (the logs are from 23:33, GpuIndex.cu mtime is 23:30).
- Kernel timing (`runs/gpu-assess-g8d/*/full-339-all-t20-r01`, same binary sha, no VERIFY, 0 fallback lines, 20/20 full buckets):

  | variant | event_gen_ms | event_count_ms | gpu_busy_ms | kernel | wall_s |
  |---|---|---|---|---|---|
  | g7 r1/r2 | 1248.6 / 1242.8 | 1110.6 / 1105.6 | 3520.6 / 3566.5 | 0 | 47.27 / 48.66 |
  | striped r1/r2 | 694.0 / 696.7 | 597.7 / 599.4 | 3012.3 / 3010.6 | 1 | 46.80 / 47.04 |
  | bitmap r1/r2 | 270.6 / 266.6 | 603.0 / 604.4 | 2990.5 / 2977.8 | 2 | 46.83 / 46.64 |

  The claimed ranges match: g7 1243–1249 vs bitmap 267–271; 1106–1111 vs 603–604; 3521–3567 vs 2978–2991.
  - Caveat: these runs had involuntary_switches of 74k–109k, against ~24–35k for a clean run (AGENTS.md). So the wall_s values are not clean measurements. The event-based device times are much less sensitive to this.
