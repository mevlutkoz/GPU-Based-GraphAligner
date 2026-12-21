#!/usr/bin/env python3
"""G8 final matrix summary (runs/gpu-final-main, runs/gpu-final-scaling).

One row per run (final_runs.csv) from metrics.json + graphaligner.log, and one row per (workload, threads, mode) with
medians and ranges (final_summary.csv). GAF: exact comparison (compare_gaf.py --require-exact) against the CPU archive
run of the same workload, and against M1 (upstream, same binary) of the same repetition.
Run only when no measurement is running.
"""
import csv, json, re, statistics, subprocess, sys, importlib.util
from pathlib import Path
_spec = importlib.util.spec_from_file_location("run_gpu", Path(__file__).resolve().parent / "run_gpu.py")
_run_gpu = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_run_gpu)
MIN_PCIE_GBPS = 5.0  # same rule as run_gpu.py --min-pcie-gbps: runs below it were taken with the PCIe link at Gen1

B = Path(__file__).resolve().parents[1]
REF = {
    "chr22-384": B / "runs/cpu-baseline/chr22-384-all-t20-r01/alignment.gaf",
    "chr22-1536": B / "runs/cpu-postreboot/chr22-1536-all-t20-r01/alignment.gaf",
    "full-339": B / "runs/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf",
    "full-1536": B / "runs/cpu-full-gaps/full-1536-all-t20-r01/alignment.gaf",
}
RUN = re.compile(r"(?P<workload>chr22-384|chr22-1536|full-339|full-1536)-(?P<placement>[a-z-]+)-t(?P<threads>\d+)-r(?P<rep>\d+)$")
PHASES = (("load_s", "load_graph"), ("build_s", "build_graph"), ("index_s", "minimizer_index"), ("align_s", "alignment"))


def fields(line):
    return dict(re.findall(r"(\w+)=(\S+)", line))


def exact(a, b):
    return subprocess.run([sys.executable, str(B / "compare_gaf.py"), str(a), str(b), "--require-exact"],
                          capture_output=True).returncode == 0


def collect(series):
    rows = []
    for mode_dir in sorted(p for p in series.iterdir() if p.is_dir()):
        for run in sorted(p for p in mode_dir.iterdir() if p.is_dir() and RUN.match(p.name)):
            metrics = run / "metrics.json"
            if not metrics.exists():
                rows.append({"series": series.name, "mode": mode_dir.name, "run": run.name, "status": "missing metrics"})
                continue
            m = json.loads(metrics.read_text())
            log = (run / "graphaligner.log").read_text(errors="replace").splitlines()
            gpumin = next((fields(l) for l in log if l.startswith("GPUMIN chunks")), {})
            buckets = [fields(l) for l in log if l.startswith("GPUIDX bucket=")]
            summary = next((fields(l) for l in log if l.startswith("GPUIDX summary")), {})
            vram = [float(gpumin["process_peak_mib"])] if "process_peak_mib" in gpumin else []
            vram += [float(b["process_reserved_peak_mib"]) for b in buckets if "process_reserved_peak_mib" in b]
            if "peak_reserved_mib" in summary:
                vram.append(float(summary["peak_reserved_mib"]))
            device = [float(x["device_used_peak_mib"]) for x in [gpumin] + buckets if "device_used_peak_mib" in x]
            g = RUN.match(run.name).groupdict()
            row = {"series": series.name, "mode": mode_dir.name, "workload": g["workload"], "placement": g["placement"],
                   "threads": int(g["threads"]), "rep": int(g["rep"]), "run": run.name, "status": "ok",
                   "wall_s": round(m["wall_s"], 6)}
            for key, phase in PHASES:
                row[key] = round(m["phases"][phase]["wall_s"], 6) if phase in m["phases"] else ""
            row.update({"cpu_s": round(m["cpu_s"], 1), "peak_rss_gib": round(m["peak_rss_kib"] / 1048576, 6),
                        "vram_process_peak_mib": round(max(vram), 1) if vram else 0,
                        "vram_device_used_peak_mib": round(max(device), 1) if device else 0,
                        "invol": m["involuntary_switches"], "gaf_records": m["gaf_records"],
                        "sorted_gaf_sha256": m["sorted_gaf_sha256"],
                        "reads_per_s": round(m["reads"] / m["wall_s"], 3), "end_to_end_bases_per_s": round(m["end_to_end_bases_per_s"], 1),
                        "alignment_bases_per_s": round(m["alignment_bases_per_s"], 1)})
            fsum = lambda key: round(sum(float(b.get(key, 0)) for b in buckets), 1) if buckets else ""
            row.update({
                # minimizer generation (GPUMIN line): bytes, host-timed copies, CUDA-event times, GPU active/idle
                "min_h2d_bytes": gpumin.get("h2d_bytes", ""), "min_h2d_event_ms": gpumin.get("event_upload_ms", ""),
                "min_d2h_bytes": gpumin.get("d2h_bytes", ""), "min_d2h_event_ms": gpumin.get("event_d2h_ms", ""),
                "min_kernel_event_ms": round(sum(float(gpumin.get(k, 0)) for k in ("event_count_ms", "event_gen_ms", "event_partition_ms", "event_pack_ms")), 1) if gpumin else "",
                "min_gpu_busy_ms": gpumin.get("gpu_busy_ms", ""), "min_gpu_idle_ms": gpumin.get("gpu_idle_ms", ""),
                "min_pinned_mib": gpumin.get("pinned_mib", ""), "min_malloc_ms": gpumin.get("malloc_ms", ""),
                "min_total_ms": gpumin.get("total_ms", ""),
                # index buckets (GPUIDX lines): sums over buckets
                "idx_h2d_bytes": fsum("h2d_bytes"), "idx_h2d_event_ms": fsum("event_h2d_ms"),
                "idx_d2h_bytes": fsum("d2h_bytes"), "idx_d2h_event_ms": fsum("event_d2h_ms"),
                "idx_kernel_event_ms": fsum("event_kernel_ms"), "idx_gpu_total_ms": fsum("gpu_total_ms"),
                "idx_peak_pinned_mib": summary.get("peak_pinned_mib", ""), "idx_malloc_ms": summary.get("malloc_ms", ""),
                "idx_mallocs": summary.get("mallocs", ""), "idx_cache_hits": summary.get("cache_hits", ""),
                "d2d_bytes": "not instrumented",
            })
            pcie = _run_gpu.pcie_health(run / "graphaligner.log")
            row["pcie_min_h2d_gbps"] = pcie["min_gbps"] if pcie["min_gbps"] is not None else ""
            row["pcie_ok"] = int(pcie["min_gbps"] is None or pcie["min_gbps"] >= MIN_PCIE_GBPS)
            if not row["pcie_ok"]:
                row["status"] = "excluded: pcie degraded"
            # run_gpu.py rejects these after the run; the directory stays, so the summary must reject them too
            bad = [l for l in log if " degraded reason=" in l or (("fallback=" in l) and "fallback=none" not in l
                   and l.startswith(("GPUIDX bucket=", "IDXB bucket=", "MINGEN", "GAINDEX")))]
            if bad and row["status"] == "ok":
                row["status"] = "excluded: gpu degraded/fallback"
            idxb = [l for l in log if l.startswith("IDXB bucket=")]
            row["idx_buckets"] = len(idxb)
            row["idx_buckets_partial_gpu"] = sum(" full=0 " in l for l in idxb)  # multi-batch/grouping-only buckets
            row["gaf_exact_archive"] = int(exact(REF[g["workload"]], run / "alignment.gaf"))
            rows.append(row)
    for row in rows:
        if "gaf_exact_archive" not in row:
            continue
        m1 = series.parent / re.sub(r"-rerun\d*$", "", series.name) / "M1" / row["run"] / "alignment.gaf"
        row["gaf_exact_m1"] = int(exact(m1, series / row["mode"] / row["run"] / "alignment.gaf")) if m1.exists() else ""
    return rows


def main():
    series_list = [Path(a) for a in sys.argv[1:]] or [B / "runs/gpu-final-main", B / "runs/gpu-final-main-rerun", B / "runs/gpu-final-main-rerun2",
                                                      B / "runs/gpu-final-scaling", B / "runs/gpu-final-scaling2"]
    rows = [r for s in series_list if s.exists() for r in collect(s)]
    out_dir = series_list[0].parent
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with (out_dir / "gpu-final-runs.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    ok = [r for r in rows if r["status"] == "ok"]
    groups = {}
    for r in ok:
        groups.setdefault((r["workload"], r["threads"], r["mode"]), []).append(r)
    summary = []
    for (workload, threads, mode), g in sorted(groups.items()):
        s = {"workload": workload, "threads": threads, "mode": mode, "n": len(g)}
        for k in ("wall_s", "load_s", "build_s", "index_s", "align_s", "cpu_s", "peak_rss_gib", "vram_process_peak_mib",
                  "reads_per_s", "end_to_end_bases_per_s", "min_gpu_busy_ms", "min_gpu_idle_ms", "min_kernel_event_ms",
                  "idx_kernel_event_ms", "min_h2d_event_ms", "min_d2h_event_ms", "idx_h2d_event_ms", "idx_d2h_event_ms",
                  "min_pinned_mib", "idx_peak_pinned_mib", "min_malloc_ms", "idx_malloc_ms"):
            vals = [float(r[k]) for r in g if r.get(k, "") != ""]
            s[k + "_med"] = round(statistics.median(vals), 2) if vals else ""
            if k == "wall_s":
                s["wall_s_min"], s["wall_s_max"] = min(vals), max(vals)
        s["invol_min"], s["invol_max"] = min(r["invol"] for r in g), max(r["invol"] for r in g)
        s["gaf_exact_archive"] = f"{sum(r['gaf_exact_archive'] for r in g)}/{len(g)}"
        s["gaf_exact_m1"] = f"{sum(int(r['gaf_exact_m1'] or 0) for r in g)}/{sum(r['gaf_exact_m1'] != '' for r in g)}"
        summary.append(s)
    for s in summary:
        base = next((x for x in summary if x["workload"] == s["workload"] and x["threads"] == s["threads"] and x["mode"] == "M1"), None)
        s["speedup_vs_m1"] = round(base["wall_s_med"] / s["wall_s_med"], 3) if base else ""
    with (out_dir / "gpu-final-summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0])); w.writeheader(); w.writerows(summary)
    print(f"{len(ok)} runs ok, {len(rows) - len(ok)} excluded or missing; {out_dir / 'gpu-final-summary.csv'}")
    for r in rows:
        if r["status"] != "ok":
            print(f"  excluded: {r['series']}/{r['mode']}/{r['run']} {r['status']} h2d={r.get('pcie_min_h2d_gbps')}")
    for s in summary:
        print(f"{s['workload']:10s} t{s['threads']:<2d} {s['mode']:4s} n={s['n']} wall {s['wall_s_med']:8.2f} [{s['wall_s_min']:.2f}-{s['wall_s_max']:.2f}]"
              f" load {s['load_s_med']} build {s['build_s_med']} index {s['index_s_med']} align {s['align_s_med']}"
              f" rss {s['peak_rss_gib_med']} vram {s['vram_process_peak_mib_med']} x{s['speedup_vs_m1']} gaf {s['gaf_exact_archive']}/{s['gaf_exact_m1']}")


if __name__ == "__main__":
    main()
