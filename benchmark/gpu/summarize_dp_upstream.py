"""Summary of run_dp_upstream.sh: medians, ranges and same-repetition ratios per phase. Usage: summarize_dp_upstream.py [series dir]. Writes <series>/summary.csv."""
import csv, json, statistics as st, sys
from pathlib import Path
D = Path(sys.argv[1] if len(sys.argv) > 1 else "runs/gpu-dp-upstream")
def load(w, k, r):
    d = D / f"{w}-{k}-r{r}"; m = list(d.glob("*/metrics.json"))
    if len(m) != 1 or not (d / "done").exists(): sys.exit(f"missing run: {d}")
    return json.loads(m[0].read_text())
out = []
for w in ("chr22-1536", "full-339", "genome-4000"):
    R = {k: [load(w, k, r) for r in (1, 2, 3)] for k in ("upstream", "gpu")}
    for m in ("wall", "load_graph", "build_graph", "minimizer_index", "alignment"):
        a, b = ([x["wall_s"] if m == "wall" else x["phases"][m]["wall_s"] for x in R[k]] for k in ("upstream", "gpu"))
        p = [i / j for i, j in zip(a, b)]
        out.append([w, m, *(f"{x:.4f}" for x in (st.median(a), min(a), max(a), st.median(b), min(b), max(b), st.median(a) / st.median(b), min(p), max(p)))])
with (D / "summary.csv").open("w", newline="") as f:
    c = csv.writer(f); c.writerow("workload,phase,upstream_median,upstream_min,upstream_max,gpu_median,gpu_min,gpu_max,ratio_of_medians,paired_min,paired_max".split(",")); c.writerows(out)
