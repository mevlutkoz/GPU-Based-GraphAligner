"""One run of the untouched upstream binary (runs/cpu-baseline/GraphAligner.cpu) with run_cpu.py's own measurement code; adds only the genome sample to the known inputs.
Usage: run_upstream.py <workload> <output dir>"""
import json, resource, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import run_cpu as rc
from prepare_inputs import BENCHMARK, ROOT, digest
SHA = "8340038130fae6b3d0c06c06ad8d88e4fee1182a6a09e9bfb4d69fd03cf4cc8e"
workload, output = sys.argv[1], Path(sys.argv[2]).resolve()
resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
inputs = json.loads((BENCHMARK / "inputs/manifest.json").read_text()) | json.loads((BENCHMARK / "inputs/genome_sample_manifest.json").read_text())
matrix = json.loads((BENCHMARK / "gpu/matrices/dp_d1.json").read_text())
binary = BENCHMARK / "runs/cpu-baseline/GraphAligner.cpu"
if digest(binary) != SHA: sys.exit("unexpected upstream binary")
spec = matrix[workload]
for key in (spec["graph"], spec["reads"]):
    if digest(ROOT / inputs[key]["file"]) != inputs[key]["sha256"]: sys.exit(f"input changed: {key}")
output.mkdir(parents=True)
rc.save_json(output / "environment.json", rc.capture_metadata(binary, inputs, matrix, ROOT / ".graphaligner-build-env"))
rc.run_trial(output, binary, inputs, workload, spec, 1, spec["configurations"][0])
