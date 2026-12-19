"""Convert A0 timer, DP work and /proc task samples to CSV summaries."""

from collections import defaultdict
import csv
import json
from pathlib import Path
from statistics import correlation, median, quantiles


ROOT = Path(__file__).resolve().parents[1] / "runs/cpu-profile-a0"
READ_COLUMNS = ("read_id", "worker", "bases", "seeds", "clusters", "extend_clusters", "gaf_records", "wall_ns",
                "cpu_ns", "seed_ns", "cluster_ns", "extension_ns", "selection_ns", "gaf_format_ns", "gaf_queue_ns",
                "dp_table_ns", "dp_trace_ns", "dp_slices", "dp_node_visits", "dp_revisited_nodes", "dp_cells",
                "dp_branch_scans", "dp_edge_visits", "dp_edges_queued", "dp_far_edges", "dp_capped_slices")


def write_csv(path, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def interval_union(intervals):
    end = 0
    covered = 0
    for start, stop in sorted(intervals):
        covered += max(0, stop - max(start, end))
        end = max(end, stop)
    return covered


def task_rows(directory, ticks_per_s):
    grouped = defaultdict(list)
    with (directory / "tasks.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            grouped[row["phase"], row["tid"], row["start_clock_ticks"]].append(row)
    for (phase, tid, start), rows in grouped.items():
        first, last = rows[0], rows[-1]
        cpus = [int(row["last_cpu"]) for row in rows]
        yield {"workload": directory.name, "phase": phase, "tid": tid, "start_clock_ticks": start,
               "samples": len(rows), "cpu_s_observed": (int(last["cpu_clock_ticks"]) - int(first["cpu_clock_ticks"])) / ticks_per_s,
               "cpu_ids": " ".join(map(str, sorted(set(cpus)))),
               "cpu_changes_observed": sum(a != b for a, b in zip(cpus, cpus[1:])),
               "voluntary_switch_delta": int(last["voluntary_switches"]) - int(first["voluntary_switches"]),
               "involuntary_switch_delta": int(last["involuntary_switches"]) - int(first["involuntary_switches"])}


def read_cohorts(reads, work):
    for metric in ("bases", "seeds", "clusters"):
        ranked = sorted(reads, key=lambda row: (row[metric], row["read_id"]))
        for level in range(4):
            cohort = ranked[level * len(ranked) // 4:(level + 1) * len(ranked) // 4]
            if not cohort:
                continue
            yield {"workload": work, "grouped_by": metric, "quartile": level + 1, "reads": len(cohort),
                   "group_min": cohort[0][metric], "group_max": cohort[-1][metric],
                   "extension_ms_median": median(row["extension_ns"] for row in cohort) / 1e6,
                   "dp_cells_median": median(row["dp_cells"] for row in cohort),
                   "dp_branch_scans_median": median(row["dp_branch_scans"] for row in cohort)}


def topology_cohorts(reads, work):
    reads = sorted((row for row in reads if row["dp_cells"] and row["dp_edge_visits"]), key=lambda row: row["dp_cells"])
    for level in range(4):
        cohort = reads[level * len(reads) // 4:(level + 1) * len(reads) // 4]
        for metric, divisor in (("dp_branch_scans", "dp_edge_visits"), ("dp_far_edges", "dp_edges_queued")):
            ranked = sorted((row for row in cohort if row[divisor]), key=lambda row: row[metric] / row[divisor])
            size = len(ranked) // 4
            if not size:
                continue
            for density, group in (("low", ranked[:size]), ("high", ranked[-size:])):
                yield {"workload": work, "cell_count_quartile": level + 1, "metric": metric, "density": density,
                       "reads": len(group), "cells_median": median(row["dp_cells"] for row in group),
                       "density_median": median(row[metric] / row[divisor] for row in group),
                       "dp_table_ns_per_cell_median": median(row["dp_table_ns"] / row["dp_cells"] for row in group)}


def summarize(directory):
    phases = defaultdict(list)
    reads = []
    node_samples = []
    writers = []
    with (directory / "profile.tsv").open(newline="") as stream:
        for kind, *fields in csv.reader(stream, delimiter="\t"):
            if kind == "phase":
                name, *values = fields
                phases[name].append(tuple(map(int, values)))
            elif kind == "read":
                reads.append(dict(zip(READ_COLUMNS, [fields[0], *map(int, fields[1:])], strict=True)))
            elif kind == "node_sample":
                node_samples.append(tuple(map(int, fields)))
            elif kind == "writer":
                writers.append(tuple(map(int, fields)))
            else:
                raise ValueError(f"Unknown record type {kind}")
    reference = json.loads((directory / "metrics.json").read_text())
    if len({row["read_id"] for row in reads}) != len(reads) or len(reads) != reference["reads"]:
        raise ValueError(f"A0 read count mismatch in {directory}")
    if sum(row["bases"] for row in reads) != reference["bases"]:
        raise ValueError(f"A0 base count mismatch in {directory}")
    if sum(row["gaf_records"] for row in reads) != reference["gaf_records"]:
        raise ValueError(f"A0 alignment count mismatch in {directory}")
    if len(writers) != 1 or writers[0][1] != (directory / "alignment.gaf").stat().st_size:
        raise ValueError(f"A0 output size mismatch in {directory}")
    if len(node_samples) != reference["workers"]:
        raise ValueError(f"A0 minimizer worker count mismatch in {directory}")

    work = reference["workload"]
    phase_rows = []
    for name, values in phases.items():
        phase_rows.append({"workload": work, "phase": name, "workers_observed": len(values),
                           "worker_wall_sum_s": sum(v[1] for v in values) / 1e9,
                           "thread_cpu_sum_s": sum(v[2] for v in values) / 1e9,
                           "covered_wall_s": interval_union((start, start + wall) for _, wall, _, _, start in values) / 1e9,
                           "count": sum(v[3] for v in values)})
    phase_rows.append({"workload": work, "phase": "gaf_writer_active", "workers_observed": 1,
                       "worker_wall_sum_s": writers[0][0] / 1e9, "thread_cpu_sum_s": None,
                       "covered_wall_s": writers[0][0] / 1e9, "count": writers[0][1]})
    write_csv(directory / "phase-workers.csv", [
        dict(zip(("phase", "worker", "wall_ns", "cpu_ns", "count", "steady_start_ns"), (name, *v), strict=True))
        for name, values in phases.items() for v in sorted(values)
    ])
    write_csv(directory / "reads.csv", sorted(reads, key=lambda row: row["read_id"]))
    write_csv(directory / "read-cohorts.csv", list(read_cohorts(reads, work)))
    topology = list(topology_cohorts(reads, work))
    if topology:
        write_csv(directory / "topology-cohorts.csv", topology)

    read_rows = []
    for key in READ_COLUMNS[2:]:
        values = [row[key] for row in reads]
        p95 = quantiles(values, n=100, method="inclusive")[94]
        read_rows.append({"workload": work, "metric": key, "sum": sum(values), "min": min(values),
                          "median": median(values), "p95": p95, "max": max(values)})

    by_worker = defaultdict(list)
    for row in reads:
        by_worker[row["worker"]].append(row)
    worker_rows = [{"workload": work, "worker": worker, "reads": len(data),
                    "bases": sum(r["bases"] for r in data), "wall_s": sum(r["wall_ns"] for r in data) / 1e9,
                    "cpu_s": sum(r["cpu_ns"] for r in data) / 1e9,
                    "extension_s": sum(r["extension_ns"] for r in data) / 1e9,
                    "dp_cells": sum(r["dp_cells"] for r in data)} for worker, data in sorted(by_worker.items())]
    write_csv(directory / "minimizer-node-sample.csv", [
        dict(zip(("worker", "sample_nodes", "sample_bases", "sample_emitted_hits", "sample_total_ns", "sample_callback_ns"),
                 row, strict=True)) for row in sorted(node_samples)
    ])
    comparison = {}
    for metric in ("bases", "seeds", "clusters", "dp_cells", "dp_branch_scans", "dp_far_edges"):
        xs = [r[metric] for r in reads]
        ys = [r["extension_ns"] for r in reads]
        comparison[metric] = correlation(xs, ys) if min(xs) != max(xs) and min(ys) != max(ys) else None
    return phase_rows, read_rows, worker_rows, {"workload": work, **comparison}


def main():
    metadata = json.loads((ROOT / "environment.json").read_text())
    phases, reads, workers, correlations, tasks = [], [], [], [], []
    for directory in sorted(p.parent for p in ROOT.glob("*/metrics.json")):
        phase_rows, read_rows, worker_rows, correlation_row = summarize(directory)
        phases.extend(phase_rows)
        reads.extend(read_rows)
        workers.extend(worker_rows)
        correlations.append(correlation_row)
        tasks.extend(task_rows(directory, metadata["clock_ticks_per_s"]))
    for name, rows in (("phase-summary", phases), ("read-summary", reads), ("worker-summary", workers),
                       ("read-correlations", correlations), ("task-summary", tasks)):
        write_csv(ROOT / f"{name}.csv", rows)


if __name__ == "__main__":
    main()
