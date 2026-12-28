"""Reported M7 against the new alignment code in one series (runs/gpu-dp-d3final). Runs after timing; also compares every GAF with the archived M1 output.
Writes summary.csv and gaf.txt. Missing repetitions stay missing."""
import csv, json, statistics as st, subprocess, sys
from pathlib import Path
bench = Path(__file__).resolve().parent.parent
root = bench / "runs/gpu-dp-d3final"
rows, gaf, ok = [], [], True
for w in ("chr22-1536", "full-339", "genome-4000"):
    ref = bench / ("runs/genome-sample/series/M1" if w == "genome-4000" else "runs/gpu-final-main/M1") / f"{w}-all-t20-r01/alignment.gaf"
    ref = ref if ref.exists() else ref.with_suffix(".gaf.gz")
    t = {"M7": {}, "new": {}}
    for m in t:
        for r in (1, 2, 3):
            d = root / f"{w}-{m}-r{r}/{w}-all-t20-r01"
            if not (d / "metrics.json").exists():
                continue
            x = json.loads((d / "metrics.json").read_text())
            log = (d / "graphaligner.log").read_text(errors="replace")
            same = subprocess.run([sys.executable, str(bench / "compare_gaf.py"), str(ref), str(d / "alignment.gaf"), "--require-exact"], capture_output=True).returncode == 0
            mode = "ALIGN node=fast" in log and "ALIGN node fallbacks=0" in log if m == "new" else "ALIGN " not in log
            gaf.append(f"{w} {m} r{r} gaf_exact={same} expected_mode={mode}")
            ok &= same and mode
            t[m][r] = (x["phases"]["alignment"]["wall_s"], x["wall_s"], x["involuntary_switches"])
    pairs = sorted(set(t["M7"]) & set(t["new"]))
    for i, stage in enumerate(("alignment", "wall")):
        a, b = ([t[m][r][i] for r in pairs] for m in ("M7", "new"))
        rows.append(dict(workload=w, stage=stage, n=len(pairs), M7_s=round(st.median(a), 2), M7_min=round(min(a), 2), M7_max=round(max(a), 2), new_s=round(st.median(b), 2),
                         new_min=round(min(b), 2), new_max=round(max(b), 2), median_ratio=round(st.median(a) / st.median(b), 3), paired=" ".join(f"{p / q:.3f}" for p, q in zip(a, b)),
                         involuntary=" ".join(str(t[m][r][2]) for m in t for r in pairs)))
        print(rows[-1])
(root / "gaf.txt").write_text("\n".join(gaf) + "\n")
print(len(gaf), "runs, all exact and in the expected mode:", ok)
with (root / "summary.csv").open("w", newline="") as h:
    out = csv.DictWriter(h, rows[0]); out.writeheader(); out.writerows(rows)
sys.exit(not ok)
