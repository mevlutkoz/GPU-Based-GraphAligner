"""Summary of run_dp_d5final.sh: median (min-max) of alignment and wall time, unpaired median ratios, same-repetition paired ratios, noise indicators.
Usage: summarize_dp_d5final.py [series dir]. GAF equality is checked separately (check_dp_runs.py). Writes <series>/summary.csv. Exit 1 if a run is missing."""
import csv, json, statistics as st, sys
from pathlib import Path
D = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/gpu-dp-d5final")
R = {}
for w in ("chr22-1536", "full-339", "genome-4000"):
    for k in ("M7", "cpu", "gpu"):
        for r in (1, 2, 3):
            d = D / f"{w}-{k}-r{r}"
            m = list(d.glob("*/metrics.json"))
            if len(m) != 1 or not (d / "done").exists(): sys.exit(f"missing run: {d}")
            R[w, k, r] = json.loads(m[0].read_text())
VAL = {"alignment": lambda x: x["phases"]["alignment"]["wall_s"], "wall": lambda x: x["wall_s"]}
rows = []
for w in ("chr22-1536", "full-339", "genome-4000"):
    for name, f in VAL.items():
        v = {k: [f(R[w, k, r]) for r in (1, 2, 3)] for k in ("M7", "cpu", "gpu")}
        for k, x in v.items(): rows.append([w, name, k, "seconds", st.median(x), min(x), max(x)])
        for a, b in (("M7", "cpu"), ("cpu", "gpu"), ("M7", "gpu")):
            p = [i / j for i, j in zip(v[a], v[b])]
            rows.append([w, name, f"{a}/{b}", "ratio_of_medians", st.median(v[a]) / st.median(v[b]), "", ""])
            rows.append([w, name, f"{a}/{b}", "paired_ratio", st.median(p), min(p), max(p)])
with (D / "summary.csv").open("w", newline="") as f:
    c = csv.writer(f); c.writerow(["workload", "metric", "what", "kind", "median", "min", "max"])
    for r in rows:
        r = [f"{x:.4f}" if isinstance(x, float) else x for x in r]; c.writerow(r); print(*r, sep="\t")
print("\nnoise: involuntary switches")
for key, x in R.items(): print(*key, x.get("involuntary_switches"), sep="\t")
