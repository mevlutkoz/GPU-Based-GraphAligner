# Creates <out>/gpu/{src,test} = pristine copy + one named mutation (exact-count string substitutions; asserts each applies).
import sys, shutil, pathlib
pristine = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2]); names = sys.argv[3].split("+")
if out.exists(): shutil.rmtree(out)
shutil.copytree(pristine, out)
def sub(path, old, new, count=1):
    p = out / "src" / path
    t = p.read_text()
    assert t.count(old) == count, (path, old, t.count(old))
    p.write_text(t.replace(old, new))
M = {}
# ---------------- GpuMinimizer.cu (G8 Aşama D)
M["ballot_index"] = lambda: (  # word index warp*kPer + r everywhere (store + both reads): consistent but not position order
    sub("GpuMinimizer.cu", "if (lane == 0) sWord[r * kWarps + warp] = ballot;", "if (lane == 0) sWord[warp * kPer + r] = ballot;"),
    sub("GpuMinimizer.cu", "const unsigned w = r * kWarps + warp;", "const unsigned w = warp * kPer + r;", 2))
M["bitmap_read_index"] = lambda: sub("GpuMinimizer.cu",  # only the bitmap emit decodes the word index wrongly
    "\t\t\t\tconst unsigned w = r * kWarps + warp;\n\t\t\t\tconst uint32_t word = sWord[w];\n\t\t\t\tif ((word >> lane) & 1)\n\t\t\t\t{\n\t\t\t\t\tconst uint64_t j",
    "\t\t\t\tconst unsigned w = warp * kPer + r;\n\t\t\t\tconst uint32_t word = sWord[w];\n\t\t\t\tif ((word >> lane) & 1)\n\t\t\t\t{\n\t\t\t\t\tconst uint64_t j")
M["striped_inclusive"] = lambda: sub("GpuMinimizer.cu", "\t\t\t\tsPrefix[lane] = inclusive - count;\n\t\t\t\tif (lane == 31)", "\t\t\t\tsPrefix[lane] = inclusive;\n\t\t\t\tif (lane == 31)")
M["bitmap_inclusive"] = lambda: sub("GpuMinimizer.cu", "\t\t\t\tsWord[lane] = word;\n\t\t\t\tsPrefix[lane] = inclusive - count;", "\t\t\t\tsWord[lane] = word;\n\t\t\t\tsPrefix[lane] = inclusive;")
M["lane_mask_inclusive"] = lambda: sub("GpuMinimizer.cu", "const uint32_t lower = (1u << lane) - 1;", "const uint32_t lower = (2u << lane) - 1;", 2)
M["halo_short"] = lambda: sub("GpuMinimizer.cu",  # striped kernel: last halo hash of the tile not computed
    "\t\t\tfor (unsigned i = threadIdx.x; i < kTile + 2 * halo; i += kBlock)\n\t\t\t{\n\t\t\t\tconst int64_t q = t0 - halo + i;\n\t\t\t\tuint64_t hash = 0;\n\t\t\t\tuint32_t kmer = 0;\n\t\t\t\tif (q >= static_cast<int64_t>(k) - 1",
    "\t\t\tfor (unsigned i = threadIdx.x; i + 1 < kTile + 2 * halo; i += kBlock)\n\t\t\t{\n\t\t\t\tconst int64_t q = t0 - halo + i;\n\t\t\t\tuint64_t hash = 0;\n\t\t\t\tuint32_t kmer = 0;\n\t\t\t\tif (q >= static_cast<int64_t>(k) - 1")
M["no_flags_fallback_reset"] = lambda: sub("GpuMinimizer.cu", "\t\t\t\tresident.ok = true; // only the optional bitmap failed\n", "")
# ---------------- GpuIndex.cu (G8 Aşama A/B)
M["scan_exclusive"] = lambda: sub("GpuIndex.cu", "CK(cub::DeviceScan::InclusiveScan(uniqueTemp, scanBytes, segment, segment, MaxOp(), int(n)));",
    "CK(cub::DeviceScan::ExclusiveScan(uniqueTemp, scanBytes, segment, segment, MaxOp(), 0u, int(n)));")
M["no_error_check"] = lambda: sub("GpuIndex.cu", "if (error != 0 || checkTotal != n)\n", "if (false)\n")
M["cas_nocheck"] = lambda: sub("GpuIndex.cu", "if (atomicCAS(&countByMinimal[m], 0u, count) != 0u) { atomicOr(error, 8u); continue; }",
    "countByMinimal[m] = count;")
M["no_rank_guard"] = lambda: sub("GpuIndex.cu", "if (rank >= unique) { atomicOr(error, 1u); continue; }", "")
M["no_scatter_range"] = lambda: sub("GpuIndex.cu", "if (m >= unique) { atomicOr(error, 4u); continue; }", "")
# corruption injectors (to exercise the detectors that are dead code on correct input)
M["corrupt_dup"] = lambda: sub("GpuIndex.cu", "\t\t\tconst uint32_t m = minimal[j];\n", "\t\t\tconst uint32_t m = (j == 1 && unique > 2) ? minimal[0] : minimal[j];\n")
M["corrupt_rank"] = lambda: sub("GpuIndex.cu", "\t\t\tconst uint64_t rank = wordPrefix[word] + __popcll(below);\n",
    "\t\t\tconst uint64_t rank = wordPrefix[word] + __popcll(below) + (j == 0 ? unique : 0);\n")
for n in names: M[n]()
print("applied", names)
