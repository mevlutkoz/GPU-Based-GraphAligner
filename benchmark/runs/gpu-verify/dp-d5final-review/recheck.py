"""Independent recheck of runs/gpu-dp-d5final (does not use the project's summary or GAF scripts). Run from benchmark/."""
import csv, gzip, hashlib, json, re, statistics as st, subprocess, datetime as dt
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
S = Path("runs/gpu-dp-d5final"); W = ("chr22-1536", "full-339", "genome-4000"); K = ("M7", "cpu", "gpu")
def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        while b := f.read(1 << 22): h.update(b)
    return h.hexdigest()
def gaf(p):
    b = (gzip.open if str(p).endswith(".gz") else open)(p, "rb").read().split(b"\n")
    if b[-1] == b"": b.pop()
    return hashlib.sha256(b"\n".join(sorted(b))).hexdigest(), len(b)
def birth(p): return float(subprocess.check_output(["stat", "-c", "%.W", p], text=True).replace(",", "."))
print("## file hashes")
M = {w: json.loads(Path("inputs/manifest.json" if w != "genome-4000" else "inputs/genome_sample_manifest.json").read_text()) for w in W}
for l in (S / "inputs.sha256").read_text().splitlines():
    h, p = l.split(maxsplit=1); print(p, h[:12], "OK" if sha(p) == h else "CHANGED")
runs = {}; print("\n## runs"); dirs = sorted(p for p in S.iterdir() if p.is_dir()); print("dirs", len(dirs))
allin = {}
for d in dirs:
    w, k, r = re.fullmatch(r"(.+)-(M7|cpu|gpu)-r(\d)", d.name).groups()
    j = next(d.glob("*/metrics.json")); x = json.loads(j.read_text()); e = json.loads((d / "environment.json").read_text())
    log = j.parent / "graphaligner.log"; t = log.read_text(errors="replace")
    x["bin"] = e["binary_sha256"]; x["ga"] = e["ga_environment"]; x["t"] = t; x["cmd"] = x["command"]
    x["fswall"] = log.stat().st_mtime - birth(log); x["start"] = birth(log); x["gaffile"] = j.parent / "alignment.gaf"; x["done"] = (d / "done").exists()
    allin[x["command"][5]] = x["graph_sha256"]; allin[x["command"][7]] = x["reads_sha256"]
    runs[w, k, int(r)] = x
for p, h in allin.items(): print("input", Path(p).name, h[:12], "OK" if sha(p) == h else "DIFFERS")
exp = {"M7": "3c19cd8d6aee", "cpu": "c9e3e90609ee", "gpu": "c9e3e90609ee"}
bad = 0; envs = {}
for (w, k, r), x in sorted(runs.items(), key=lambda i: i[1]["start"]):
    t = x["t"]; envs.setdefault(k, set()).add(json.dumps(x["ga"], sort_keys=True))
    n = len(re.findall(r"^IDXB .*mode=gpu full=1 .*fallback=none", t, re.M)); dp = re.search(r"^GPUDP jobs=.*$", t, re.M); host = re.search(r"^GPUDPHOST .*$", t, re.M)
    sus = [l[:160] for l in t.splitlines() if re.search(r"error|degraded|out of memory|failed=[1-9]|fallbacks?=[1-9]|fallback=(?!none)|returned=[1-9]|retries=[1-9]|oom_events=[1-9]|fault", l, re.I)]
    g = [float(b) / float(a) / 1e6 for a, b in re.findall(r"^GPUMIN .*? h2d_ms=([\d.]+).*?h2d_bytes=(\d+)", t, re.M)]
    ok = x["bin"].startswith(exp[k]) and n == 20 and bool(dp) == (k == "gpu") and not sus and x["done"] and x["workers"] == 20 and x["cpus"] == "0-19" and x["aligned_reads"] == x["reads"]
    bad += not ok
    ph = {p: v["wall_s"] for p, v in x["phases"].items()}
    print(w, k, r, dt.datetime.fromtimestamp(x["start"]).strftime("%T"), f"wall={x['wall_s']:.2f} fs={x['fswall']:.2f} align={ph['alignment']:.2f} idx={ph['minimizer_index']:.2f} cpu_s={x['cpu_s']:.0f} align_cpu={x['phases']['alignment']['cpu_s']:.0f} rss={x['peak_rss_kib']/2**20:.1f} inv={x['involuntary_switches']} vol={x['voluntary_switches']} h2d={g[0] if g else 0:.1f}", "OK" if ok else "BAD", sus[:3])
    if dp: print("   ", dp[0][:230], "|", host[0][:130])
print("bad", bad, "distinct env per variant", {k: len(v) for k, v in envs.items()})
print("\n## order.log interval minus wall")
prev = None
for l in (S / "order.log").read_text().splitlines():
    c = re.search(r"(\d\d:\d\d:\d\d)$", l)[1]; c = dt.datetime.strptime(c, "%H:%M:%S")
    m = re.match(r"(\S+) (M7|cpu|gpu) r(\d) rc=0", l)
    if m: print(m[1], m[2], m[3], int((c - prev).total_seconds()), f"{(c-prev).total_seconds()-runs[m[1], m[2], int(m[3])]['wall_s']:.1f}", end="; ")
    prev = c
print("\n\n## medians")
F = {"align": lambda x: x["phases"]["alignment"]["wall_s"], "wall": lambda x: x["wall_s"]}; med = {}
for w in W:
    for m, f in F.items():
        v = {k: [f(runs[w, k, r]) for r in (1, 2, 3)] for k in K}
        for k in K: med[w, m, k] = st.median(v[k]); print(w, m, k, f"{st.median(v[k]):.2f} ({min(v[k]):.2f}-{max(v[k]):.2f})", [round(a, 2) for a in v[k]])
        for a, b in (("M7", "cpu"), ("cpu", "gpu"), ("M7", "gpu")):
            print("   ", f"{a}/{b} {med[w,m,a]/med[w,m,b]:.3f} paired", [round(i / j, 3) for i, j in zip(v[a], v[b])], f"extremes {min(v[a])/max(v[b]):.3f}-{max(v[a])/min(v[b]):.3f}", f"drop r1: {st.mean(v[a][1:])/st.mean(v[b][1:]):.3f}")
print("\n## GAF")
def ref(w): return Path("runs/genome-sample/series/M1" if w[0] == "g" else "runs/gpu-final-main/M1")
refs = {w: sorted(ref(w).glob(f"{w}-all-t20-r0?/alignment.gaf")) for w in W}
up = {"chr22-1536": sorted(Path("runs/cpu-postreboot").glob("chr22-1536-all-t20-r0?/")) + sorted(Path("runs/cpu-baseline").glob("chr22-1536-*/")), "full-339": sorted(Path("runs/cpu-full-postreboot").glob("full-339-all-t20-r0?/")) + sorted(Path("runs/cpu-baseline").glob("full-339-*/"))}
upf = {w: [next(iter(sorted(d.glob("alignment.gaf*"))), None) for d in v] for w, v in up.items()}
with ThreadPoolExecutor(8) as T:
    H = dict(zip([(k, x) for k, x in runs.items()] and list(runs), T.map(gaf, [x["gaffile"] for x in runs.values()])))
eq = 0
for w in W:
    rh = {gaf(p) for p in refs[w]}; print(w, "M1 refs", len(refs[w]), {(a[:16], b) for a, b in rh})
    for p in upf.get(w, []):
        if p: print("   upstream binary", p.parent, gaf(p)[0][:16], json.loads((p.parent.parent / "environment.json").read_text())["binary_sha256"][:12])
        else: print("   upstream: no gaf")
    hs = [H[w, k, r] for k in K for r in (1, 2, 3)]; eq += sum(h in rh for h in hs); print("   series", {(a[:16], b) for a, b in hs}, "equal", sum(h in rh for h in hs))
    m1 = json.loads((refs[w][0].parent / "metrics.json").read_text()); x = runs[w, "gpu", 1]; print("   inputs same as M1", m1["graph_sha256"] == x["graph_sha256"], m1["reads_sha256"] == x["reads_sha256"])
    print("   recorded hashes match files", all(runs[w, k, r]["sorted_gaf_sha256"] == H[w, k, r][0] for k in K for r in (1, 2, 3)))
print("equal", eq, "/ 27")
print("\n## original -> gpu (cross-series)")
for w in W:
    b = ref(w).parent
    def old(m): return [json.loads(p.read_text()) for p in sorted((b / m).glob(f"{w}-all-t20-r0?/metrics.json"))]
    for m, f in F.items():
        o, s = [f(x) for x in old("M1")], [f(x) for x in old("M7")]; O, G, D = st.median(o), med[w, m, "gpu"], med[w, m, "M7"] / st.median(s)
        g = [f(runs[w, "gpu", r]) for r in (1, 2, 3)]
        print(w, m, "M1", [round(a, 2) for a in o], f"med {O:.2f}; M7 old {[round(a,2) for a in s]} med {st.median(s):.2f} new {med[w,m,'M7']:.2f} drift {100*(D-1):+.1f}%; M1/gpu {O/G:.2f} extremes {min(o)/max(g):.2f}-{max(o)/min(g):.2f}; chained via M7 {O/st.median(s)*med[w,m,'M7']/G:.2f}")
