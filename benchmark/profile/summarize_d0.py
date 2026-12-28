"""Summarize a D0 job profile (instrument_d0.py). Usage: summarize_d0.py <d0.tsv> [output.csv]"""
import csv
import sys

JOB = ("read cluster direction seeds bases num_slices traces table_ns trace_ns table_tsc slice_tsc scan_tsc node_tsc slices "
       "empty_slices visits ambiguous_visits nodes max_slice_nodes max_slice_visits cells max_slice_cells pops tied_pops inserts "
       "max_live_edges max_heap max_incoming xdrop_resets max_score_end min_x max_x xscore_calls xscore_iterations merge_calls").split()
READ = "read bases wall_ns seed_ns cluster_ns extension_ns".split()


def load(path):
    jobs, reads = [], []
    for line in open(path):
        kind, *fields = line.rstrip("\n").split("\t")
        names, target = (JOB, jobs) if kind == "job" else (READ, reads)
        if len(fields) != len(names):
            raise ValueError(f"{kind} row with {len(fields)} fields, expected {len(names)}")
        target.append({n: v if n == "read" else int(v) for n, v in zip(names, fields)})
    return jobs, reads


def quantile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))]


def main():
    jobs, reads = load(sys.argv[1])
    rows = []

    def put(group, metric, value):
        rows.append((group, metric, value))
        print(f"{group:9s} {metric:28s} {value}")

    wall = sum(r["wall_ns"] for r in reads)
    put("reads", "count", len(reads))
    put("reads", "wall_s", round(wall / 1e9, 3))
    for key in ("seed_ns", "cluster_ns", "extension_ns"):
        put("reads", key[:-3] + "_share", round(sum(r[key] for r in reads) / wall, 4))
    for name, chosen in (("all", jobs), ("forward", [j for j in jobs if j["direction"] == 0]), ("backward", [j for j in jobs if j["direction"] == 1]),
                         ("cluster5", [j for j in jobs if j["direction"] == 0 and j["cluster"] == 4])):
        total = lambda k: sum(j[k] for j in chosen)
        put(name, "jobs", len(chosen))
        if not chosen:
            continue
        put(name, "table_s", round(total("table_ns") / 1e9, 3))
        put(name, "table_share_of_read_wall", round(total("table_ns") / wall, 4))
        put(name, "trace_share_of_read_wall", round(total("trace_ns") / wall, 4))
        for key in ("seeds", "slices", "empty_slices", "visits", "nodes", "cells", "ambiguous_visits", "pops", "tied_pops", "inserts", "xdrop_resets",
                    "xscore_calls", "xscore_iterations", "merge_calls"):
            put(name, key, total(key))
        tsc = total("table_tsc")
        put(name, "tsc_share_node_calc", round(total("node_tsc") / tsc, 4))
        put(name, "tsc_share_previous_scan", round(total("scan_tsc") / tsc, 4))
        put(name, "tsc_share_queue_and_maps", round((total("slice_tsc") - total("scan_tsc") - total("node_tsc")) / tsc, 4))
        put(name, "tsc_share_outside_slice", round((tsc - total("slice_tsc")) / tsc, 4))
        for key in ("table_ns", "cells", "nodes", "seeds", "max_slice_nodes", "max_slice_visits", "max_live_edges", "max_heap", "max_incoming"):
            values = [j[key] for j in chosen]
            for label, q in (("p50", .5), ("p90", .9), ("p99", .99), ("p999", .999), ("max", 1)):
                put(name, f"{key}_{label}", quantile(values, q))
        cells = sorted((j["cells"] for j in chosen), reverse=True)
        for share in (.001, .01, .1):
            put(name, f"cells_share_top_{share}", round(sum(cells[:max(1, int(share * len(cells)))]) / sum(cells), 4))
        put(name, "max_score_end", max(j["max_score_end"] for j in chosen))
        put(name, "min_x", min(j["min_x"] for j in chosen))
        put(name, "max_x", max(j["max_x"] for j in chosen))
    if len(sys.argv) > 2:
        with open(sys.argv[2], "w", newline="") as stream:
            csv.writer(stream).writerows([("group", "metric", "value"), *rows])


if __name__ == "__main__":
    main()
