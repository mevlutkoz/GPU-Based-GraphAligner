#!/usr/bin/env python3
# Independent recomputation of G8 assess series from raw files.
import json, re, statistics, subprocess, sys, hashlib
from pathlib import Path
B = Path("/home/ubuntu/Masaüstü/moolut/benchmark")
REF = B / "runs/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf"
def sorted_sha(p):
    return hashlib.sha256(b"".join(sorted(p.read_bytes().splitlines(keepends=True)))).hexdigest()
REFSHA = sorted_sha(REF)
def kv(line): return dict(re.findall(r"(\w+)=(\S+)", line))
rows = []
for series in sys.argv[1:]:
    S = B / "runs" / series
    for d in sorted(p for p in S.iterdir() if p.is_dir() and re.search(r"-r\d+$", p.name)):
        mode, rep = d.name.rsplit("-r", 1)
        run = d / "full-339-all-t20-r01"
        m = json.loads((run / "metrics.json").read_text())
        env = json.loads((d / "environment.json").read_text())
        log = (run / "graphaligner.log").read_text(errors="replace").splitlines()
        ms = [kv(l) for l in log if l.startswith("MINSTREAM ")]
        fa = [float(kv(l)["ms"]) for l in log if l.startswith("GBUILD fin_asserts_post")]
        fin = [float(kv(l)["ms"]) for l in log if l.startswith("GBUILD gb_finalize")]
        idxb = [kv(l) for l in log if l.startswith("IDXB ")]
        fb = [l for l in log if "fallback=" in l and "fallback=none" not in l]
        bad = [l for l in log if re.search(r"out of memory|degraded|result=FAIL|test fault", l)]
        stdout = (S / f"{d.name}.stdout").read_text(errors="replace") if (S / f"{d.name}.stdout").exists() else ""
        rc = subprocess.run([sys.executable, str(B / "compare_gaf.py"), str(REF), str(run / "alignment.gaf"), "--require-exact"], capture_output=True).returncode
        ph = m["phases"]
        rows.append(dict(series=series, mode=mode, rep=int(rep), bin=env["binary"].split("/")[-2], sha=env["binary_sha256"][:12],
            env={k: v for k, v in env["ga_environment"].items() if k in ("GA_MINSTREAM_ZERO", "GA_GPUIDX_PREPARE_SLOTS", "GA_GPUIDX_UPLOAD")},
            wall=m["wall_s"], load=ph["load_graph"]["wall_s"], build=ph["build_graph"]["wall_s"], index=ph["minimizer_index"]["wall_s"], align=ph["alignment"]["wall_s"],
            invol=m["involuntary_switches"], ms_build=float(ms[0]["build_ms"]) if ms else None, ms_zero=float(ms[0]["zero_ms"]) if ms and "zero_ms" in ms[0] else None,
            zero=ms[0].get("zero") if ms else None, fin_post=fa[0] if fa else None, fin=fin[0] if fin else None,
            prep_wait=sum(float(b.get("prepare_wait_ms", 0)) for b in idxb), prep=sum(float(b.get("prepare_ms", 0)) for b in idxb), nidxb=len(idxb),
            fb=len(fb), bad=len(bad), gafrc=rc, sortedsha=(sorted_sha(run / "alignment.gaf") == REFSHA), err=("Traceback" in stdout or "Error" in stdout)))
for r in rows:
    print(f"{r['series']:22s} {r['mode']:16s} r{r['rep']} {r['bin']:22s} {r['sha']} {r['env']} wall={r['wall']:.2f} load={r['load']:.2f} build={r['build']:.2f} index={r['index']:.2f} align={r['align']:.2f} invol={r['invol']} msb={r['ms_build']} z={r['ms_zero']}/{r['zero']} finpost={r['fin_post']} fin={r['fin']} prepwait={r['prep_wait']:.0f} prep={r['prep']:.0f} nidxb={r['nidxb']} fb={r['fb']} bad={r['bad']} gafrc={r['gafrc']} sortedeq={r['sortedsha']} err={r['err']}")
print()
med = statistics.median
print(f"{'series':22s} {'mode':16s} n wall_med [min-max] load build index align msbuild mszero finpost fin prepwait invol[min-max] gaf_ok")
for key in dict.fromkeys((r["series"], r["mode"]) for r in rows):
    g = [r for r in rows if (r["series"], r["mode"]) == key]
    f = lambda k: med([r[k] for r in g if r[k] is not None]) if any(r[k] is not None for r in g) else float("nan")
    print(f"{key[0]:22s} {key[1]:16s} {len(g)} {f('wall'):.2f} [{min(r['wall'] for r in g):.2f}-{max(r['wall'] for r in g):.2f}] {f('load'):.2f} {f('build'):.2f} {f('index'):.2f} {f('align'):.2f} {f('ms_build'):.1f} {f('ms_zero'):.1f} {f('fin_post'):.1f} {f('fin'):.1f} {f('prep_wait'):.0f} [{min(r['invol'] for r in g)}-{max(r['invol'] for r in g)}] {sum(1 for r in g if r['gafrc']==0 and r['sortedsha'])}/{len(g)}")
