"""D3 timing: alignment stage of GA_ALIGN_NODE=fast vs AVX2 helpers only in the same binary. Writes runs/gpu-dp-d3d/timing/summary.csv."""
import csv, json, statistics as st
from pathlib import Path
root = Path(__file__).resolve().parent.parent / "runs/gpu-dp-d3d/timing"
rows = []
for w in ("chr22-1536", "full-339", "genome-4000"):
    t = {}
    for m in ("upstream", "fast"):
        for r in (1, 2, 3):
            x = json.loads((root / f"{w}-{m}-r{r}/{w}-all-t20-r01/metrics.json").read_text())
            t[m, r] = (x["phases"]["alignment"]["wall_s"], x["involuntary_switches"])
    u, f = ([t[m, r][0] for r in (1, 2, 3)] for m in ("upstream", "fast"))
    rows.append(dict(workload=w, n=3, upstream_s=round(st.median(u), 2), upstream_min=round(min(u), 2), upstream_max=round(max(u), 2),
                     fast_s=round(st.median(f), 2), fast_min=round(min(f), 2), fast_max=round(max(f), 2), median_ratio=round(st.median(u) / st.median(f), 3),
                     paired_ratios=" ".join(f"{a / b:.3f}" for a, b in zip(u, f)), involuntary=" ".join(str(t[m, r][1]) for m in ("upstream", "fast") for r in (1, 2, 3))))
    print(rows[-1])
with (root / "summary.csv").open("w", newline="") as h:
    out = csv.DictWriter(h, rows[0]); out.writeheader(); out.writerows(rows)
