"""Summarize trial JSON as machine-readable CPU baseline CSV."""

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
from statistics import median, quantiles

from run_cpu import BENCHMARK, PHASES


def summarize(directory):
    trials = defaultdict(list)
    for path in directory.glob("*/metrics.json"):
        row = json.loads(path.read_text())
        trials[row["workload"], row["workers"], row["placement"]].append(row)
    if not trials:
        raise ValueError("No finished trials to summarize")

    baselines = {}
    for workload, workers, placement in sorted(trials):
        group = trials[workload, workers, placement]
        baselines.setdefault(workload, (workers, median(row["wall_s"] for row in group)))

    summaries = []
    for (workload, workers, placement), group in sorted(trials.items()):
        reference_workers, reference_wall = baselines[workload]
        wall_values = [row["wall_s"] for row in group]
        median_wall = median(wall_values)
        quartiles = quantiles(wall_values, n=4, method="inclusive") if len(wall_values) >= 4 else None
        speedup = reference_wall / median_wall
        rss = [row["peak_rss_kib"] / 1024**2 for row in group]
        metrics = {
            "workload": workload,
            "workers": workers,
            "cpu_placement": placement,
            "cpu_list": group[0]["cpus"],
            "repetitions": len(group),
            "wall_median_s": median_wall,
            "wall_min_s": min(wall_values),
            "wall_max_s": max(wall_values),
            "wall_iqr_s": quartiles[2] - quartiles[0] if quartiles else None,
            "cpu_median_s": median(row["cpu_s"] for row in group),
            "effective_cpus_median": median(row["cpu_s"] / row["wall_s"] for row in group),
            "peak_rss_median_gib": median(rss),
            "peak_rss_max_gib": max(rss),
            "alignment_bases_median_per_s": median(row["alignment_bases_per_s"] for row in group),
            "end_to_end_bases_median_per_s": median(row["end_to_end_bases_per_s"] for row in group),
            "speedup_reference_workers": reference_workers,
            "wall_speedup": speedup,
            "relative_parallel_efficiency": speedup * reference_workers / workers,
            "aligned_reads_min": min(row["aligned_reads"] for row in group),
            "aligned_reads_max": max(row["aligned_reads"] for row in group),
            "gaf_records_min": min(row["gaf_records"] for row in group),
            "gaf_records_max": max(row["gaf_records"] for row in group),
            "distinct_path_cigar_hashes": len({row["sorted_path_cigar_sha256"] for row in group}),
            "distinct_gaf_hashes": len({row["sorted_gaf_sha256"] for row in group}),
        }
        for phase in PHASES:
            values = [row["phases"][phase] for row in group]
            metrics[f"{phase}_wall_median_s"] = median(value["wall_s"] for value in values)
            metrics[f"{phase}_cpu_median_s"] = median(value["cpu_s"] for value in values)
            metrics[f"{phase}_rss_sample_max_gib"] = max(
                value["sampled_peak_rss_kib"] / 1024**2 for value in values
            )
        summaries.append(metrics)
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=Path, default=BENCHMARK / "runs/cpu-baseline")
    args = parser.parse_args()
    summaries = summarize(args.runs)
    with (args.runs / "summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(summaries[0]))
        writer.writeheader()
        writer.writerows(summaries)


if __name__ == "__main__":
    main()
