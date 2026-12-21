#!/usr/bin/env python3
"""G8 assess summary: one row per run from metrics.json + graphaligner.log, GAF exactness vs the CPU reference."""
import csv, json, re, statistics, subprocess, sys
from pathlib import Path
B = Path(__file__).resolve().parents[1]
REF = B / "runs/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf"
def fields(line): return dict(re.findall(r"(\w+)=(\S+)", line))
def main(series, modes):
    rows = []
    for d in sorted(series.glob("*-r[0-9]")):
        mode, rep = d.name.rsplit("-r", 1)
        if modes and mode not in modes: continue
        run = d / "full-339-all-t20-r01"
        m = json.loads((run / "metrics.json").read_text())
        log = (run / "graphaligner.log").read_text(errors="replace").splitlines()
        gpumin = next((fields(l) for l in log if l.startswith("GPUMIN chunks")), {})
        mingen = next((fields(l) for l in log if l.startswith("MINGEN mode")), {})
        buckets = [fields(l) for l in log if l.startswith("GPUIDX bucket=")]
        s = lambda k: round(sum(float(b.get(k, 0)) for b in buckets), 1)
        gaf = subprocess.run([sys.executable, str(B / "compare_gaf.py"), str(REF), str(run / "alignment.gaf"), "--require-exact"], capture_output=True).returncode == 0
        ph = m["phases"]
        rows.append({"mode": mode, "rep": int(rep), "wall_s": round(m["wall_s"], 2),
            "load_s": round(ph["load_graph"]["wall_s"], 2), "build_s": round(ph["build_graph"]["wall_s"], 2),
            "index_s": round(ph["minimizer_index"]["wall_s"], 2), "align_s": round(ph["alignment"]["wall_s"], 2),
            "peak_rss_gib": round(m.get("peak_rss_kib", 0) / 1048576, 2), "invol": m["involuntary_switches"],
            "mingen_total_ms": mingen.get("total_ms"), "gpumin_total_ms": gpumin.get("total_ms"), "gpumin_alloc_ms": gpumin.get("alloc_ms"),
            "gpumin_merge_ms": gpumin.get("merge_ms"), "gpumin_stall_ms": gpumin.get("d2h_ms"), "gpumin_busy_ms": gpumin.get("gpu_busy_ms"),
            "idx_lock_ms": round(s("gpu_total_ms") - s("wait_ms"), 1), "idx_h2d_host_ms": s("h2d_ms"), "idx_unpack_ms": s("unpack_ms"),
            "idx_event_h2d_ms": s("event_h2d_ms"), "idx_event_kernel_ms": s("event_kernel_ms"), "idx_event_d2h_ms": s("event_d2h_ms"),
            "gaf_exact": int(gaf)})
    out = series / "assess_summary.csv"
    with out.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    print(f"{'mode':15s} n  wall_med  [min-max]        index_med  mingen_med  idx_lock_med  invol[min-max]  gaf")
    for mode in dict.fromkeys(r["mode"] for r in rows):
        g = [r for r in rows if r["mode"] == mode]
        med = lambda k: statistics.median(float(r[k]) for r in g if r[k] is not None) if any(r[k] is not None for r in g) else float("nan")
        print(f"{mode:15s} {len(g)}  {med('wall_s'):7.2f}  [{min(r['wall_s'] for r in g):.2f}-{max(r['wall_s'] for r in g):.2f}]  "
              f"{med('index_s'):8.2f}  {med('mingen_total_ms'):9.1f}  {med('idx_lock_ms'):10.1f}  [{min(r['invol'] for r in g)}-{max(r['invol'] for r in g)}]  {sum(r['gaf_exact'] for r in g)}/{len(g)}")
    print(out)
if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2:])
