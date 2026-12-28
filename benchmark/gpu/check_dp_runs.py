"""Alignment and wall time of run_dp_check.sh outputs and exact GAF comparison with the archived M1 output. Usage: check_dp_runs.py <dir>...  Runs marked .incomplete or .degraded
are left out and listed. Exit 1 if a GAF differs or no run was found."""
import json, subprocess, sys
from pathlib import Path
bench = Path(__file__).resolve().parent.parent
ok, n = True, 0
for m in sorted(x for d in sys.argv[1:] for x in Path(d).glob("**/metrics.json")):
    w = m.parent.name
    if ".incomplete-" in str(m) or ".degraded-" in str(m):
        print(f"left out: {m.parent}")
        continue
    ref = bench / ("runs/genome-sample/series/M1" if w.startswith("genome") else "runs/gpu-final-main/M1") / w / "alignment.gaf"
    ref = ref if ref.exists() else ref.with_suffix(".gaf.gz")
    same = subprocess.run([sys.executable, str(bench / "compare_gaf.py"), str(ref), str(m.parent / "alignment.gaf"), "--require-exact"], capture_output=True).returncode == 0
    x = json.loads(m.read_text())
    print(f"{m.parent.parent} {w}: alignment {x['phases']['alignment']['wall_s']:.2f} s, wall {x['wall_s']:.2f} s, GAF exact {same}")
    ok &= same; n += 1
sys.exit(not (ok and n))
