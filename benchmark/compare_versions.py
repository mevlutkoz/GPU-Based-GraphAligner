#!/usr/bin/env python3
"""Run the original GraphAligner and the accelerated version on the same input, print the time of every stage before and after, and check that the outputs are identical.

  python3 benchmark/compare_versions.py --workload chr22          small test, graph and reads are in the repository
  python3 benchmark/compare_versions.py --workload genome         full human graph, 4,000 reads (download the graph first, see README)
  python3 benchmark/compare_versions.py --workload reads339       full human graph, 339 reads

The runs are strictly serial and the order alternates between repetitions. Only the Python standard library is used.
Exit code: 0 all outputs identical, 1 an output differs or a run failed."""
import argparse, json, os, re, statistics, sys
from pathlib import Path

from prepare_inputs import BENCHMARK, ROOT, digest
from run_cpu import PHASES, measure

WORKLOADS = {"chr22": ("chr22_graph", "chr22_reads_1536"), "reads339": ("full_graph", "pilot_reads"), "genome": ("full_graph", "genome_reads_4000")}
FINAL = {"GA_INDEX_MODE": "gpu", "GA_MINIMIZER_MODE": "gpu", "GA_GRAPHBUILD_MODE": "cpu", "GA_GFALOAD_MODE": "fast", "GA_INDEXEXTRA_MODE": "fast",
         "GA_ALIGN_MODE": "fast", "GA_ALIGN_NODE": "fast", "GA_ALIGN_GPU": "448"}
NAMES = {"load_graph": "Load graph", "build_graph": "Build graph", "minimizer_index": "Build index", "alignment": "Align reads"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--workload", choices=WORKLOADS, default="chr22")
    p.add_argument("--original", type=Path, default=ROOT / "GraphAligner/bin/GraphAligner")
    p.add_argument("--final", type=Path, default=BENCHMARK / "runs/gpu-build-local/GraphAligner.gpu")
    p.add_argument("--threads", type=int, default=os.cpu_count())
    p.add_argument("--reps", type=int, default=1)
    p.add_argument("--output", type=Path, default=Path("compare-output"), help="new directory for the GAF files and logs")
    a = p.parse_args()

    inputs = {}
    for name in ("manifest.json", "genome_sample_manifest.json"):
        inputs.update(json.loads((BENCHMARK / "inputs" / name).read_text()))
    graph, reads = (inputs[k] for k in WORKLOADS[a.workload])
    for item in (graph, reads):
        path = ROOT / item["file"]
        if not path.exists():
            sys.exit(f"missing input: {path} (see 'Data' in README.md)")
        if digest(path) != item["sha256"]:
            sys.exit(f"checksum mismatch: {path}")
    binaries = {"original": a.original.resolve(), "final": a.final.resolve()}
    for b in binaries.values():
        if not b.exists():
            sys.exit(f"missing program: {b} (see 'Build' in README.md)")
    out = a.output.resolve()
    out.mkdir(parents=True)

    clean = {k: v for k, v in os.environ.items() if not k.startswith("GA_")}
    results, gafs = {"original": [], "final": []}, []
    for rep in range(1, a.reps + 1):
        for kind in ("original", "final") if rep % 2 else ("final", "original"):
            gaf, log = out / f"{kind}-r{rep}.gaf", out / f"{kind}-r{rep}.log"
            command = [str(binaries[kind]), "-g", str(ROOT / graph["file"]), "-f", str(ROOT / reads["file"]), "-a", str(gaf), "-x", "vg", "-t", str(a.threads)]
            print(f"running {kind}, repetition {rep} ...", flush=True)
            r = measure(command, log, env=clean | (FINAL if kind == "final" else {}))
            text = log.read_text(errors="replace")
            if kind == "final" and not re.search(r"^GPUDPHOST on_gpu=[1-9]", text, re.M):
                sys.exit(f"GPU alignment did not run, see {log}")
            slow = re.search(r"^.*(?:(?:GPUIDX|GPUMIN|MINGEN) (?:fallback|degraded)|GAINDEX.*fallback=|GPUDP error).*$", text, re.M) if kind == "final" else None
            if slow:
                print(f"  WARNING: part of the GPU work fell back to a slower path, the time is not representative: {slow.group(0)[:160]}")
            print(f"  {r['wall_s']:.2f} s")
            results[kind].append(r)
            gafs.append((gaf, sorted(gaf.read_bytes().splitlines())))
    same = [bool(rows) and rows == gafs[0][1] for _, rows in gafs]

    med = lambda kind, f: statistics.median(f(r) for r in results[kind])
    lines = [(NAMES[p_], *(med(k, lambda r: r["phases"][p_]["wall_s"]) for k in results)) for p_ in PHASES]
    lines.append(("TOTAL", *(med(k, lambda r: r["wall_s"]) for k in results)))
    print(f"\n{a.workload}: {reads['reads']} reads, {a.threads} threads, median of {a.reps}\n\n{'Stage':<14}{'Original (s)':>14}{'Final (s)':>12}{'Speedup':>10}")
    for name, before, after in lines:
        print(f"{name:<14}{before:>14.2f}{after:>12.2f}{before / after:>9.1f}x")
    print(f"\nOutput identical to the original: {'yes' if all(same) else 'NO'} ({len(gafs[0][1])} records, {sum(same)}/{len(same)} files)")
    (out / "result.json").write_text(json.dumps({"workload": a.workload, "threads": a.threads, "identical": all(same), "runs": results}, indent=1) + "\n")
    sys.exit(not (all(same) and gafs[0][1]))


if __name__ == "__main__":
    main()
