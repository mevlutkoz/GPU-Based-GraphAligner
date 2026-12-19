"""Phase breakdown of an Nsight Systems profile (profile.sqlite) taken with the NVTX profiling build.

For every NVTX range name: number of threads, per-thread duration (min/median/max), union ("covered") wall
time and its position inside the index window (first index range start .. last index range end).
GPU activity: union of kernel / memcpy / memset intervals, and memcpy throughput by direction and memory kind.
Writes nsys_phases.csv next to the sqlite file and prints a summary.
"""

import csv
import sqlite3
import statistics
import sys
from pathlib import Path


def union(intervals):
    total, current_start, current_end = 0, None, None
    for start, end in sorted(intervals):
        if current_end is None or start > current_end:
            if current_end is not None:
                total += current_end - current_start
            current_start, current_end = start, end
        else:
            current_end = max(current_end, end)
    if current_end is not None:
        total += current_end - current_start
    return total


def table_exists(db, name):
    return db.execute("SELECT count(*) FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()[0] > 0


def main():
    sqlite_path = Path(sys.argv[1])
    db = sqlite3.connect(sqlite_path)
    rows = db.execute("""
        SELECT COALESCE(e.text, s.value) AS name, e.start, e.end, e.globalTid
        FROM NVTX_EVENTS e LEFT JOIN StringIds s ON e.textId = s.id
        WHERE e.end IS NOT NULL AND e.end > e.start""").fetchall()
    by_name = {}
    for name, start, end, tid in rows:
        by_name.setdefault(name, []).append((start, end, tid))
    index_names = [n for n in by_name if n.startswith("index_")]
    window_start = min(s for n in index_names for s, _, _ in by_name[n])
    window_end = max(e for n in index_names for _, e, _ in by_name[n])
    print(f"index window (first index range start .. last index range end): {(window_end - window_start) / 1e9:.2f} s")
    out = []
    for name, events in sorted(by_name.items(), key=lambda item: min(s for s, _, _ in item[1])):
        durations = [(e - s) / 1e9 for s, e, _ in events]
        covered = union([(s, e) for s, e, _ in events]) / 1e9
        first = (min(s for s, _, _ in events) - window_start) / 1e9
        last = (max(e for _, e, _ in events) - window_start) / 1e9
        row = {"range": name, "events": len(events), "threads": len({t for _, _, t in events}),
               "duration_min_s": min(durations), "duration_median_s": statistics.median(durations),
               "duration_max_s": max(durations), "duration_sum_s": sum(durations), "covered_wall_s": covered,
               "first_start_s": first, "last_end_s": last}
        out.append(row)
        print(f"{name:28} n={len(events):3} thr={row['threads']:3} dur[min/med/max]={row['duration_min_s']:8.3f}/"
              f"{row['duration_median_s']:8.3f}/{row['duration_max_s']:8.3f} sum={row['duration_sum_s']:9.2f} "
              f"covered={covered:8.3f} window=[{first:8.3f}, {last:8.3f}] s")

    gpu = []
    for table in ("CUPTI_ACTIVITY_KIND_KERNEL", "CUPTI_ACTIVITY_KIND_MEMCPY", "CUPTI_ACTIVITY_KIND_MEMSET"):
        if table_exists(db, table):
            gpu += db.execute(f"SELECT start, end FROM {table}").fetchall()
    kernels = db.execute("SELECT start, end FROM CUPTI_ACTIVITY_KIND_KERNEL").fetchall() if table_exists(db, "CUPTI_ACTIVITY_KIND_KERNEL") else []
    print(f"\nGPU busy (union of kernels+memcpy+memset): {union(gpu) / 1e9:.3f} s; kernels only: {union(kernels) / 1e9:.3f} s")
    if table_exists(db, "CUPTI_ACTIVITY_KIND_MEMCPY"):
        kinds = {r[0]: r[1] for r in db.execute("SELECT id, label FROM ENUM_CUDA_MEMCPY_OPER")} if table_exists(db, "ENUM_CUDA_MEMCPY_OPER") else {}
        mems = {r[0]: r[1] for r in db.execute("SELECT id, label FROM ENUM_CUDA_MEM_KIND")} if table_exists(db, "ENUM_CUDA_MEM_KIND") else {}
        for kind, src, dst, count, total_bytes, total_ns in db.execute("""
                SELECT copyKind, srcKind, dstKind, count(*), sum(bytes), sum(end - start)
                FROM CUPTI_ACTIVITY_KIND_MEMCPY GROUP BY copyKind, srcKind, dstKind ORDER BY sum(bytes) DESC"""):
            print(f"memcpy {kinds.get(kind, kind)} {mems.get(src, src)}->{mems.get(dst, dst)}: n={count} "
                  f"{total_bytes / 1e9:.2f} GB in {total_ns / 1e9:.3f} s = {total_bytes / max(total_ns, 1):.1f} GB/s")
    with (sqlite_path.parent / "nsys_phases.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(out[0]))
        writer.writeheader()
        writer.writerows(out)


if __name__ == "__main__":
    main()
