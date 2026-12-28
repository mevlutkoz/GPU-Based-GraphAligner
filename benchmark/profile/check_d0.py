"""Check a D0 job profile against an A0 profile (independent instrumentation, other binary) of the same reads.

Integer equality per read, no tolerance; exit 1 on any difference. Meaningful only for ONE worker (-t 1): with more
workers the position order inside the minimizer index, hence the seed order and the order of equal-priority nodes,
changes from run to run, and A0 does not reproduce its own visit counts either (runs/gpu-dp-d0/VALIDATION.md).
Usage: check_d0.py <d0.tsv> <a0 profile.tsv>
"""
import sys
from collections import defaultdict

from summarize_d0 import load

PAIRS = {"slices": "dp_slices", "visits": "dp_node_visits", "cells": "dp_cells", "revisits": "dp_revisited_nodes"}


def main():
    jobs, reads = load(sys.argv[1])
    expected = {}
    for line in open(sys.argv[2]):
        fields = line.rstrip("\n").split("\t")
        if fields[0] == "read":  # A0Profile.h, ReadSample
            expected[fields[1]] = {"extend_clusters": fields[6], "dp_slices": fields[-9], "dp_node_visits": fields[-8],
                                   "dp_revisited_nodes": fields[-7], "dp_cells": fields[-6]}
    if not expected:
        raise ValueError("no A0 read rows")
    got = defaultdict(lambda: defaultdict(int))
    clusters = defaultdict(int)
    failures = []
    for job in jobs:
        for key in ("slices", "visits", "cells"):
            got[job["read"]][key] += job[key]
        got[job["read"]]["revisits"] += job["visits"] - job["nodes"]
        clusters[job["read"]] += job["direction"] == 0
        if job["traces"] < 0:
            failures.append(f"unfinished job {job['read']}")
        if job["slices"] != job["num_slices"]:
            failures.append(f"slices != numSlices {job['read']}")
    if set(got) != set(expected) or {r["read"] for r in reads} != set(expected):
        failures.append(f"read sets differ: d0 {len(got)}, a0 {len(expected)}")
    for name, row in expected.items():
        for key, column in PAIRS.items():
            if got[name][key] != int(row[column]):
                failures.append(f"{name} {key}: d0 {got[name][key]} a0 {row[column]}")
        if clusters[name] != int(row["extend_clusters"]):
            failures.append(f"{name} forward jobs {clusters[name]} a0 clusters {row['extend_clusters']}")
    print(f"reads {len(expected)} jobs {len(jobs)} comparisons {len(expected) * 5} failures {len(failures)}")
    print("\n".join(failures[:20]))
    sys.exit(bool(failures))


if __name__ == "__main__":
    main()
