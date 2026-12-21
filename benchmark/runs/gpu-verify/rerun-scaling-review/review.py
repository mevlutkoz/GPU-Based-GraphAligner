#!/usr/bin/env python3
"""Independent review of the 20 Dec reruns (gpu-final-main-rerun, -rerun2, gpu-final-scaling2).
Reads only raw files: metrics.json, graphaligner.log, environment.json, archive trials.csv, gpu-final-summary.csv.
Writes per_run.csv and medians.csv next to this script and prints a report."""
import csv, json, re, statistics as st, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = HERE.parents[1]
B = "/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-build-g8n/GraphAligner.gpu"
BN = "/home/ubuntu/Masaüstü/moolut/benchmark/runs/gpu-build-g8n-native/GraphAligner.gpu"
SHA = {B: "3c19cd8d6aeef706e75d6290cdb9f9217ed4dc7665da1ab2e8a0d220b70b05a9",
       BN: "b66b1d8a9eb1889598da3a237586bf460a17c045e3f6c36e6cd850e7bcebff7a"}
EXPECT = {  # mode -> (binary, index, minimizer, graphbuild, gfaload, indexextra)
    "M4": (B, "gpu", "cpu", "original", "original", "original"),
    "M5": (B, "gpu", "gpu", "original", "original", "original"),
    "M7": (B, "gpu", "gpu", "cpu", "fast", "fast"),
    "M7n": (BN, "gpu", "gpu", "cpu", "fast", "fast"),
}
PH = {"load": "load_graph", "build": "build_graph", "index": "minimizer_index", "align": "alignment"}


def fields(line):
    return dict(re.findall(r'(\w+)=("[^"]*"|\S+)', line))


def parse_log(path):
    r = {"gpuidx_h2d_bytes": 0, "gpuidx_h2d_ms": 0.0, "gpuidx_ev_h2d_ms": 0.0, "idxb_total": 0, "idxb_full0": 0,
         "gpuidx_full0": 0, "gpuidx_batches": 0, "degraded": [], "fallback_lines": [], "nonnone_fallback": [],
         "gaindex_mode": None, "mingen_mode": None, "gfaloadfast": False, "gbuildfast": False, "indexextra": 0,
         "gpumin": None, "summary_fallbacks": None, "oom": []}
    for line in path.read_text(errors="replace").splitlines():
        if "degraded" in line:
            r["degraded"].append(line)
        if re.search(r"fallback", line, re.I):
            r["fallback_lines"].append(line)
            m = re.search(r"\bfallback=(\S+)", line)
            if (m and m.group(1) != "none") or line.startswith(("GPUIDX fallback", "GPUMIN fallback", "MINGEN fallback", "GFALOADFAST fallback")):
                r["nonnone_fallback"].append(line)
        if "out of memory" in line:
            r["oom"].append(line)
        if line.startswith("GAINDEX mode="):
            r["gaindex_mode"] = fields(line)["mode"]
        elif line.startswith("MINGEN "):
            r["mingen_mode"] = fields(line).get("mode")
        elif line.startswith("GFALOADFAST "):
            r["gfaloadfast"] = True
        elif line.startswith("GBUILDFAST "):
            r["gbuildfast"] = True
        elif line.startswith("INDEXEXTRA "):
            r["indexextra"] += 1
        elif line.startswith("IDXB "):
            f = fields(line)
            r["idxb_total"] += 1
            r["idxb_full0"] += f["full"] == "0"
        elif line.startswith("GPUIDX bucket="):
            f = fields(line)
            r["gpuidx_h2d_bytes"] += int(f["h2d_bytes"])
            r["gpuidx_h2d_ms"] += float(f["h2d_ms"])
            r["gpuidx_ev_h2d_ms"] += float(f.get("event_h2d_ms", 0))
            r["gpuidx_full0"] += f["full"] == "0"
            r["gpuidx_batches"] += int(f["batches"])
        elif line.startswith("GPUMIN chunks="):
            r["gpumin"] = fields(line)
        elif line.startswith("GPUIDX summary"):
            f = fields(line)
            r["summary_fallbacks"] = (f.get("fallbacks"), f.get("oom_events"), f.get("retries"))
    gb = lambda b, ms: round(b / ms / 1e6, 2) if ms > 0 and b > 0 else None
    r["idx_gbps"] = gb(r["gpuidx_h2d_bytes"], r["gpuidx_h2d_ms"])
    r["idx_ev_gbps"] = gb(r["gpuidx_h2d_bytes"], r["gpuidx_ev_h2d_ms"])
    if r["gpumin"]:
        g = r["gpumin"]
        r["min_gbps"] = gb(int(g["h2d_bytes"]), float(g["h2d_ms"]))
        r["min_ev_gbps"] = gb(int(g["h2d_bytes"]), float(g.get("event_upload_ms", 0)))
    else:
        r["min_gbps"] = r["min_ev_gbps"] = None
    return r


def runs_in(series, mode):
    d = RUNS / series / mode
    return sorted(p for p in d.iterdir() if p.is_dir()) if d.exists() else []


def load_run(series, mode, run):
    m = json.loads((run / "metrics.json").read_text())
    env = json.loads((run.parent / "environment.json").read_text())
    log = parse_log(run / "graphaligner.log")
    binary = m["command"][3]
    exp = EXPECT.get(mode)
    im = env["index_mode"]
    got = (binary, im["GA_INDEX_MODE"], im["GA_MINIMIZER_MODE"], im["GA_GRAPHBUILD_MODE"], im["GA_GFALOAD_MODE"], im["GA_INDEXEXTRA_MODE"])
    issues = []
    if exp and got != exp:
        issues.append(f"env/binary {got} != {exp}")
    if env["binary_sha256"] != SHA.get(binary):
        issues.append(f"binary sha {env['binary_sha256']}")
    if exp:
        if log["gaindex_mode"] != "gpu": issues.append(f"GAINDEX mode={log['gaindex_mode']}")
        if log["mingen_mode"] != exp[2]: issues.append(f"MINGEN mode={log['mingen_mode']}")
        if log["gbuildfast"] != (exp[3] == "cpu"): issues.append("GBUILDFAST presence")
        if log["gfaloadfast"] != (exp[4] == "fast"): issues.append("GFALOADFAST presence")
        if (log["indexextra"] == 2) != (exp[5] == "fast"): issues.append(f"INDEXEXTRA lines={log['indexextra']}")
        if any(im.get(k, "0") != "0" for k in ("GA_INDEX_VERIFY", "GA_MINIMIZER_VERIFY", "GA_GRAPHBUILD_VERIFY", "GA_GFALOAD_VERIFY", "GA_INDEXEXTRA_VERIFY")):
            issues.append("verify on")
    if log["idxb_total"] != m["workers"]:
        issues.append(f"IDXB lines {log['idxb_total']} != workers {m['workers']}")
    if not (run / "alignment.gaf").exists():
        issues.append("no alignment.gaf")
    row = {"series": series, "mode": mode, "run": run.name, "workload": m["workload"], "threads": m["workers"],
           "rep": m["repetition"], "cpus": m["cpus"], "binary": Path(binary).parent.name,
           "wall_s": m["wall_s"], **{k: m["phases"][v]["wall_s"] for k, v in PH.items()},
           "cpu_s": m["cpu_s"], "peak_rss_gib": m["peak_rss_kib"] / 1024 ** 2, "invol": m["involuntary_switches"],
           "sorted_gaf_sha256": m["sorted_gaf_sha256"], "gaf_records": m["gaf_records"],
           "idx_h2d_gbps": log["idx_gbps"], "idx_event_h2d_gbps": log["idx_ev_gbps"],
           "min_h2d_gbps": log["min_gbps"], "min_event_h2d_gbps": log["min_ev_gbps"],
           "idxb_full0": log["idxb_full0"], "idxb_total": log["idxb_total"], "gpuidx_full0": log["gpuidx_full0"],
           "gpuidx_batches": log["gpuidx_batches"], "degraded_lines": len(log["degraded"]),
           "nonnone_fallback_lines": len(log["nonnone_fallback"]), "oom_lines": len(log["oom"]),
           "gpuidx_summary_fallbacks_oom_retries": log["summary_fallbacks"], "issues": "; ".join(issues)}
    return row, log


def main():
    rows, logs = [], {}
    sets = [("gpu-final-main-rerun", "M4"), ("gpu-final-main-rerun", "M5"),
            ("gpu-final-main-rerun2", "M4"), ("gpu-final-main-rerun2", "M5"),
            ("gpu-final-scaling2", "M7"), ("gpu-final-scaling2", "M7n")]
    sets += [("gpu-final-main", m) for m in ("M4", "M5")]  # r01/r02 used in combined medians; r03 listed for completeness
    for series, mode in sets:
        for run in runs_in(series, mode):
            row, log = load_run(series, mode, run)
            rows.append(row)
            logs[(series, mode, run.name)] = log
    with (HERE / "per_run.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)

    print("== per run (new runs + gpu-final-main M4/M5)")
    for r in rows:
        print(f"{r['series']:22s} {r['mode']:3s} {r['run']:34s} wall={r['wall_s']:7.2f} idxH2D={r['idx_h2d_gbps']} ev={r['idx_event_h2d_gbps']} "
              f"minH2D={r['min_h2d_gbps']} ev={r['min_event_h2d_gbps']} full0={r['idxb_full0']}/{r['idxb_total']} gfull0={r['gpuidx_full0']} "
              f"batches={r['gpuidx_batches']} degr={r['degraded_lines']} fb={r['nonnone_fallback_lines']} oom={r['oom_lines']} "
              f"sum={r['gpuidx_summary_fallbacks_oom_retries']} invol={r['invol']} cpus={r['cpus']} issues=[{r['issues']}]")

    def pick(series, mode, workload, threads, reps):
        return [r for r in rows if r["series"] == series and r["mode"] == mode and r["workload"] == workload
                and r["threads"] == threads and r["rep"] in reps]

    groups = {}
    for mode in ("M7", "M7n"):
        for wl, t in (("full-339", 4), ("full-339", 12), ("full-339", 16), ("full-1536", 20)):
            groups[(wl, t, mode)] = pick("gpu-final-scaling2", mode, wl, t, (1, 2, 3))
    for mode in ("M4", "M5"):
        groups[("full-339", 20, mode)] = pick("gpu-final-main", mode, "full-339", 20, (1, 2)) + pick("gpu-final-main-rerun2", mode, "full-339", 20, (3,))
        groups[("full-339", 8, mode)] = pick("gpu-final-main", mode, "full-339", 8, (1, 2))
    for wl in ("chr22-384", "chr22-1536"):
        groups[(wl, 20, "M4")] = pick("gpu-final-main", "M4", wl, 20, (1, 2)) + pick("gpu-final-main-rerun", "M4", wl, 20, (3,))

    summary = {(r["workload"], int(r["threads"]), r["mode"]): r for r in csv.DictReader(open(RUNS / "gpu-final-summary.csv"))}
    cols = [("wall_s", "wall_s_med"), ("load", "load_s_med"), ("build", "build_s_med"), ("index", "index_s_med"),
            ("align", "align_s_med"), ("peak_rss_gib", "peak_rss_gib_med")]
    out = []
    print("\n== medians recomputed vs gpu-final-summary.csv (tolerance 0.006)")
    for key, g in groups.items():
        rec = {"workload": key[0], "threads": key[1], "mode": key[2], "n": len(g), "runs": " ".join(f"{r['series']}:{r['run']}" for r in g)}
        s = summary.get(key)
        mism = []
        for mine, theirs in cols:
            v = round(st.median(r[mine] for r in g), 2)
            rec[mine + "_med"] = v
            if s is None or abs(v - float(s[theirs])) > 0.006:
                mism.append(f"{theirs}: mine {v} csv {s and s[theirs]}")
        rec["wall_min"] = round(min(r["wall_s"] for r in g), 4); rec["wall_max"] = round(max(r["wall_s"] for r in g), 4)
        rec["invol_min"] = min(r["invol"] for r in g); rec["invol_max"] = max(r["invol"] for r in g)
        if s is not None:
            if int(s["n"]) != len(g): mism.append(f"n: mine {len(g)} csv {s['n']}")
            if abs(rec["wall_min"] - float(s["wall_s_min"])) > 0.001 or abs(rec["wall_max"] - float(s["wall_s_max"])) > 0.001:
                mism.append(f"wall min/max mine {rec['wall_min']}/{rec['wall_max']} csv {s['wall_s_min']}/{s['wall_s_max']}")
            if (int(s["invol_min"]), int(s["invol_max"])) != (rec["invol_min"], rec["invol_max"]):
                mism.append(f"invol mine {rec['invol_min']}/{rec['invol_max']} csv {s['invol_min']}/{s['invol_max']}")
        rec["gaf_sha_distinct"] = len({r["sorted_gaf_sha256"] for r in g})
        rec["mismatch"] = "; ".join(mism) or "none"
        out.append(rec)
        print(f"{key}: n={len(g)} wall={rec['wall_s_med']} load={rec['load_med']} build={rec['build_med']} index={rec['index_med']} "
              f"align={rec['align_med']} rss={rec['peak_rss_gib_med']} invol={rec['invol_min']}-{rec['invol_max']} "
              f"gafsha={rec['gaf_sha_distinct']} -> {rec['mismatch']}")
    with (HERE / "medians.csv").open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(out[0]))
        w.writeheader(); w.writerows(out)

    # GAF sha per workload across every final-series run (main, rerun, rerun2, scaling2) and the archive
    print("\n== sorted_gaf_sha256 per workload (all gpu-final-main*, gpu-final-scaling2 runs; archive trials)")
    shas = {}
    for series in ("gpu-final-main", "gpu-final-main-rerun", "gpu-final-main-rerun2", "gpu-final-scaling2"):
        for mf in sorted((RUNS / series).glob("*/*/metrics.json")):
            m = json.loads(mf.read_text())
            shas.setdefault(m["workload"], {}).setdefault(m["sorted_gaf_sha256"], []).append(f"{series}/{mf.parent.parent.name}/{mf.parent.name}")
    for wl, d in shas.items():
        print(wl, {k[:12]: len(v) for k, v in d.items()})
        if len(d) > 1:
            for k, v in d.items():
                print("   ", k[:12], v[:6])
    arch = {}
    for t in ("cpu-baseline", "cpu-postreboot", "cpu-full-postreboot", "cpu-full-gaps"):
        for r in csv.DictReader(open(RUNS / t / "trials.csv")):
            arch.setdefault((r["workload"], int(r["workers"])), []).append((t, r))
    for wl in shas:
        a = {r["sorted_gaf_sha256"] for k, v in arch.items() if k[0] == wl for _, r in v}
        print(f"archive {wl}: {[x[:12] for x in a]} match_final={set(shas[wl]) <= a}")

    print("\n== archive upstream medians (trials.csv)")
    claimed = {("full-339", 4): 718.14, ("full-339", 8): 449.47, ("full-339", 12): 407.01, ("full-339", 16): 386.29,
               ("full-339", 20): 350.36, ("full-1536", 20): 392.60}
    for key, c in claimed.items():
        for src, lst in sorted({t for t, _ in arch.get(key, [])} and {t: [r for tt, r in arch[key] if tt == t] for t, _ in arch[key]}.items()):
            walls = sorted(float(r["wall_s"]) for r in lst)
            print(f"{key} {src}: n={len(walls)} walls={[round(w, 2) for w in walls]} median={round(st.median(walls), 2)} placement={sorted({r['placement'] for r in lst})} cpus={sorted({r['cpus'] for r in lst})} claimed={c}")


if __name__ == "__main__":
    main()
