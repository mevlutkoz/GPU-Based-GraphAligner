# GPU-Based-GraphAligner

A detailed CPU benchmark of [GraphAligner](https://github.com/maickrau/GraphAligner) (Rautiainen and Marschall, 2020), followed by CUDA acceleration of the bottlenecks found by measurement.

Order of work: paper review → CPU benchmark → moving the bottlenecks to the GPU → CPU vs GPU comparison. The upstream code is a submodule under `GraphAligner/`, pinned to commit `3c048f2`. The upstream repository itself is not modified; every change is applied as a patch at build time (`benchmark/gpu/patch_*.py`).

## Results at a glance

Every measurement has two inputs: a **graph** (the reference) and a set of **reads** (DNA fragments from one person, HG00096, Oxford Nanopore). In all headline results the graph is the full human pangenome graph (HPRC v2.0 CHM13, 897 MB, all chromosomes); only the read set changes:

| Read set | Where the reads come from | Reads | Used for |
|---|---|---|---|
| 339 reads | all reads mapped to one 100 kb region of chr22 (20,000,001–20,100,000) | 339 | headline numbers below |
| 1,536 reads | random, from chr22:18–24 Mb | 1,536 | more reads on the full graph |
| 4,000 reads | random, from **all 25 chromosomes** (among the 9.53 M mapped primary reads) | 4,000 | genome-wide check, CPU vs GPU |

A small chr22-only graph (23 MB) was used during development for fast tests (scaling section). Run time has two parts: one-time work per graph (loading, construction, index), which does not depend on the number of reads and is what was accelerated; and alignment, which grows with the number of reads and was not moved to the GPU. With few reads the gain is large; with many reads it shrinks.

Full graph, 339 reads, 20 threads:

| | Wall time | Speedup |
|---|---|---|
| Original GraphAligner (CPU) | **340.22 s** | 1× |
| CPU-side improvements only | 108.93 s | 3.12× |
| **Final version (CPU + GPU)** | **38.67 s** | **8.80×** |

- With 8 threads: 444.66 → 48.22 s (**9.22×**).
- The output (GAF) of every valid run is **record-for-record identical** to the original program's output (`compare_gaf.py --require-exact`).
- All values are medians of 3 repetitions. All modes were measured in the same series, interleaved in a different order in each repetition (`benchmark/runs/gpu-final-main`); a few runs lost to a PCIe drop were re-measured after a reboot in the rerun series of the same family (`gpu-final-main-rerun`, `-rerun2`).
- Where the gain comes from: fixing serial steps on the CPU alone gives 3.12× (340 → 109 s); the GPU adds another 2.82× on top (109 → 38.7 s).

## Genome-wide random sample (all chromosomes)

The 339-read workload comes from one region of chr22. To check the whole genome, 4,000 reads were drawn at random from all chromosomes of HG00096 and aligned to the same full graph (`benchmark/runs/genome-sample/`):

- HG00096 has 10,112,631 primary reads; 9,534,180 are mapped to T2T-CHM13. The sample takes the first 4,000 mapped primary reads by sha256(salt + read name), the same rule as the chr22 inputs (`benchmark/prepare_genome_sample.py`). It covers all 25 chromosomes (chr1–22, X, Y, M): 31.39 Mb, median read length 4,650 bp, longest 113,700 bp.
- All 4,000 reads produced alignments, on every chromosome, with the original program and with the final version.

| Mode (20 threads) | Wall (s) | Load + build + index (s) | Alignment (s) | Speedup | GAF equal to original |
|---|---|---|---|---|---|
| Original CPU (M1) | 548.12 | 325.90 | 222.06 | 1.00× | reference |
| CPU improvements only (M2) | 317.88 | 90.66 | 227.07 | 1.72× | 2/2 |
| **Final version (M7)** | **243.17** | **17.45** | **225.39** | **2.25×** | **2/2** |

- Medians of 2 repetitions: in the third repetition the PCIe link of the GPU dropped to Gen1 and the series stopped itself; the remaining run of that repetition was excluded by the rules. Repetitions differ by 0.25 s (final) and 8.1 s (original).
- The one-time work (graph loading, construction, index) drops from 325.9 s to 17.5 s. Alignment, which was not moved to the GPU, is 93% of the final run here, so the end-to-end gain is 2.25×. A full HG00096 run has about 2,500 times more reads than this sample; there, alignment would dominate even more and the end-to-end gain would approach 1× unless alignment itself is accelerated. This last point is an extrapolation from the two measured workloads, not a measurement.

## Before / after by stage

Same measurement (full-339, 20 threads, seconds):

| Stage | Original | Final | Speedup | What was done |
|---|---|---|---|---|
| Minimizer index | 221.39 | 9.44 | 23.5× | Minimizer generation and bucket construction (sorting, BBHash, position arrays) on the GPU; remaining serial steps parallelized |
| Graph construction | 80.52 | 3.51 | 23.0× | Node insertion loop rewritten as a multithreaded CPU path |
| Graph loading (GFA) | 17.27 | 4.25 | 4.1× | gzip decompression with ISA-L in a separate thread, parallel sequence encoding |
| Alignment (DP) | 20.95 | 21.29 | unchanged | Not modified |
| **Total** | **340.22** | **38.67** | **8.80×** | |

In the final version, 21.3 s of the remaining 38.7 s is alignment. The more reads, the larger the alignment share (see scaling and the genome-wide sample).

## Step-by-step contribution

Each row adds one step to the previous one. All were measured with the same binary (`runs/gpu-build-g8n`; M7n uses the same sources built with `-march=native`), modes selected by environment variables.

| Mode | Enabled | 20 threads (s) | Speedup | 8 threads (s) | Speedup |
|---|---|---|---|---|---|
| M1 | Original | 340.22 | 1.00× | 444.66 | 1.00× |
| M2 | CPU-side improvements only (no GPU) | 108.93 | 3.12× | 141.42 | 3.14× |
| M3 | G2: index bucket construction on the GPU | 185.96 | 1.83× | 207.52 | 2.14× |
| M4 | + optimized CPU minimizer generation | 164.06 | 2.07× | 181.34 ¹ | 2.45× |
| M5 | G3: minimizer generation on the GPU | 140.18 | 2.43× | 149.94 ¹ | 2.97× |
| M6 | G4: + fast graph construction | 62.79 | 5.42× | 72.13 | 6.16× |
| M7 | G5 + G6: + fast GFA loading, parallel index steps = **final version** | **38.67** | **8.80×** | **48.22** | **9.22×** |
| M7n | M7 built with `-march=native` | 37.73 | 9.02× | 47.17 | 9.43× |

¹ n=2. The third repetition was first lost to a PCIe drop; when re-measured after a reboot, the full GPU path did not fit in GPU memory (the card also drives the display) and the run was rejected by the acceptance rules.

## What was done where

| Step | Topic | Source | Result |
|---|---|---|---|
| G2 | Heaviest index stage (bucket construction: radix sort, BBHash MPHF, position arrays) moved to the GPU | `benchmark/gpu/src/GpuIndex.cu`, `GaIndexAlt.h` | 20 of 20 buckets on the GPU, same result as upstream |
| G3 | Minimizer generation on the GPU (bitmap kernel: warp ballot + shuffle prefix sum) | `GpuMinimizer.cu`, `GaMinimizer.h` | 2,195,162,877 records, the same set as upstream in all 20 buckets; the 7.67-billion-position input stream identical to upstream, order included |
| G4 | Node insertion loop of graph construction, multithreaded | `GaGraphBuild.h` | 75.8 → 0.8 s |
| G5 | GFA loading: ISA-L decompression, parallel encoding | `GaGfaLoad.h`, `third_party/isa-l-2.30.0` | 17.3 → 4.3 s |
| G6 | Serial steps in the index (node_offsets, frequencies) | `GaIndexExtra.h` | 3.48 → 0.21 s and 8.18 → 0.11 s |
| G7 | GPU memory cache, pinned buffers, copy/compute overlap | `GpuIndex.cu`, `GpuMinimizer.cu` | Device memory reused; process VRAM peak of the final version 7.6 GiB (7,797 MiB, 20 threads) |
| G8 | Correctness fixes, new kernel, parallel Finalize / `findChains`, measurement rules | see `benchmark/G8_FINAL_RAPOR.md` | final version |

Details, measurements and validation for every step: `benchmark/gpu/PLAN.md` and `benchmark/G8_FINAL_RAPOR.md` (both in Turkish).

## Scaling and other workloads (final version)

| Workload | Threads | Final (s) | Original (s) | Speedup | Note |
|---|---|---|---|---|---|
| full-339 | 4 | 122.81 | 718.14 ² | 5.85× | Buckets do not fit in one GPU batch; part of the index stays on the CPU |
| full-339 | 8 | 48.22 | 444.66 | 9.22× | |
| full-339 | 12 | 42.02 | 407.01 ² | 9.69× | |
| full-339 | 16 | 42.66 | 386.29 ² | 9.06× | |
| full-339 | 20 | 38.67 | 340.22 | 8.80× | |
| full-1536 (1,536 reads) | 20 | 79.94 | 392.60 ² | 4.91× | Alignment is 78% of the total |
| chr22 subgraph, 384 reads | 20 | 6.75 | 12.12 | 1.80× | Small graph, short index |
| chr22 subgraph, 1,536 reads | 20 | 22.60 | 28.55 | 1.26× | Alignment dominates |

² Original time from a CPU series measured on a different day (`runs/cpu-full-postreboot`, `runs/cpu-full-gaps`); the original was measured in the same series only for 8 and 20 threads.

## Correctness

- **Output equality:** In 150 of 150 runs of the final matrix and the scaling series, the GAF is `--require-exact` equal to the original program's output.
- **In-stage verification:** Every GPU / fast path has a verification switch (`GA_*_VERIFY=1`); when on, the same work is also done by the original path and compared. On the full graph, 66 of 66 checks pass.
- **Tests:** unit tests, compute-sanitizer (memcheck, racecheck, initcheck, synccheck: 0 errors), empty-bucket test, synthetic graph (W05), mutation tests.
- **Independent check:** The numbers and validations were recomputed from raw files by a separate review (`benchmark/runs/gpu-verify/*review*`).
- **Measurement rules:** A run enters the median only if it passes every check: GAF equality, correct binary and mode, PCIe speed, no GPU memory leak, no fallback from the GPU path. The reason for every rejected run is in `runs/gpu-final-runs.csv`.

## Limitations

- **Alignment (DP) was not moved to the GPU.** As the number of reads grows, alignment determines the run time. The gain is large with few reads and shrinks with many (4.91× on full-1536; see the genome-wide sample above).
- **GPU memory:** The RTX 3060 has 12 GB and also drives the display. With 8 threads the largest buckets are at the limit; if they do not fit, the program falls back to the CPU in a controlled way and such runs are excluded from the measurements. With 4 threads the buckets do not fit in one batch and part of the index stays on the CPU.
- **PCIe link:** During the measurements the link dropped to Gen1 three times. The runs of the first two drops were filtered out automatically and measured again after a reboot; the third stopped the genome-wide series after two repetitions.

## Hardware and software

- Intel i7-12700F (8P + 4E, 20 logical), 125 GiB RAM, Ubuntu 22.04, kernel 6.8.0
- NVIDIA RTX 3060 12 GiB, driver 595.112.07, CUDA Toolkit 12.9.1, `sm_86`

## Documents (in Turkish)

- [`benchmark/G8_FINAL_RAPOR.md`](benchmark/G8_FINAL_RAPOR.md): final report (method, results, validation, limitations)
- [`benchmark/GraphAligner_Sonuclar.xlsx`](benchmark/GraphAligner_Sonuclar.xlsx): easy-to-read results workbook; [`benchmark/GraphAligner_CPU_GPU_Benchmark.xlsx`](benchmark/GraphAligner_CPU_GPU_Benchmark.xlsx): all runs and summaries
- [`benchmark/REPORT.md`](benchmark/REPORT.md): CPU benchmark and GPU stages
- [`benchmark/gpu/PLAN.md`](benchmark/gpu/PLAN.md): design and results log
- [`benchmark/gpu/VALIDATION.md`](benchmark/gpu/VALIDATION.md), [`CUDA_AUDIT.md`](benchmark/gpu/CUDA_AUDIT.md), [`OPTIMIZATION_RESULTS.md`](benchmark/gpu/OPTIMIZATION_RESULTS.md), [`REPRODUCE.md`](benchmark/gpu/REPRODUCE.md)

## Repository layout

```
benchmark/
  *.py                  CPU runs, aggregation, audit, GAF comparison, Excel generation, input preparation
  cpu_*_matrix.json     experiment matrices of the CPU series
  inputs/               chr22 subgraph, read FASTAs, manifests (SHA-256)
  profile/              A0 stage profile (CPU)
  gpu/
    src/                CUDA and C++ sources (GpuIndex.cu, GpuMinimizer.cu, Ga*.h)
    patch_*.py          patches applied to upstream
    build_gpu.sh        build
    run_gpu.py          one series run (with acceptance checks)
    run_final_matrix.sh final matrix / scaling / genome-wide sample series
    summarize_final.py  summary and acceptance rules
    matrices/           series matrices
    test/               unit tests, sanitizer, empty bucket, summary tests, PCIe bandwidth
    third_party/        ISA-L 2.30.0 (gzip decompression)
  runs/                 raw records of every measurement, validation and profiling run
data/HG00096/           339-read pilot FASTA
GraphAligner/           upstream (submodule, 3c048f2)
```

Not in the repository:
- **Compiled binaries:** their SHA-256 values are in each series' `environment.json`; rebuild from source.
- **GAF outputs:** stored compressed as `.gaf.gz`. Run `gunzip -k` before using them with `compare_gaf.py`.
- **Large inputs and the reference:** see "Data" below.
- **Raw profiler reports** (`*.nsys-rep`, `*.sqlite`, `*.ncu-rep`): they store the machine's environment variables, host name and local network addresses. Their summaries (`analyze_nsys.txt`, `stats_*.csv`, `summary.v2.txt`, raw ncu CSVs) are in the repository.

## Data

| File | Source | SHA-256 |
|---|---|---|
| `hprc-v2.0-mc-chm13.sv.gfa.gz` (project root, 897 MB) | [HPRC data catalog](https://data.humanpangenome.org/alignments) | `550ee634…f092` |
| `data/HG00096/HG00096.t2t.cram` (+ `.crai`) | [1kg-ont-vienna](https://github.com/1kg-ont-vienna/sv-analysis#data-collection) | |
| CRAM reference (only for the genome-wide sample) | CHM13 v2.0 ([analysis set](https://s3-us-west-2.amazonaws.com/human-pangenomics/T2T/CHM13/assemblies/analysis_set/chm13v2.0.fa.gz)) for 23 chromosomes; chrY (PARs N-masked) and chrM (rCRS) from the [EBI CRAM reference registry](https://www.ebi.ac.uk/ena/cram/) by MD5 | every chromosome checked against the MD5 in the CRAM header |

The CRAM is only needed to re-extract the read sets (`prepare_inputs.py`, `prepare_genome_sample.py`). The prepared FASTAs are in the repository. Full SHA-256 values are in `benchmark/inputs/manifest.json` and `genome_sample_manifest.json`.

## Build

```bash
git clone --recursive https://github.com/mevlutkoz/GPU-Based-GraphAligner.git
cd GPU-Based-GraphAligner

# 1. Build upstream (CPU reference; the GPU build uses its obj/ files)
mamba create --prefix "$PWD/.graphaligner-build-env" \
  --file GraphAligner/CondaEnvironment_linux.yml \
  --override-channels -c conda-forge -c bioconda -y
build_env="$PWD/.graphaligner-build-env"
CPLUS_INCLUDE_PATH="$build_env/include:$build_env/include/bamtools" \
  LIBRARY_PATH="$build_env/lib" \
  conda run --no-capture-output --prefix "$build_env" \
  make -C GraphAligner -j 8 bin/GraphAligner

# 2. CUDA environment
mamba create --prefix "$PWD/.graphaligner-cuda-env" --override-channels \
  --channel-priority flexible -c nvidia/label/cuda-12.9.1 -c nvidia -c conda-forge \
  cuda-toolkit=12.9.1 -y

# 3. GPU binary (for sm_86; on another GPU change -arch in build_gpu.sh)
bash benchmark/gpu/build_gpu.sh benchmark/runs/gpu-build-local
```

Profiling binary (jemalloc crashes under Nsight): `NO_JEMALLOC=1 bash benchmark/gpu/build_gpu.sh <dir>`.

## Quick try (one run)

After the build above, this aligns the genome-wide 4,000-read sample (in the repository) to the full graph with the original program and with the final version, and checks that the outputs are identical. Needs an NVIDIA GPU with 12 GB, at least 48 GB of RAM (peak RSS: 30.2 GiB original, 25.2 GiB final) and Python ≥ 3.10; on the 20-thread test machine the runs took ~9 min (original) and ~4 min (final).

```bash
# full HPRC graph (897 MB), checked against the SHA-256 used in all measurements
wget https://s3-us-west-2.amazonaws.com/human-pangenomics/pangenomes/freeze/release2/minigraph-cactus/hprc-v2.0-mc-chm13.sv.gfa.gz
echo "550ee634e1ae70c8345e7fea35601b6a1b25a99d319ebab413d82ad6c533f092  hprc-v2.0-mc-chm13.sv.gfa.gz" | sha256sum -c

bin=benchmark/runs/gpu-build-local/GraphAligner.gpu
reads=benchmark/inputs/HG00096-genome-4000.fa.gz

# original path (no environment variables)
/usr/bin/time -v $bin -g hprc-v2.0-mc-chm13.sv.gfa.gz -f $reads -a original.gaf -x vg -t 20

# final version
GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_INDEXEXTRA_MODE=fast \
  /usr/bin/time -v $bin -g hprc-v2.0-mc-chm13.sv.gfa.gz -f $reads -a final.gaf -x vg -t 20

python3 benchmark/compare_gaf.py original.gaf final.gaf --require-exact
```

The 339-read set behind the headline numbers is `data/HG00096/HG00096.chr22-20000001-20100000.fa.gz`; put it in `$reads` to reproduce those.

## Running and validation

Final-version mode: `GA_INDEX_MODE=gpu GA_MINIMIZER_MODE=gpu GA_GRAPHBUILD_MODE=cpu GA_GFALOAD_MODE=fast GA_INDEXEXTRA_MODE=fast`. Without these environment variables the program runs the original path.

```bash
cd benchmark
bash gpu/run_final_matrix.sh main       # M1–M7n × workloads × 3 repetitions, interleaved
bash gpu/run_final_matrix.sh scaling    # final version, 4/12/16 threads and full-1536
python3 gpu/summarize_final.py          # runs/gpu-final-runs.csv, runs/gpu-final-summary.csv

# genome-wide sample (needs the CRAM and its reference, see Data)
python3 prepare_genome_sample.py --reads 4000
OUT_OVERRIDE=runs/genome-sample/series bash gpu/run_final_matrix.sh genome      # M1, M2, M7
SUMMARY_PREFIX=genome-sample python3 gpu/summarize_final.py runs/genome-sample/series
python3 compare_gaf.py ref.gaf new.gaf --require-exact
```

Tests and all validation commands: [`benchmark/gpu/REPRODUCE.md`](benchmark/gpu/REPRODUCE.md). A full-graph run uses ~25–47 GiB of RAM; do not run other heavy jobs on the machine while measuring.

## License

GraphAligner is MIT licensed (`GraphAligner/LICENSE.md`). ISA-L is BSD-3 licensed (`benchmark/gpu/third_party/isa-l-2.30.0/licenses/LICENSE`).
