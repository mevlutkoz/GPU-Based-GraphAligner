# Independent review of runs/gpu-dp-d5final (28 Dec 2026)
Script: recheck.py, output: recheck.out (own parsing, own hashes; nothing executed on the GPU).

Verdict: all claimed medians and ratios reproduce; 27/27 GAFs equal the references; no run needs to be repeated. No high finding.

## Findings
- MEDIUM 1. The M1 "original" references and timings were not made by the untouched upstream binary, but by g8n (3c19cd8d...) with every GA_* mode set to `original`. The pristine binary (8340038130fa) gives the same sorted GAF for chr22-1536 (3/3 cpu-postreboot) and full-339 (3/3 cpu-full-postreboot). It was never run on genome-4000, so genome equality is against the original code path only.
- MEDIUM 2. original -> gpu is a cross-series ratio (M1: 19-21 Dec; gpu: 28 Dec). M7 was slower in the new series by 5.9 % (chr22), 2.7 % (full), 1.6 % (genome) in wall time. Genome M1 has n=2.
- MEDIUM 3. M7 is a portable build, cpu/gpu are -DNDEBUG -march=native. M7->gpu mixes compiler flags, faster CPU code and the GPU. Only cpu->gpu shows the GPU step, and that step also includes longest-first read scheduling (GaDpHost.h). In the cpu runs the 20 threads were already 97 % (genome), 94 % (chr22), 92-93 % (full) busy during alignment, so better balance alone could explain only a small part.
- LOW 4. r1 noise: VS Code was started at 21:14:08 and an extension package was verified at 21:14:55, during/around chr22 M7 r1. Involuntary switches in r1: up to 668,361 (genome M7), 451,055 (chr22 cpu). These runs are not slower. M7 r1 is the fastest M7 run in all three workloads, and also in gpu-dp-d3final, gpu-dp-d1 (full, chr22, genome) and, by alignment time, gpu-final-main. Its alignment CPU time is also lower (genome 4,200 vs 4,468-4,488 CPU s). Cause not determined (clock/temperature was not recorded). Keeping r1 lowers the M7->gpu ratio, so it does not flatter the result.
- LOW 5. Upstream itself is not fully deterministic: cpu-baseline chr22-1536 t20 r01 differs from the reference in 1 of 13,099 records.
- LOW 6. chr22 peak RSS rises from 1.8 to 6.2-6.4 GiB in the gpu variant; genome from ~25 to ~30 GiB.
- LOW 7. Not all alignment runs on the GPU: genome 3,229-3,305 jobs on the GPU, about 105,000 small and about 300 long ones on the CPU.
See recheck.out for every run.
