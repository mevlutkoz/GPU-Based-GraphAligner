# GPU-Based-GraphAligner

[GraphAligner](https://github.com/maickrau/GraphAligner) (Rautiainen and Marschall, 2020) aligns long DNA reads to a genome graph. This project measured where the original program spends its time and accelerated those parts, on the GPU with CUDA where it paid off and on the CPU elsewhere. **The output is record-for-record identical to the original program's output.**

The original code is a submodule under `GraphAligner/`, pinned to commit `3c048f2`, and is not modified: every change is applied to a copy at build time (`benchmark/gpu/patch_*.py`).

## Results: before and after

Human pangenome graph (HPRC v2.0 CHM13, all chromosomes) and 4,000 reads drawn at random from all chromosomes. Same machine, 20 threads, seconds:

| Stage | Before (original) | After (this project) | Speedup |
|---|---:|---:|---:|
| 1. Load the graph | 18.09 | 4.13 | 4.4× |
| 2. Build the graph | 81.58 | 2.99 | 27× |
| 3. Build the minimizer index | 226.53 | 9.35 | 24× |
| 4. Align the reads | 215.61 | 84.27 | 2.6× |
| **Total** | **541.70** (9 min 2 s) | **101.35** (1 min 41 s) | **5.3×** |

The same measurement on the two other inputs:

| Stage | Full graph, 339 reads: before | after | Speedup | chr22 graph, 1,536 reads: before | after | Speedup |
|---|---:|---:|---:|---:|---:|---:|
| 1. Load the graph | 18.13 | 4.12 | 4.4× | 0.58 | 0.20 | 2.9× |
| 2. Build the graph | 81.49 | 2.98 | 27× | 2.38 | 0.13 | 19× |
| 3. Build the minimizer index | 226.83 | 9.52 | 24× | 3.62 | 0.80 | 4.5× |
| 4. Align the reads | 21.07 | 11.34 | 1.9× | 22.28 | 7.49 | 3.0× |
| **Total** | **347.83** | **28.22** | **12.3×** | **28.90** | **8.71** | **3.3×** |

- "Before" is the untouched upstream program. Both programs ran alternately in one series, 3 repetitions each; the tables show medians (`benchmark/runs/gpu-dp-upstream/summary.csv`). In single repetitions the total speedup was 5.33–5.37× (4,000 reads), 12.2–12.5× (339 reads) and 3.0–3.5× (chr22).
- Every row is a median of its own and program start and exit are not a stage, so the stages do not add up exactly to the total.
- All 18 outputs are identical to the original's.

**Which speedup should you expect?** Stages 1–3 run once per graph, however many reads there are. Stage 4 grows with the number of reads. With few reads the total speedup is large (12.3×); with more reads it moves towards the speedup of stage 4 (2.6× on the random sample).

## Where the speedup comes from

The work had two parts. Part 1 accelerated the one-time stages (1–3), part 2 the alignment (stage 4).

**4,000 random reads** (seconds):

| Stage | Original | After part 1 | After part 2 (final) |
|---|---:|---:|---:|
| Load the graph | 18.09 | 4.28 | 4.13 |
| Build the graph | 81.58 | 3.59 | 2.99 |
| Build the index | 226.53 | 9.62 | 9.35 |
| Align the reads | 215.61 | 229.15 | 84.27 |
| **Total** | **541.70** | **247.11** | **101.35** |
| Speedup of this part | | 2.2× | 2.4× |

**All three inputs, total time** (seconds):

| Input | Original | After part 1 | After part 2 (final) | Part 1 | Part 2 | Together |
|---|---:|---:|---:|---:|---:|---:|
| Full graph, 4,000 random reads | 541.70 | 247.11 | 101.35 | 2.2× | 2.4× | **5.3×** |
| Full graph, 339 reads | 347.83 | 39.72 | 28.22 | 8.8× | 1.4× | **12.3×** |
| chr22 graph, 1,536 reads | 28.90 | 23.93 | 8.71 | 1.2× | 2.7× | **3.3×** |

The speedups of the two parts multiply. "After part 1" was measured in another series on the same evening (`benchmark/runs/gpu-dp-d5final/`, 3 repetitions). The final version ran in both series and its medians differ by at most 0.8%. The alignment code did not change in part 1; the difference between 215.61 and 229.15 s is therefore not an effect of that work on the alignment algorithm, and its cause was not investigated.

### Part 1, step by step

Full graph, 339 reads, 20 threads. Each row adds one step to the previous one:

| Step | Runs on | Total (s) | Speedup so far |
|---|---|---:|---:|
| Original code | CPU | 340.22 | 1.0× |
| Index: position tables (sorting, hashing) | **GPU** | 185.96 | 1.8× |
| Index: new minimizer generation method | CPU | 164.06 | 2.1× |
| Index: minimizer generation | **GPU** | 140.18 | 2.4× |
| Graph construction rewritten, multithreaded | CPU | 62.79 | 5.4× |
| Graph loading and the remaining serial index steps | CPU | 38.67 | 8.8× |

Earlier series (`benchmark/runs/gpu-final-summary.csv`), 3 repetitions; "original code" is here the original code path of the same binary. Without any GPU work, the CPU improvements alone reach 108.93 s (3.1×).

### Part 2: alignment time only

| Input | After part 1 | New CPU code | + GPU | Gain from CPU code and build flags | Gain from the GPU |
|---|---:|---:|---:|---:|---:|
| Full graph, 4,000 random reads | 229.15 | 156.09 | 85.28 | 1.47× | **1.83×** |
| chr22 graph, 1,536 reads | 22.65 | 13.19 | 7.53 | 1.72× | **1.75×** |
| Full graph, 339 reads | 22.01 | 14.50 | 11.53 | 1.52× | **1.26×** |

- **New CPU code:** AVX2 versions of the two hottest loops, built with `-march=native -DNDEBUG`. Roughly 30–40% of this step's gain comes from the build flags (an estimate across separate series).
- **GPU:** the result depends on the order in which graph nodes are processed, so the work cannot simply be reordered. The GPU computes many nodes ahead of time in parallel, then replays the original order and uses a stored result only if its inputs are identical. That is what keeps the output identical. This step also includes sorting the reads by length.
- **What stays on the CPU:** small jobs, very long reads and jobs that arrive while the GPU is full. In the 4,000-read sample about 3,200–3,300 large jobs per run go to the GPU.

## Try it yourself

All commands run from the repository root.

### 1. Requirements

- Linux x86-64, a CPU with AVX2, Python ≥ 3.10, git, [mamba](https://github.com/conda-forge/miniforge) (with plain conda, use `conda env create --prefix "$PWD/.graphaligner-build-env" --file GraphAligner/CondaEnvironment_linux.yml` for the first environment and `conda create` for the second; not tested). The compilers and the CUDA toolkit are installed into the project folder by the commands below.
- An NVIDIA GPU with 12 GB of memory and a driver that supports CUDA 12.9. Only an RTX 3060 (driver 595) was tested. The build targets the RTX 30 series (`sm_86`); for another generation see "Use it with your own data".
- Memory: 48 GB of RAM for the full graph (peak 30.2 GiB); the chr22 test peaks at 6.4 GiB.

### 2. Build

```bash
git clone --recursive https://github.com/mevlutkoz/GPU-Based-GraphAligner.git
cd GPU-Based-GraphAligner

# Environment and build of the original program -> GraphAligner/bin/GraphAligner
mamba create --prefix "$PWD/.graphaligner-build-env" \
  --file GraphAligner/CondaEnvironment_linux.yml \
  --override-channels -c conda-forge -c bioconda -y
build_env="$PWD/.graphaligner-build-env"
CPLUS_INCLUDE_PATH="$build_env/include:$build_env/include/bamtools" \
  LIBRARY_PATH="$build_env/lib" \
  conda run --no-capture-output --prefix "$build_env" \
  make -C GraphAligner -j 8 bin/GraphAligner

# CUDA toolkit
mamba create --prefix "$PWD/.graphaligner-cuda-env" --override-channels \
  --channel-priority flexible -c nvidia/label/cuda-12.9.1 -c nvidia -c conda-forge \
  cuda-toolkit=12.9.1 -y

# Accelerated program -> benchmark/runs/gpu-build-local/GraphAligner.gpu
GA_CXX_EXTRA="-DNDEBUG -march=native -ffp-contract=off" \
  bash benchmark/gpu/build_gpu.sh benchmark/runs/gpu-build-local
```

`GA_CXX_EXTRA` is required for the final version: the new alignment code needs AVX2.

### 3. Small test (about 1 minute, no download)

The chr22 graph and its reads are in the repository. This runs both programs, prints the time of every stage before and after, and compares the outputs:

```bash
python3 benchmark/compare_versions.py --workload chr22 --output compare-chr22
```

Output on the test machine:

```
chr22: 1536 reads, 20 threads, median of 1

Stage           Original (s)   Final (s)   Speedup
Load graph              0.63        0.22      2.9x
Build graph             2.51        0.14     18.0x
Build index             3.74        1.00      3.7x
Align reads            21.11        7.86      2.7x
TOTAL                  28.01        9.33      3.0x

Output identical to the original: yes (13099 records, 2/2 files)
```

### 4. Full human graph

```bash
# 897 MB, checked against the SHA-256 used in all measurements
wget https://s3-us-west-2.amazonaws.com/human-pangenomics/pangenomes/freeze/release2/minigraph-cactus/hprc-v2.0-mc-chm13.sv.gfa.gz
echo "550ee634e1ae70c8345e7fea35601b6a1b25a99d319ebab413d82ad6c533f092  hprc-v2.0-mc-chm13.sv.gfa.gz" | sha256sum -c

# 4,000 random reads: about 11 minutes for both programs together
python3 benchmark/compare_versions.py --workload genome --output compare-genome

# 339 reads: about 7 minutes
python3 benchmark/compare_versions.py --workload reads339 --output compare-339
```

`--reps 3` repeats the measurement and prints medians; `--threads N` sets the number of threads (default: all). Do not run other heavy programs at the same time. The GAF files and logs are written to the `--output` directory, which must not exist yet.

If the comparison ever says NO, repeat it first: the original program itself is not fully deterministic. In one of our earlier CPU runs it placed 1 of 13,099 records on another path with the same score. `compare_gaf.py` shows which records differ.

## Use it with your own data

Install and build once (steps 1 and 2 above). Then use `benchmark/graphaligner-gpu.sh` in place of `GraphAligner`: it switches every accelerated path on and passes all options through.

```bash
benchmark/graphaligner-gpu.sh -g graph.gfa.gz -f reads.fastq.gz -a output.gaf -x vg -t 20
```

| Option | Meaning | Accepted |
|---|---|---|
| `-g` | the graph | `.gfa`, `.gfa.gz`, `.vg` (faster loading only for GFA) |
| `-f` | the reads; several files: `-f a.fq.gz -f b.fq.gz` | `.fa`, `.fasta`, `.fq`, `.fastq`, each also `.gz`; `.bam`, `.sam` |
| `-a` | the output file | `.gaf`, `.gam`, `.json` |
| `-x` | preset: `vg` for variation / pangenome graphs, `dbg` for de Bruijn graphs | see below |
| `-t` | number of threads | usually all threads of the CPU |

All other options are those of [GraphAligner](https://github.com/maickrau/GraphAligner#parameters) (`benchmark/graphaligner-gpu.sh --help`).

**Good to know**

- **Give all reads in one run.** Graph and index are built again in every run, so ten small runs cost that time ten times.
- **Use `-x vg` for the full speedup.** It is the only preset that was timed. Options the GPU code does not support (`-x dbg`, a bandwidth `-b` other than 10, `--tangle-effort`) still work, but alignment then runs on the CPU; with `-x dbg` minimizer generation does too.
- **With `--tangle-effort` (`-C`) the original program itself is not repeatable:** in our test on chr22 with `-C 5000`, six runs of the original gave several different outputs (a few of 2,816 records). An exact comparison is therefore not meaningful with this option. `-x dbg` and `-b 15` gave outputs identical to the original (chr22 graph, 384 reads).
- **Small jobs gain less.** With a small graph and few short reads there is little to accelerate. The GPU helps most with long reads on large graphs.
- **Was the GPU used?** The program prints a line starting with `GPUDPHOST on_gpu=`; the number is the count of alignment jobs done on the GPU. `GPUDP not used:` gives the reason when it was not.
- **Less GPU memory:** the program lowers the number of simultaneous GPU jobs by itself when they do not fit, and otherwise falls back to the CPU. To set it yourself: `GA_ALIGN_GPU=200 benchmark/graphaligner-gpu.sh ...`; `GA_ALIGN_GPU=0` aligns on the CPU only. Cards with less than 12 GB were not tested.
- **Check your own result** against the original program:

```bash
GraphAligner/bin/GraphAligner -g graph.gfa.gz -f reads.fastq.gz -a original.gaf -x vg -t 20
python3 benchmark/compare_gaf.py original.gaf output.gaf --require-exact && echo identical
```

**Another NVIDIA GPU:** build with its architecture, for example RTX 40 series: `GA_CUDA_ARCH=sm_89` in front of the last build command. Only `sm_86` (RTX 30 series) was tested.

**Another computer:** `-march=native` builds for the CPU of the machine that compiles. Build again on each machine instead of copying the program.

## What was measured

Every run has two inputs: a **graph** (the reference) and **reads** (DNA fragments of one person, HG00096, Oxford Nanopore).

| Input | Graph | Reads |
|---|---|---|
| 4,000 random reads | full human pangenome graph (897 MB, all chromosomes) | random, from all 25 chromosomes (chr1–22, X, Y, M), among the 9.53 M reads mapped to the reference; 31.39 Mb |
| 339 reads | same | all reads mapped to one 100 kb region of chr22 (20,000,001–20,100,000) |
| chr22 | chromosome 22 cut out of the same graph (23 MB) | 1,536 random reads from chr22:18–24 Mb |

The complete HG00096 data set (10.1 million primary reads) was not run.

## Data

| File | Source | SHA-256 |
|---|---|---|
| `hprc-v2.0-mc-chm13.sv.gfa.gz` (project root, 897 MB) | [HPRC data catalog](https://data.humanpangenome.org/alignments) | `550ee634…f092` |
| `data/HG00096/HG00096.t2t.cram` (+ `.crai`) | [1kg-ont-vienna](https://github.com/1kg-ont-vienna/sv-analysis#data-collection) | |
| CRAM reference (only for the genome-wide sample) | CHM13 v2.0 ([analysis set](https://s3-us-west-2.amazonaws.com/human-pangenomics/T2T/CHM13/assemblies/analysis_set/chm13v2.0.fa.gz)) for 23 chromosomes; chrY (PARs N-masked) and chrM (rCRS) from the [EBI CRAM reference registry](https://www.ebi.ac.uk/ena/cram/) by MD5 | every chromosome checked against the MD5 in the CRAM header |

The CRAM is only needed to re-extract the read sets (`prepare_inputs.py`, `prepare_genome_sample.py`). The prepared FASTAs are in the repository. Full SHA-256 values are in `benchmark/inputs/manifest.json` and `genome_sample_manifest.json`.

## What was done where

| Step | Topic | Source | Result |
|---|---|---|---|
| G2 | Heaviest index stage (bucket construction: radix sort, BBHash MPHF, position arrays) moved to the GPU | `benchmark/gpu/src/GpuIndex.cu`, `GaIndexAlt.h` | 20 of 20 buckets on the GPU, same result as upstream |
| G3 | Minimizer generation on the GPU (bitmap kernel: warp ballot + shuffle prefix sum) | `GpuMinimizer.cu`, `GaMinimizer.h` | 2,195,162,877 records, the same set as upstream in all 20 buckets; the 7.67-billion-position input stream identical to upstream, order included |
| G4 | Node insertion loop of graph construction, multithreaded | `GaGraphBuild.h` | 75.8 → 0.8 s |
| G5 | GFA loading: ISA-L decompression, parallel encoding | `GaGfaLoad.h`, `third_party/isa-l-2.30.0` | 17.3 → 4.3 s |
| G6 | Serial steps in the index (node_offsets, frequencies) | `GaIndexExtra.h` | 3.48 → 0.21 s and 8.18 → 0.11 s |
| G7 | GPU memory cache, pinned buffers, copy/compute overlap | `GpuIndex.cu`, `GpuMinimizer.cu` | Device memory reused; process VRAM peak after part 1 7.6 GiB (7,797 MiB, 20 threads) |
| G8 | Correctness fixes, new kernel, parallel Finalize / `findChains`, measurement rules | see `benchmark/G8_FINAL_RAPOR.md` | version after part 1 |
| G9 | Alignment: AVX2 code on the CPU, large jobs on the GPU | `GaAlignFast.h`, `GaDp*.h`, `GaDpKernel.cuh`, `GpuDp.cu` | 215.6 → 84.3 s on 4,000 random reads |

## Correctness

- **Final version:** all 45 runs of the two final series (original, part 1, new CPU code, GPU; 3 inputs) produced the same records as the original program.
- **Alignment on the GPU:** in separate verification runs the complete alignment tables of the GPU were compared with those of the CPU: 494.7 M nodes (4,000 reads), 38.0 M (chr22) and 35.4 M (339 reads), 0 differences. Of 22 deliberately broken versions (tested on a build before the final one) the tests caught 19; the other 3 do not change the result according to code review.
- **Part 1:** every accelerated path has a switch (`GA_*_VERIFY=1`) that also does the work the original way and compares; on the full graph 66 of 66 checks pass. Unit tests and compute-sanitizer: 0 errors.
- **GPU errors:** with simulated CUDA errors the alignment jobs return to the CPU and the output is still identical (chr22 and 339 reads).
- **Recomputed:** the published numbers were recalculated from the raw files with separate scripts (`benchmark/runs/gpu-verify/*review*`).

## Limitations

- Alignment is still 83% of the final run time on the 4,000-read sample; it runs partly on the GPU, partly on the CPU.
- The final version needs more memory on small graphs: 6.4 instead of 1.7 GiB on chr22. On the full graph it stays at the level of the original (29.8 and 30.2 GiB).
- With GPU alignment the program sorts reads by length, so alignment starts only after the reads are loaded (very large files are processed in portions).
- With 8 or fewer threads the index buckets are at the limit of the 12 GB of GPU memory; if they do not fit, part of the index work is done in smaller batches or on the CPU. The final version was only measured with 20 threads.
- During long measurements the PCIe link of the test machine sometimes dropped to a slow mode. Such runs are detected and excluded; in the two final series the link was at full speed before and after every GPU run that was used.

## Repeating the measurements

`compare_versions.py` above repeats the before/after measurement on any machine. The scripts of the published series expect the measured binaries of the test machine; their paths are at the top of each script:

- `benchmark/gpu/run_dp_upstream.sh`: original and final version, 3 inputs, 3 repetitions
- `benchmark/gpu/run_dp_d5final.sh`: after part 1, new CPU code, GPU
- `benchmark/gpu/run_final_matrix.sh`: part 1 step by step
- Tests and validation commands: [`benchmark/gpu/REPRODUCE.md`](benchmark/gpu/REPRODUCE.md)

## Hardware and software

- Intel i7-12700F (8P + 4E, 20 logical), 125 GiB RAM, Ubuntu 22.04, kernel 6.8.0
- NVIDIA RTX 3060 12 GiB, driver 595.112.07, CUDA Toolkit 12.9.1, `sm_86`

## Documents (in Turkish)

- [`benchmark/G9_FINAL_RAPOR.md`](benchmark/G9_FINAL_RAPOR.md): results report from start to finish
- [`benchmark/GraphAligner_Sonuclar.xlsx`](benchmark/GraphAligner_Sonuclar.xlsx): results workbook, before and after by stage
- [`benchmark/G8_FINAL_RAPOR.md`](benchmark/G8_FINAL_RAPOR.md): detailed report of part 1, written before the alignment was accelerated
- [`benchmark/gpu/DP_PLAN.md`](benchmark/gpu/DP_PLAN.md): design and log of the GPU alignment; [`benchmark/gpu/PLAN.md`](benchmark/gpu/PLAN.md): the same for part 1
- [`benchmark/REPORT.md`](benchmark/REPORT.md): the CPU benchmark that located the bottlenecks

## Repository layout

```
benchmark/
  compare_versions.py   runs the original and the final version and prints before/after
  compare_gaf.py        compares two outputs
  graphaligner-gpu.sh   the accelerated program, for your own data
  *.py                  CPU runs, aggregation, Excel generation, input preparation
  inputs/               chr22 graph, reads, manifests (SHA-256)
  profile/              profiling of the original program
  gpu/
    src/                CUDA and C++ sources
    patch_*.py          patches applied to a copy of the original
    build_gpu.sh        build
    test/               unit tests, sanitizer, GPU alignment tests
    third_party/        ISA-L 2.30.0 (gzip decompression)
  runs/                 raw records of the measurements, checks and reviews
data/HG00096/           the 339 reads
GraphAligner/           the original program (submodule, 3c048f2)
```

Not in the repository: compiled programs (SHA-256 in each series' `environment.json`), raw profiler files, large intermediate dumps. GAF outputs are stored as `.gaf.gz`; of the two final series only those of `gpu-dp-upstream` are included, the checksums of all outputs are in `metrics.json`.

## License

GraphAligner is MIT licensed (`GraphAligner/LICENSE.md`). ISA-L is BSD-3 licensed (`benchmark/gpu/third_party/isa-l-2.30.0/licenses/LICENSE`).
