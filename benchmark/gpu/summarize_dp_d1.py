"""D1 summary: M7 / M7n / nd / ndn, alignment stage and wall. Every run's GAF is compared with the archived original (M1) output
(compare_gaf.py --require-exact); a run that differs is reported and excluded. Usage: summarize_dp_d1.py [series dir]"""
import csv
import json
import statistics
import subprocess
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parents[1]
REFERENCE = {"chr22-1536": "runs/gpu-final-main/M1/chr22-1536-all-t20-r01", "full-339": "runs/gpu-final-main/M1/full-339-all-t20-r01",
             "genome-4000": "runs/genome-sample/series/M1/genome-4000-all-t20-r01"}


def gaf(folder):
    plain = folder / "alignment.gaf"
    return plain if plain.exists() else folder / "alignment.gaf.gz"


def main():
    series = BENCH / (sys.argv[1] if len(sys.argv) > 1 else "runs/gpu-dp-d1")
    rows, summary = [], []
    for workload, reference in REFERENCE.items():
        for mode in ("M7", "M7n", "nd", "ndn"):
            for folder in sorted((series / mode).glob(f"{workload}-all-t20-r*")):
                if folder.name.endswith("pcie-degraded"):
                    continue
                metrics = json.loads((folder / "metrics.json").read_text())
                exact = subprocess.run([sys.executable, BENCH / "compare_gaf.py", gaf(BENCH / reference), gaf(folder), "--require-exact"],
                                       stdout=subprocess.DEVNULL).returncode == 0
                rows.append({"workload": workload, "mode": mode, "run": folder.name, "wall_s": metrics["wall_s"],
                             "align_s": metrics["phases"]["alignment"]["wall_s"], "cpu_s": metrics["cpu_s"],
                             "invol": metrics["involuntary_switches"], "gaf_exact_m1": exact})
    for workload in REFERENCE:
        base = None
        for mode in ("M7", "M7n", "nd", "ndn"):
            ok = [r for r in rows if r["workload"] == workload and r["mode"] == mode and r["gaf_exact_m1"]]
            runs = sum(r["workload"] == workload and r["mode"] == mode for r in rows)
            align, wall = [r["align_s"] for r in ok], [r["wall_s"] for r in ok]
            row = {"workload": workload, "mode": mode, "n": len(ok), "gaf_exact": f"{len(ok)}/{runs}", "align_med": statistics.median(align),
                   "align_min": min(align), "align_max": max(align), "wall_med": statistics.median(wall), "wall_min": min(wall), "wall_max": max(wall)}
            base = base or row
            row["align_vs_m7"] = base["align_med"] / row["align_med"]
            row["wall_vs_m7"] = base["wall_med"] / row["wall_med"]
            summary.append(row)
            print(" ".join(f"{k}={v:.3f}" if isinstance(v, float) else f"{k}={v}" for k, v in row.items()))
    for name, data in (("dp-d1-runs.csv", rows), ("dp-d1-summary.csv", summary)):
        with open(series / name, "w", newline="") as stream:
            writer = csv.DictWriter(stream, data[0].keys())
            writer.writeheader()
            writer.writerows(data)


if __name__ == "__main__":
    main()
