"""Summarise the S7 timing series (runs/gpu-timing/{original,cpu,gpu}) from raw files only.

Outputs (in runs/gpu-timing/):
  timing_runs.csv     one row per run: phases, RSS, CPU time, GAF hash, GPU timers, exact-GAF check
  timing_summary.csv  per mode x workload x workers: median / min / max and ratios
Also prints the tables. Archive control: the same configuration of the earlier CPU series on the same
kernel (cpu-full-postreboot, cpu-postreboot), measured with the unpatched GraphAligner.cpu binary.
"""

import argparse
import csv
import json
from pathlib import Path
import statistics
import subprocess
import sys

BENCHMARK = Path(__file__).resolve().parents[1]
RUNS = BENCHMARK / "runs"
ARCHIVE = {("full-339", 20): "cpu-full-postreboot", ("full-339", 8): "cpu-full-postreboot", ("chr22-1536", 20): "cpu-postreboot"}
REFERENCE_GAF = {"full-339": RUNS / "cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf",
                 "chr22-1536": RUNS / "cpu-postreboot/chr22-1536-all-t20-r01/alignment.gaf"}
GRAPH = {"full-339": None, "chr22-1536": BENCHMARK / "inputs/hprc-chm13-chr22.gfa.gz"}
PHASES = ("load_graph", "build_graph", "minimizer_index", "alignment")


def exact_gaf(workload, gaf):
    command = [sys.executable, str(BENCHMARK / "compare_gaf.py"), str(REFERENCE_GAF[workload]), str(gaf), "--require-exact"]
    result = subprocess.run(command, capture_output=True, text=True)
    return result.returncode == 0, (result.stdout.strip().splitlines() or [""])[-1][:200]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=RUNS / "gpu-timing")
    parser.add_argument("--modes", nargs="+", default=["original", "cpu", "gpu"])
    parser.add_argument("--pair", nargs=2, default=["cpu", "gpu"], help="report speedup of the second mode over the first")
    args = parser.parse_args()
    TIMING = args.dir.resolve()
    MODES = args.modes
    runs = []
    for mode in MODES:
        for metrics_file in sorted((TIMING / mode).glob("*/metrics.json")):
            m = json.loads(metrics_file.read_text())
            stats_file = metrics_file.parent / "index_stats.json"
            stats = json.loads(stats_file.read_text()) if stats_file.exists() else {"totals": {}, "gpuidx": []}
            row = {"mode": mode, "trial": metrics_file.parent.name, "workload": m["workload"], "workers": m["workers"],
                   "repetition": m["repetition"], "wall_s": m["wall_s"], "cpu_s": m["cpu_s"],
                   "peak_rss_gib": m["peak_rss_kib"] / 2**20, "sorted_path_cigar_sha256": m["sorted_path_cigar_sha256"]}
            for phase in PHASES:
                row[f"{phase}_s"] = m["phases"][phase]["wall_s"]
            gpu = stats.get("gpuidx", [])
            gen = stats.get("minimizer", {}).get("gen") or {}
            if gen:
                row["minimizer_generate_s"] = gen["total_ms"] / 1000
            if gpu:
                busy = sum(g["gpu_total_ms"] - g["wait_ms"] for g in gpu)
                h2d_ms = sum(g["h2d_ms"] for g in gpu)
                d2h_ms = sum(g["d2h_ms"] for g in gpu)
                row.update({
                    "gpu_buckets_full": sum(g["full"] for g in gpu), "gpu_buckets": len(gpu),
                    "gpu_busy_s": busy / 1000, "gpu_lock_wait_sum_s": sum(g["wait_ms"] for g in gpu) / 1000,
                    "gpu_h2d_s": h2d_ms / 1000, "gpu_d2h_s": d2h_ms / 1000,
                    "gpu_h2d_gbps": sum(g["h2d_bytes"] for g in gpu) / 1e9 / (h2d_ms / 1000) if h2d_ms else 0,
                    "gpu_d2h_gbps": sum(g["d2h_bytes"] for g in gpu) / 1e9 / (d2h_ms / 1000) if d2h_ms else 0,
                    "gpu_compute_s": sum(g["unpack_ms"] + g["sort_ms"] + g["rle_ms"] + g["mphf_ms"] + g["place_ms"] + g["pack_ms"] for g in gpu) / 1000,
                    "gpu_alloc_free_s": sum(g["plan_ms"] + g["free_ms"] for g in gpu) / 1000,
                    "gpu_device_peak_mib": max(g["device_used_peak_mib"] for g in gpu),
                    "gpu_final_hash_keys": sum(g["final_hash_keys"] for g in gpu)})
            ok, message = exact_gaf(m["workload"], metrics_file.parent / "alignment.gaf")
            row["gaf_exact_vs_reference"] = int(ok)
            row["gaf_compare_message"] = message
            runs.append(row)

    archive = {}
    for (workload, workers), series in ARCHIVE.items():
        values = [float(r["wall_s"]) for r in csv.DictReader(open(RUNS / series / "trials.csv"))
                  if r["workload"] == workload and int(r["workers"]) == workers]
        archive[(workload, workers)] = (series, values)

    keys = sorted({(r["workload"], r["workers"]) for r in runs})
    summary = []
    for workload, workers in keys:
        base = [r for r in runs if r["mode"] == "original" and r["workload"] == workload and r["workers"] == workers]
        base_wall = statistics.median(r["wall_s"] for r in base)
        base_index = statistics.median(r["minimizer_index_s"] for r in base)
        cpu_rows = [r for r in runs if r["mode"] == args.pair[0] and r["workload"] == workload and r["workers"] == workers]
        for mode in MODES:
            rows = [r for r in runs if r["mode"] == mode and r["workload"] == workload and r["workers"] == workers]
            if not rows:
                continue
            walls = [r["wall_s"] for r in rows]
            index = [r["minimizer_index_s"] for r in rows]
            entry = {"workload": workload, "workers": workers, "mode": mode, "n": len(rows),
                     "wall_median_s": statistics.median(walls), "wall_min_s": min(walls), "wall_max_s": max(walls),
                     "index_median_s": statistics.median(index), "index_min_s": min(index), "index_max_s": max(index),
                     "load_graph_median_s": statistics.median(r["load_graph_s"] for r in rows),
                     "build_graph_median_s": statistics.median(r["build_graph_s"] for r in rows),
                     "alignment_median_s": statistics.median(r["alignment_s"] for r in rows),
                     "peak_rss_median_gib": statistics.median(r["peak_rss_gib"] for r in rows),
                     "speedup_wall_vs_original": base_wall / statistics.median(walls),
                     "speedup_index_vs_original": base_index / statistics.median(index),
                     "gaf_exact_runs": sum(r["gaf_exact_vs_reference"] for r in rows),
                     "distinct_hashes": len({r["sorted_path_cigar_sha256"] for r in rows})}
            if "minimizer_generate_s" in rows[0]:
                entry["minimizer_generate_median_s"] = statistics.median(r["minimizer_generate_s"] for r in rows)
            if cpu_rows and mode == args.pair[1]:
                entry["speedup_wall_vs_pair_first"] = statistics.median(r["wall_s"] for r in cpu_rows) / statistics.median(walls)
                entry["speedup_index_vs_pair_first"] = statistics.median(r["minimizer_index_s"] for r in cpu_rows) / statistics.median(index)
            if mode == "original":
                series, values = archive[(workload, workers)]
                entry["archive_series"] = series
                entry["archive_median_s"] = statistics.median(values)
                entry["archive_n"] = len(values)
                entry["original_vs_archive_pct"] = 100 * (statistics.median(walls) / statistics.median(values) - 1)
            summary.append(entry)

    for name, rows in (("timing_runs.csv", runs), ("timing_summary.csv", summary)):
        fields = []
        for row in rows:
            fields += [k for k in row if k not in fields]
        with (TIMING / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)

    print("PER RUN")
    for r in runs:
        extra = ""
        if "gpu_busy_s" in r:
            extra = (f" gpu_busy={r['gpu_busy_s']:.2f}s compute={r['gpu_compute_s']:.2f}s alloc+free={r['gpu_alloc_free_s']:.2f}s "
                     f"h2d={r['gpu_h2d_s']:.2f}s@{r['gpu_h2d_gbps']:.1f}GB/s d2h={r['gpu_d2h_s']:.2f}s@{r['gpu_d2h_gbps']:.1f}GB/s "
                     f"dev_peak={r['gpu_device_peak_mib']}MiB full={r['gpu_buckets_full']}/{r['gpu_buckets']}")
        print(f"{r['mode']:8} {r['trial']:30} wall={r['wall_s']:7.2f} index={r['minimizer_index_s']:6.2f} build={r['build_graph_s']:6.2f} "
              f"align={r['alignment_s']:6.2f} rss={r['peak_rss_gib']:5.2f} gaf_exact={r['gaf_exact_vs_reference']} {r['sorted_path_cigar_sha256'][:8]}{extra}")
    print("\nSUMMARY")
    for s in summary:
        print(json.dumps({k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
