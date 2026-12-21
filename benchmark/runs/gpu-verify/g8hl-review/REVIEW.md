# Independent review: G8 changes g8g → g8l (g8h, g8i, g8j, g8k, g8l, -native variants)

Reviewer: independent agent, 19 Dec 2026. Scope: code changes between the archived source trees
`runs/gpu-build-g8g/source` … `runs/gpu-build-g8l/source`, the working scripts (`build_gpu.sh`, `run_gpu.py`,
`run_g8_checks.sh`), a recomputation of all claimed numbers from raw files, and mutation tests.

Files in this directory:
- `recompute.py`, `recompute.out`: my own script and output (per-run and per-mode numbers from metrics.json, graphaligner.log, alignment.gaf).
- `mutant.diff`: the env-gated mutations applied to a scratch copy of the **g8l archived** sources (not the working tree, see "Not verified").
- `mutant-BUILDINFO.txt`, `mutant-binary.sha256`: the mutant build.
- `mutation-runs.txt`: summary line + relevant log lines of each mutation run (chr22-1536 t20, `run_g8_checks.sh … allverify`).

Archive integrity: `sha256sum -c SHA256SUMS` passes for all 8 build directories (g8g, g8h, g8i, g8j, g8k, g8l, g8j-native, g8l-native).
Source deltas confirmed by `diff -rq`: g8g→g8h GpuIndex.cu; g8h→g8i GpuIndex.cu + GaIndexAlt.h; g8i→g8j GaIndexAlt.h (default 4→2);
g8j→g8k AlignmentGraph.cpp + GaGraphBuild.h; g8k→g8l GaMinimizer.h; g8j/g8j-native and g8l/g8l-native identical sources
(BUILDINFO `make_extra GA_EXTRA_CPPFLAGS=-march=native -ffp-contract=off`).

## Findings

No high-severity finding. No correctness defect found in the measured paths.

### Medium

**M1. All G8 assess runs exceed the project's own "clean run" context-switch criterion.** AGENTS.md says a clean full t20 run has
~24–35 k involuntary context switches (68–151 k = external load, G6 series discarded). Every run in gpu-assess-g8i/g8j/g8l/g8l-native
has 85,770–110,108 (per series: g8i 85,770–110,108; g8j 93,964–105,855; g8l 99,145–107,708; g8l-native 91,831–105,077; g8g series
for comparison 79,473–117,985). Earlier clean G4 full t20 runs: 24,070–35,215. At review time `ps` showed TeamViewer (~18 % CPU) and
VS Code running. I cannot tell whether the higher count comes from external load or from the G8 binaries (more short-lived thread pools);
either way the series do not satisfy the stated criterion. The interleaved design and narrow ranges (e.g. g8l-zeroserial 42.75–42.78 s)
make the *relative* comparisons plausible, but the absolute walls should not be reported as final until the final series runs on an idle
machine.

### Low

**L1. Zeroing verification depends on memory content (test gap, not a defect in g8l).** A mutant that drops the memset of `seq`,
`invalid` or `slotStart` (uninitialised `resize`, i.e. exactly the regression the RawVector change makes possible) passes **all** chr22
checks (66 OK, GAF exact) because the allocator hands out zero pages. Only with `MALLOC_CONF=junk:alloc` (jemalloc fills new allocations
with 0xA5) are these mutants caught (MINSTREAMCHECK sequence_mismatch ≈ 1.17e8). Suggest adding a `MALLOC_CONF=junk:alloc` case to
`run_g8_checks.sh`. The unmutated g8l binary passes allverify under junk:alloc (66 OK, 0 FAIL, GAF exact), which is positive evidence that no
consumed element of any Stream array (or any other allocation on that path) relies on fresh zero memory.

**L2. `GA_GPUIDX_PREPARE_SLOTS` parsing is lenient and the effective value is not logged** (`GaIndexAlt.h:65`). A non-numeric value gives
`strtoull` = 0 = unlimited without a message, whereas `GA_GPUIDX_UPLOAD`, `GA_MINSTREAM_ZERO` etc. abort on invalid values. `run_gpu.py:205`
does `int()` first, so runs through the harness are protected. No log line prints the limit (`GPUIDX init` prints `upload=` and `cache=`,
not the slots); it is only recoverable from `environment.json` (`ga_environment`) or indirectly from `prepare_wait_ms`.

**L3. PrepareSlots release is not RAII** (`GaIndexAlt.h:287` acquire, `:300` release). Between them only `resize`, `memset`,
`registerHost` run; `registerHost` aborts on fatal errors (no deadlock possible, the process ends), and a `std::bad_alloc` from `resize`
escaping a bucket `std::thread` calls `std::terminate`. So no reachable deadlock; but a scope guard would make it robust to future edits.
OOM fallback is not affected: the fallback decision is inside `processBucket`, after the release. No lock-order cycle: nothing between
acquire and release takes `gpuMutex`.

**L4. Stale comments.** `GpuIndex.cu:245–249` still documents the CAS check ("a slot that is already non-zero means two keys got the same
minimal index", "8 duplicate minimal index"), which g8i removed; the host message at `:1314` is correct. `GaMinimizer.h:116` refers to
`parallelZero()`; the function is `zeroResize`.

**L5. `run_gpu.py:252` weakens the "GPUIDX summary missing" check** to binaries in which a `GPUIDX bucket=… process_live_peak_mib=` line
was seen. A G8 binary that dies before its first bucket line (or where every bucket fell back) is no longer caught by this specific check;
the IDXB-count check, the fallback check and the process return code still apply. Acceptable, but worth knowing.

**L6. The PREPARE default 2 (g8j) is not distinguishable from 4 or 0 with 3 repetitions.** Wall medians g8h 45.45, p0 45.20, p2 45.09,
p4 45.25 s; ranges overlap (p2 44.91–45.16, p4 44.76–45.26, p0 45.04–45.29). Index phase medians p2 10.95 vs p4 11.06 s. The
per-bucket `prepare_ms` sum does fall clearly (p0 8.3–8.5 s → p2 2.74–2.75 s, summed over threads) but that is not wall time.

**L7. The g8h comment numbers ("event H2D 807-853 -> 960-977 ms") are per-mode medians.** Recomputed sums of `event_h2d_ms` per run in
gpu-assess-g8g: sync 786.0–1212.4 ms, overlap 827.5–1071.4 ms; medians assign-sync 853.4, zero-sync 806.5, assign-overlap 959.6,
zero-overlap 977.2 (match the comment). "No gain" is supported; "slower" only by medians.

**L8. `-march=native` notes.** Exactness: GraphAligner uses floating point for MAPQ (`AlignmentSelection.cpp:192, 207`: `pow`, `log`) and
E-values (`EValue.cpp`). GCC's default for C++ is `-ffp-contract=fast`; with `-march=native` FMA becomes available, so contraction could
change low-order bits. `-ffp-contract=off` removes that; without `-ffast-math`, GCC's vectoriser does not reassociate FP, and `pow`/`log`
are libm calls dispatched at run time (same code for both builds). No `__AVX*`/`__SSE*`/`__BMI*` conditional code exists in `src/`,
MEMfinder, BBHash (only `__builtin_cpu_supports("popcnt")` at run time in AlignerMain.cpp). So exactness is preserved by construction, and
empirically the GAF matched (full graph + chr22). The flag only affects GraphAligner's own objects (nvcc and the prebuilt MEMfinder library
are unchanged). Side effects: the binary is not portable to CPUs without the build host's ISA; `fin_asserts_post` was slower in the native
builds (g8j 2099 → 2483 ms, g8l 209 → 238 ms median) and the build phase +0.4 s (g8j) / +0.06 s (g8l); the wall gain comes from alignment
(−0.87 / −0.64 s) and MINSTREAM build (−118 / −86 ms).

**Info.** Zeroing `slotRank`, `slotDinode`, `slotMinOffset` is redundant: `slotRank` is written for every word (`GaMinimizer.h` loop over
`words64 + 1`), and every slot's `slotDinode`/`slotMinOffset` is written exactly once (slot count checked by the `running != slots` abort).
Only `seq`, `invalid`, `slotStart` (OR-written) need zeroing. Possible small saving of part of `zero_ms` ≈ 257 ms; not a correctness issue.

### Reviewed and found correct

- **Scatter without CAS (g8i).** `countByMinimal` is zeroed (`GpuIndex.cu:1297`), each count is ≥ 1 (bit 16 otherwise), all `m < unique`
  (bit 4 otherwise), and counts sum to n (run lengths of n sorted keys). If two ranks share a slot, one count is overwritten, so
  `total = n − (lost counts) < n` and the host aborts (`:1312`). No uint32 overflow: n < 2^32 is enforced (`cpuGroupable`, GaIndexAlt.h:262).
  A torn `kmerByMinimal`/`countByMinimal` pair from racing writers is only possible when a duplicate exists, which aborts. Mutant confirmed.
- **UPLOAD default (g8h).** Default flipped to sync in both the member initialiser and `init()`; `overlap`/`sync` accepted, anything else
  aborts. Logs show `upload=sync`.
- **PrepareSlots (g8i/g8j).** Mutex + condition variable, `notify_one` per release, limit read once (thread-safe static). Waiters cannot
  starve indefinitely since each holder releases after bounded work. chr22 cases prepare-one / prepare-unlimited / default passed (g8i).
- **parallelPostAsserts (g8k).** All 30 `assert` expressions are textually identical and in the same order as upstream's serial block
  (script check after stripping `g.`); loop bounds identical (`BigraphNodeCount()`, `intermediateBigraphNodeIDs.size()`, `NodeSize()`).
  All accessors used are `const` and touch no mutable state (`RankBitvector::get/rankOne` are const, no `mutable` members). The early
  `return` skips nothing: in upstream, after `finalized = true` there are only the asserts and the lap. `NDEBUG` is **not** defined for
  GraphAligner objects (BUILDINFO cxx_flags: `-O3 -g`, no `-DNDEBUG`; `-DNDEBUG` only for MEMfinder), and the assert strings
  (e.g. `g.chainNumber.size() == g.BigraphNodeCount()`) and `__assert_fail` are present in the g8k, g8l and g8l-native binaries, so the
  checks are active in the measured builds. `parallelRange`'s dynamic blocks cover the whole range (mutant on the last element fires).
  Only used when `GA_GRAPHBUILD_MODE=cpu`; other modes keep the upstream serial block.
- **RawVector / zeroResize (g8l).** `UninitAllocator::construct(U*)` default-initialises only for the no-argument form, so `resize()`
  leaves elements uninitialised while `assign(n, 0)` (serial path) and copies still construct values. `RawVector` is used only for the six
  Stream members; `orBits` was templated so no allocator-mixing conversions occur; `zeroResize` does clear + shrink + resize, then memsets
  the whole `[0, count)` in 1 MiB blocks; the parallelFor join orders the memsets before the node loop's atomic ORs. The GPU upload
  (`view()` → data pointers) reads arrays that are fully zeroed or fully written. Under `MALLOC_CONF=junk:alloc` g8l passes allverify.
- **build_gpu.sh GA_CXX_EXTRA.** Appended as one make argument `GA_EXTRA_CPPFLAGS=…` (makefile line 7 `CPPFLAGS += $(GA_EXTRA_CPPFLAGS)`),
  all objects rebuilt (symlinked objects removed), recorded in BUILDINFO `make_extra`. In the NO_JEMALLOC branch the array is rebuilt
  including the NVTX flags, so nothing is lost.

## Recomputed numbers vs claims

Full-graph verification runs (`runs/gpu-verify/<b>-allverify-full/full-339-all-t20-r01/`), all with every VERIFY on, GRAPHBUILD cpu,
binary path/sha from environment.json matching the build directory:

| Item | Claim | Recomputed | Status |
|---|---|---|---|
| g8i result=OK / FAIL | 66 / 0 | 66 / 0 | match |
| g8k result=OK / FAIL | 66 / 0 | 66 / 0 | match |
| g8l result=OK / FAIL | 66 / 0 | 66 / 0 | match |
| g8l-native result=OK / FAIL | 66 / 0 | 66 / 0 | match |
| fallbacks (any `fallback=` ≠ none; OOM/degraded lines) | none | 0 / 0 in all four | match |
| `compare_gaf.py … --require-exact` vs cpu-full-postreboot t20 | rc=0 | rc=0 for all four; 2647/2647 exact rows | match |

GAF note: the files are not byte-identical in line order to the reference (multithreaded output order), but the sorted line multisets are
identical (sorted sha256 prefix 323e7de727c0208f for the reference and all four), and `sorted_gaf_sha256` in metrics.json = 6ed2aaff….

chr22 checks (`runs/gpu-verify/<x>-chr22/`, recounted from each case's graphaligner.log and re-running compare_gaf): every case of
g8i (allverify, group, multichunk-multibatch, prepare-one, prepare-unlimited, sync-nocache, upload-overlap-multichunk), g8j, g8j-native,
g8k (allverify, multichunk-multibatch), g8l (allverify, minstream-serial, multichunk-multibatch), g8l-native: 66 OK, 0 FAIL, 0 non-none
fallbacks, GAF exact rc=0, binary = the named build. Matches the summary.txt lines.

Assess series (median of 3; walls in s, phase times from metrics.json `phases`, ms from logs):

| Item | Claim | Recomputed | Status |
|---|---|---|---|
| g8j wall (g8l series) | 44.81 | 44.81 [44.70–44.87] | match |
| g8l wall (g8l series) | 41.79 | 41.79 [41.72–42.30] | match |
| g8l-zeroserial wall | 42.76 | 42.76 [42.75–42.78] | match |
| fin_asserts_post g8j → g8l | ~2110 → ~211 ms | 2109.2 → 212.9 (zeroserial 210.6; all 6 g8l runs 206.8–215.4) | match |
| MINSTREAM build_ms g8j → g8l | ~1916 → ~1052 | 1916.1 → 1052.7 (zeroserial 1922.9; zero_ms 257.2 parallel vs 1120.7 serial) | match |
| g8l vs g8l-native wall (g8l-native series) | 41.90 vs 41.31 | 41.90 [41.59–42.04] vs 41.31 [41.06–41.31] | match |
| alignment g8l → g8l-native | ~21.98 → ~21.34 | 21.98 → 21.34 | match |
| g8h / g8i-p0 / p2 / p4 wall (g8i series) | (not stated numerically) | 45.45 / 45.20 / 45.09 / 45.25 | — |
| g8j vs g8j-native wall (g8j series) | (not stated) | 44.61 [44.36–44.65] vs 44.10 [44.07–44.16]; align 22.06 vs 21.19 | — |
| GAF exact, all assess runs | — | 36/36 (g8i 12, g8j 6, g8l 9, g8l-native 6) rc=0 and sorted-equal | — |
| involuntary switches | — | 85,770–110,108 (see M1) | — |

Other phase medians (g8l series, g8j → g8l): build_graph 6.82 → 4.90 s, minimizer_index 10.90 → 10.10 s, alignment 22.14 → 22.21 s,
load 4.50 → 4.50 s, gb_finalize 5375 → 3453 ms. The 3.02 s wall drop is accounted for by build (−1.92 s) and index (−0.80 s) plus noise.
Same binary g8j in two series: 44.61 (g8j series) vs 44.81 (g8l series), i.e. ~0.2 s between-series drift.
`summarize_assess_g8.py` on gpu-assess-g8l gives the same medians (44.81 / 41.79 / 42.76).

## Mutation tests

One mutant build from the **g8l archived sources** with env-gated mutations (`mutant.diff`), so one build covered all cases. Each run:
`bash gpu/run_g8_checks.sh <mutant> <out> allverify` (chr22-1536 t20, all VERIFY, GAF exact). Control (no env): 66 OK, GAF exact.

| Mutant | What it does | Result | Caught by |
|---|---|---|---|
| skip_seq | `seq` resized without memset | run_rc=0, 66 OK, GAF exact | **not caught** (fresh zero pages) |
| skip_invalid | `invalid` without memset | run_rc=0, 66 OK, GAF exact | **not caught** |
| skip_slotStart | `slotStart` without memset | run_rc=0, 66 OK, GAF exact | **not caught** |
| junk + skip_seq | as skip_seq, `MALLOC_CONF=junk:alloc` | abort, rc=1 | MINSTREAMCHECK sequence_mismatch=116583703 |
| junk + skip_invalid | as skip_invalid, junk:alloc | abort, rc=1 | MINSTREAMCHECK sequence_mismatch=116588613 |
| junk + unmutated g8l binary | junk:alloc only | run_rc=0, 66 OK, GAF exact | (negative control passes) |
| poke_seq | one `seq` word set to all ones | abort, rc=1 | MINSTREAMCHECK sequence_mismatch=28 |
| poke_invalid | one `invalid` word all ones | abort, rc=1 | MINSTREAMCHECK sequence_mismatch=64 |
| poke_slotStart | one `slotStart` word all ones | abort, rc=1 | always-on check "slot count mismatch 3741817 != 3741754" |
| assert last_inter | `lastDinodeLength` check fails for the **last** intermediate (tail block of parallelRange) | abort, rc=1 | assert at GaGraphBuild.h:626 (mutant numbering) |
| assert first_bigraph | `intermediateLenSum` check fails for bigraph node 0 | abort, rc=1 | assert at GaGraphBuild.h:602 |
| dup | `minimal[unique-1] = minimal[0]` before scatter | abort, rc=1 | "GPUIDX mphf/placement check failed: error=0 total=2677862 n=2678516" |

Interpretation: every injected corruption with non-zero content is caught; the three "missing memset" mutants are only caught when the
allocator does not return zero memory (finding L1).

## Not verified / caveats

- No full-graph mutant runs (chr22 only). No full-graph run under `junk:alloc`.
- The nsys-based claims in comments (CAS 217 → 354 ms over 20 buckets; first bucket reached GPU after 0.51 s; fin_asserts_post 2.1 s from
  the g8h profile) were not recomputed from the profile.
- The working tree changed during the review (`gpu/src/GaGraphBuild.h`, `gpu/patch_graphbuild.py` modified at 16:06, after the g8l build);
  those later edits are outside this review. My mutant build used the g8l archived sources and scripts, not the working tree.
- Whether the high involuntary-switch counts come from external load or from the binaries was not determined (M1).
- Disclosure: while cross-checking I ran `gpu/summarize_assess_g8.py runs/gpu-assess-g8l`, which rewrites
  `runs/gpu-assess-g8l/assess_summary.csv` (mtime now 16:15:04). It was regenerated by the same script version (script mtime 14:45, before
  the series) from unchanged raw files, so its content should be the same as before, but I could not compare against the old bytes.
