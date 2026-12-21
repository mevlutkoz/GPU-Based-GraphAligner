#!/usr/bin/env python3
"""G8 final matrix summary (runs/gpu-final-main, runs/gpu-final-scaling).

One row per run (final_runs.csv) from metrics.json + graphaligner.log, and one row per (workload, threads, mode) with
medians and ranges (final_summary.csv). GAF: exact comparison (compare_gaf.py --require-exact) against the CPU archive
run of the same workload, and against M1 (upstream, same binary) of the same repetition.
Run only when no measurement is running.

Acceptance (G8 post-review): a run enters the medians only if every check passes; otherwise status is
"excluded: <reasons>" and `exclusion_reasons` lists machine-readable reasons (';'-separated):
  missing_metrics, run_gpu_not_accepted (no index_stats.json: run_gpu.py writes it only after all its checks pass),
  missing_phase, corrupt_log, mode_mismatch, binary_mismatch, verify_on, input_mismatch,
  missing_gpu_stats, gpu_leak, pcie_degraded, pcie_degraded_renamed, gpu_degraded_or_fallback, gpu_capacity_retry,
  gaf_differs_archive, gaf_reference_missing, gaf_compare_error, gaf_differs_m1, gaf_m1_missing, duplicate_run.
GAF against M1 applies only to series that contain M1 (main series and its reruns); scaling: "not applicable".
Series families: a series and its reruns (family()). Duplicate copies of the same (family, mode, run): the first series
in the list order is kept (fixed rule, never the fastest copy). Medians pool runs of one family, placement and
thread count only.
"""
import ast, csv, json, os, re, statistics, subprocess, sys, importlib.util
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
# Expected configuration of each mode (gpu/run_final_matrix.sh). Order: index, minimizer, graphbuild, gfaload, indexextra.
MODE_ENV = {
    "M1": ("original", "original", "original", "original", "original"),
    "M2": ("cpu", "cpu", "cpu", "fast", "fast"),
    "M3": ("gpu", "original", "original", "original", "original"),
    "M4": ("gpu", "cpu", "original", "original", "original"),
    "M5": ("gpu", "gpu", "original", "original", "original"),
    "M6": ("gpu", "gpu", "cpu", "original", "original"),
    "M7": ("gpu", "gpu", "cpu", "fast", "fast"),
    "M7n": ("gpu", "gpu", "cpu", "fast", "fast"),
}
ENV_KEYS = ("GA_INDEX_MODE", "GA_MINIMIZER_MODE", "GA_GRAPHBUILD_MODE", "GA_GFALOAD_MODE", "GA_INDEXEXTRA_MODE")
VERIFY_KEYS = ("GA_INDEX_VERIFY", "GA_MINIMIZER_VERIFY", "GA_GRAPHBUILD_VERIFY", "GA_GFALOAD_VERIFY", "GA_INDEXEXTRA_VERIFY")
BINARY_SHA = {  # runs/gpu-final-main/inputs.sha256
    "g8n": "3c19cd8d6aeef706e75d6290cdb9f9217ed4dc7665da1ab2e8a0d220b70b05a9",
    "g8n-native": "b66b1d8a9eb1889598da3a237586bf460a17c045e3f6c36e6cd850e7bcebff7a",
}
MODE_BINARY = {m: ("g8n-native" if m == "M7n" else "g8n") for m in MODE_ENV}
RUN_ANY = re.compile(r"(?P<workload>chr22-384|chr22-1536|full-339|full-1536|genome-\d+)-(?P<placement>[a-z-]+)-t(?P<threads>\d+)-r(?P<rep>\d+)(?P<suffix>\.pcie-degraded)?$")
RUN = re.compile(r"(?P<workload>chr22-384|chr22-1536|full-339|full-1536|genome-\d+)-(?P<placement>[a-z-]+)-t(?P<threads>\d+)-r(?P<rep>\d+)$")
PHASES = (("load_s", "load_graph"), ("build_s", "build_graph"), ("index_s", "minimizer_index"), ("align_s", "alignment"))


def family(series_name):
    """A series and its reruns form one family (gpu-final-main, -rerun, -rerun2; gpu-final-scaling, gpu-final-scaling2).
    Duplicates are detected and medians are pooled only within a family, never across families."""
    return re.sub(r"(-rerun\d*|\d+)$", "", series_name)


def fields(line):
    return dict(re.findall(r"(\w+)=(\S+)", line))


def gaf_compare(reference, candidate):
    """equal | differs | reference_missing | candidate_missing | tool_error (compare_gaf.py exits 1 both on a difference
    and on an exception; a difference is recognised by its JSON report with nonzero *_only_rows)."""
    if not Path(reference).exists():
        return "reference_missing", {}
    if not Path(candidate).exists():
        return "candidate_missing", {}
    p = subprocess.run([sys.executable, str(B / "compare_gaf.py"), str(reference), str(candidate), "--require-exact"],
                       capture_output=True, text=True)
    try:
        report = json.loads(p.stdout)
    except (json.JSONDecodeError, ValueError):
        return "tool_error", {}
    differs = report.get("reference_only_rows", 0) or report.get("candidate_only_rows", 0)
    if p.returncode == 0 and not differs:
        return "equal", report
    if p.returncode == 1 and differs:
        return "differs", report
    return "tool_error", report


def env_dict(mode_dir):
    """Mode environment recorded by run_gpu.py (environment.json index_mode, a repr of a dict)."""
    try:
        e = json.loads((mode_dir / "environment.json").read_text())
        return e, ast.literal_eval(e["index_mode"]) if isinstance(e.get("index_mode"), str) else (e.get("index_mode") or {})
    except (OSError, ValueError, KeyError, SyntaxError):
        return {}, {}


def classify_buckets(log):
    """Per index bucket: cpu | empty | gpu_full | gpu_multibatch (planned: GPU grouping in several batches, MPHF and
    positions on the CPU) | gpu_group (grouping-only pipeline chosen by GA_GPU_PIPELINE=group) | gpu_degraded (full
    pipeline did not fit, unplanned) | gpu_capacity_retry (batches after an out-of-memory retry) | cpu_fallback."""
    idxb = {f["bucket"]: f for f in (fields(l) for l in log if l.startswith("IDXB bucket="))}
    gpuidx = {f["bucket"]: f for f in (fields(l) for l in log if l.startswith("GPUIDX bucket="))}
    degraded_n = {fields(l).get("n") for l in log if l.startswith("GPUIDX degraded")}
    classes = {}
    for b, f in idxb.items():
        g = gpuidx.get(b, {})
        if f.get("fallback", "none") != "none" or g.get("fallback", "none") != "none":
            c = "cpu_fallback"
        elif f.get("mode") == "cpu":
            c = "cpu"
        elif f.get("n") == "0":
            c = "empty"
        elif f.get("full") == "1":
            c = "gpu_full"
        elif int(g.get("retries", 0) or 0) > 0:
            c = "gpu_capacity_retry"
        elif int(g.get("batches", 1) or 1) > 1:
            c = "gpu_multibatch"
        elif f.get("n") in degraded_n:
            c = "gpu_degraded"
        else:
            c = "gpu_group"
        classes[c] = classes.get(c, 0) + 1
    return classes


def collect(series):
    rows = []
    for mode_dir in sorted(p for p in series.iterdir() if p.is_dir()):
        for run in sorted(p for p in mode_dir.iterdir() if p.is_dir() and RUN.match(p.name)):
            metrics = run / "metrics.json"
            if not metrics.exists():
                rows.append({"series": series.name, "mode": mode_dir.name, "run": run.name,
                             "status": "excluded: missing_metrics", "exclusion_reasons": "missing_metrics"})
                continue
            try:
                m = json.loads(metrics.read_text())
                log = (run / "graphaligner.log").read_text(errors="replace").splitlines()
            except (OSError, ValueError):
                rows.append({"series": series.name, "mode": mode_dir.name, "run": run.name,
                             "status": "excluded: corrupt_log", "exclusion_reasons": "corrupt_log"})
                continue
            reasons = []
            if not (run / "index_stats.json").exists():
                reasons.append("run_gpu_not_accepted")
            gpumin = next((fields(l) for l in log if l.startswith("GPUMIN chunks")), {})
            buckets = [fields(l) for l in log if l.startswith("GPUIDX bucket=")]
            summary = next((fields(l) for l in log if l.startswith("GPUIDX summary")), {})
            vram = [float(gpumin["process_peak_mib"])] if "process_peak_mib" in gpumin else []
            vram += [float(b["process_reserved_peak_mib"]) for b in buckets if "process_reserved_peak_mib" in b]
            if "peak_reserved_mib" in summary:
                vram.append(float(summary["peak_reserved_mib"]))
            device = [float(x["device_used_peak_mib"]) for x in [gpumin] + buckets if "device_used_peak_mib" in x]
            g = RUN.match(run.name).groupdict()
            row = {"series": series.name, "family": family(series.name), "mode": mode_dir.name, "workload": g["workload"], "placement": g["placement"],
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
                # minimizer generation (GPUMIN line): bytes, host-timed copies, CUDA-event times, GPU active/idle.
                # min_h2d_event_ms (event_upload_ms) also covers the device allocations of the upload phase.
                "min_h2d_bytes": gpumin.get("h2d_bytes", ""), "min_h2d_event_ms": gpumin.get("event_upload_ms", ""),
                "min_d2h_bytes": gpumin.get("d2h_bytes", ""), "min_d2h_event_ms": gpumin.get("event_d2h_ms", ""),
                "min_kernel_span_ms": round(sum(float(gpumin.get(k, 0)) for k in ("event_count_ms", "event_gen_ms", "event_partition_ms", "event_pack_ms")), 1) if gpumin else "",
                "min_gpu_busy_ms": gpumin.get("gpu_busy_ms", ""), "min_gpu_idle_ms": gpumin.get("gpu_idle_ms", ""),
                "min_pinned_mib": gpumin.get("pinned_mib", ""), "min_malloc_ms": gpumin.get("malloc_ms", ""),
                "min_total_ms": gpumin.get("total_ms", ""),
                # index buckets (GPUIDX lines): sums over buckets. *_kernel_span_ms are CUDA-event spans of the GPU compute
                # phases: they also contain the memsets, D2D copies, scalar D2H reads and syncs issued inside the phase
                # (GpuIndex.cu MPHF loop; minimizer "gen" = CUB scan + memset + emit). Not pure kernel time: that needs nsys.
                "idx_h2d_bytes": fsum("h2d_bytes"), "idx_h2d_event_ms": fsum("event_h2d_ms"),
                "idx_d2h_bytes": fsum("d2h_bytes"), "idx_d2h_event_ms": fsum("event_d2h_ms"),
                "idx_kernel_span_ms": fsum("event_kernel_ms"), "idx_gpu_total_ms": fsum("gpu_total_ms"),
                "idx_peak_pinned_mib": summary.get("peak_pinned_mib", ""), "idx_malloc_ms": summary.get("malloc_ms", ""),
                "idx_mallocs": summary.get("mallocs", ""), "idx_cache_hits": summary.get("cache_hits", ""),
                "d2d_bytes": "not instrumented",
            })
            pcie = _run_gpu.pcie_health(run / "graphaligner.log")
            row["pcie_min_h2d_gbps"] = pcie["min_gbps"] if pcie["min_gbps"] is not None else ""
            row["pcie_ok"] = int(pcie["min_gbps"] is None or pcie["min_gbps"] >= MIN_PCIE_GBPS)
            if not row["pcie_ok"]:
                reasons.append("pcie_degraded")
            # run_gpu.py rejects these after the run; the directory stays, so the summary must reject them too
            bad = [l for l in log if " degraded reason=" in l or (("fallback=" in l) and "fallback=none" not in l
                   and l.startswith(("GPUIDX bucket=", "IDXB bucket=", "MINGEN", "GAINDEX")))]
            if bad:
                reasons.append("gpu_degraded_or_fallback")
            # mode, binary, VERIFY switches (environment.json of the mode directory, written by run_gpu.py)
            env, ga = env_dict(mode_dir)
            expected = MODE_ENV.get(mode_dir.name)
            if expected is None or tuple(ga.get(k, "") for k in ENV_KEYS) != expected:
                reasons.append("mode_mismatch")
            if any(ga.get(k, "0") not in ("0", "") for k in VERIFY_KEYS):
                reasons.append("verify_on")
            if env.get("binary_sha256") != BINARY_SHA.get(MODE_BINARY.get(mode_dir.name, ""), "?"):
                reasons.append("binary_mismatch")
            if any(phase not in m.get("phases", {}) for _, phase in PHASES):
                reasons.append("missing_phase")
            # GPU statistics must be present where a GPU stage ran; no device bytes may stay allocated
            if expected and expected[0] == "gpu":
                if not summary or len(buckets) == 0:
                    reasons.append("missing_gpu_stats")
                elif summary.get("live_bytes_after_finish", "0") != "0":
                    reasons.append("gpu_leak")
            if expected and expected[1] == "gpu" and not gpumin:
                reasons.append("missing_gpu_stats")
            classes = classify_buckets(log)
            for c in ("cpu", "empty", "gpu_full", "gpu_multibatch", "gpu_group", "gpu_degraded", "gpu_capacity_retry", "cpu_fallback"):
                row["idx_buckets_" + c] = classes.get(c, 0)
            row["idx_buckets"] = sum(classes.values())
            # GPU took part but MPHF and positions stayed on the CPU (planned multi-batch, grouping-only, or degraded)
            row["idx_buckets_partial_gpu"] = sum(classes.get(c, 0) for c in ("gpu_multibatch", "gpu_group", "gpu_degraded", "gpu_capacity_retry"))
            if classes.get("gpu_capacity_retry"):
                reasons.append("gpu_capacity_retry")
            row["graph_sha256"], row["reads_sha256"] = m.get("graph_sha256", ""), m.get("reads_sha256", "")
            if g["workload"] in REF:
                ga_status, report = gaf_compare(REF[g["workload"]], run / "alignment.gaf")
            else:  # no archive run for this workload (genome sample): the same-repetition M1 is the mandatory reference
                ga_status, report = "not applicable", {}
                row["_needs_m1"] = True
            row["gaf_archive"] = ga_status
            row["gaf_exact_archive"] = int(ga_status == "equal") if g["workload"] in REF else ""
            row["gaf_reference_only_rows"] = report.get("reference_only_rows", "")
            row["gaf_candidate_only_rows"] = report.get("candidate_only_rows", "")
            row["gaf_rows"] = report.get("candidate_rows", "")
            reasons += {"differs": ["gaf_differs_archive"], "reference_missing": ["gaf_reference_missing"],
                        "candidate_missing": ["gaf_compare_error"], "tool_error": ["gaf_compare_error"]}.get(ga_status, [])
            row["_reasons"] = reasons
            rows.append(row)
        # directories that run_gpu.py renamed after a PCIe-degraded run: rejected, listed so that nothing disappears
        for run in sorted(p for p in mode_dir.iterdir() if p.is_dir() and p.name.endswith(".pcie-degraded")):
            rows.append({"series": series.name, "mode": mode_dir.name, "run": run.name,
                         "status": "excluded: pcie_degraded_renamed", "exclusion_reasons": "pcie_degraded_renamed"})
    has_m1 = (series.parent / family(series.name) / "M1").is_dir()
    for row in rows:
        if "_reasons" not in row:
            continue
        needs_m1 = row.pop("_needs_m1", False)
        if not has_m1:
            row["gaf_m1"] = "not applicable"
            row["gaf_exact_m1"] = ""
            if needs_m1:
                row["_reasons"].append("gaf_reference_missing")
        else:
            m1 = series.parent / family(series.name) / "M1" / row["run"] / "alignment.gaf"
            m1_status, m1_report = gaf_compare(m1, series / row["mode"] / row["run"] / "alignment.gaf")
            if needs_m1:
                row["gaf_reference_only_rows"] = m1_report.get("reference_only_rows", "")
                row["gaf_candidate_only_rows"] = m1_report.get("candidate_only_rows", "")
                row["gaf_rows"] = m1_report.get("candidate_rows", "")
            row["gaf_m1"] = m1_status
            row["gaf_exact_m1"] = int(m1_status == "equal")
            row["_reasons"] += {"differs": ["gaf_differs_m1"], "reference_missing": ["gaf_m1_missing"],
                                "candidate_missing": ["gaf_compare_error"], "tool_error": ["gaf_compare_error"]}.get(m1_status, [])
    return rows


def reference_inputs(workload):
    """Graph and reads SHA-256 of the CPU archive run that is the GAF reference of this workload. Workloads without an
    archive run (genome-<N>, 21 Dec 2026) are checked against the input manifests instead."""
    if workload not in REF:
        try:
            graph = json.loads((B / "inputs/manifest.json").read_text())["full_graph"]["sha256"]
            reads = json.loads((B / "inputs/genome_sample_manifest.json").read_text())["genome_reads_" + workload.split("-", 1)[1]]["sha256"]
            return graph, reads
        except (OSError, ValueError, KeyError, IndexError):
            return None
    try:
        m = json.loads((REF[workload].parent / "metrics.json").read_text())
        return m["graph_sha256"], m["reads_sha256"]
    except (OSError, ValueError, KeyError):
        return None


def finalize(rows):
    """Cross-run checks (inputs against the archive reference, duplicates) and the final status of every row."""
    seen = set()
    for r in rows:
        if "_reasons" not in r:
            continue
        if (r["graph_sha256"], r["reads_sha256"]) != reference_inputs(r["workload"]):
            r["_reasons"].append("input_mismatch")
        key = (r["family"], r["mode"], r["run"])
        if not r["_reasons"]:
            if key in seen:
                r["_reasons"].append("duplicate_run")
            seen.add(key)
        reasons = r.pop("_reasons")
        r["exclusion_reasons"] = ";".join(dict.fromkeys(reasons))
        r["status"] = "ok" if not reasons else "excluded: " + r["exclusion_reasons"]
    return rows


def main():
    series_list = [Path(a) for a in sys.argv[1:]] or [B / "runs/gpu-final-main", B / "runs/gpu-final-main-rerun", B / "runs/gpu-final-main-rerun2",
                                                      B / "runs/gpu-final-scaling", B / "runs/gpu-final-scaling2"]
    rows = finalize([r for s in series_list if s.exists() for r in collect(s)])
    out_dir = series_list[0].parent
    prefix = os.environ.get("SUMMARY_PREFIX", "gpu-final")   # genome series: SUMMARY_PREFIX=genome-sample
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with (out_dir / f"{prefix}-runs.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys); w.writeheader(); w.writerows(rows)
    ok = [r for r in rows if r["status"] == "ok"]
    groups = {}
    for r in ok:  # placement is part of the key: different CPU sets are never pooled
        groups.setdefault((r["family"], r["workload"], r["placement"], r["threads"], r["mode"]), []).append(r)
    summary, raw = [], {}
    for (fam, workload, placement, threads, mode), g in sorted(groups.items()):
        s = {"workload": workload, "threads": threads, "mode": mode, "n": len(g), "family": fam, "placement": placement}
        # medians and ratios from raw values; only the CSV presentation is rounded (4 decimals)
        raw[(fam, workload, placement, threads, mode)] = statistics.median(float(r["wall_s"]) for r in g)
        for k in ("wall_s", "load_s", "build_s", "index_s", "align_s", "cpu_s", "peak_rss_gib", "vram_process_peak_mib",
                  "reads_per_s", "end_to_end_bases_per_s", "min_gpu_busy_ms", "min_gpu_idle_ms", "min_kernel_span_ms",
                  "idx_kernel_span_ms", "min_h2d_event_ms", "min_d2h_event_ms", "idx_h2d_event_ms", "idx_d2h_event_ms",
                  "min_pinned_mib", "idx_peak_pinned_mib", "min_malloc_ms", "idx_malloc_ms"):
            vals = [float(r[k]) for r in g if r.get(k, "") != ""]
            s[k + "_med"] = round(statistics.median(vals), 4) if vals else ""
            if k == "wall_s":
                s["wall_s_min"], s["wall_s_max"] = min(vals), max(vals)
        s["invol_min"], s["invol_max"] = min(r["invol"] for r in g), max(r["invol"] for r in g)
        s["gaf_exact_archive"] = f"{sum(int(r['gaf_exact_archive'] or 0) for r in g)}/{sum(r['gaf_exact_archive'] != '' for r in g)}"
        s["gaf_exact_m1"] = f"{sum(int(r['gaf_exact_m1'] or 0) for r in g)}/{sum(r['gaf_exact_m1'] != '' for r in g)}"
        s["idx_buckets_partial_gpu"] = ",".join(sorted({f"{r['idx_buckets_partial_gpu']}/{r['idx_buckets']}" for r in g}))
        summary.append(s)
    for s in summary:
        key = (s["family"], s["workload"], s["placement"], s["threads"], s["mode"])
        base = raw.get((s["family"], s["workload"], s["placement"], s["threads"], "M1"))  # same-family M1 only
        s["speedup_vs_m1"] = round(base / raw[key], 4) if base else ""
    with (out_dir / f"{prefix}-summary.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(summary[0])); w.writeheader(); w.writerows(summary)
    print(f"{len(ok)} runs ok, {len(rows) - len(ok)} excluded or missing; {out_dir / (prefix + '-summary.csv')}")
    for r in rows:
        if r["status"] != "ok":
            print(f"  excluded: {r['series']}/{r['mode']}/{r['run']} {r['status']} h2d={r.get('pcie_min_h2d_gbps', '')}")
    for s in summary:
        print(f"{s['workload']:10s} t{s['threads']:<2d} {s['mode']:4s} n={s['n']} wall {s['wall_s_med']:8.2f} [{s['wall_s_min']:.2f}-{s['wall_s_max']:.2f}]"
              f" load {s['load_s_med']} build {s['build_s_med']} index {s['index_s_med']} align {s['align_s_med']}"
              f" rss {s['peak_rss_gib_med']} vram {s['vram_process_peak_mib_med']} x{s['speedup_vs_m1']} gaf {s['gaf_exact_archive']}/{s['gaf_exact_m1']}")


if __name__ == "__main__":
    main()
