"""Run GraphAligner CPU trials with pinned affinity and per-phase resource samples."""

import argparse
import csv
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import re
import resource
import select
import subprocess
import time

from prepare_inputs import BENCHMARK, ROOT, digest, fasta_records


PHASES = ("load_graph", "build_graph", "minimizer_index", "alignment")
SAMPLE_SECONDS = 0.1
PAGE_KIB = os.sysconf("SC_PAGE_SIZE") / 1024
CLOCK_TICKS = os.sysconf("SC_CLK_TCK")
MARKERS = {
    "Build alignment graph": "build_graph",
    "Build minimizer seeder from the graph": "minimizer_index",
    "Align": "alignment",
    "Alignment finished": "shutdown",
}


def save_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def proc_sample(pid):
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
    except FileNotFoundError:
        return None
    cpu = (int(fields[11]) + int(fields[12])) / CLOCK_TICKS
    return cpu, int(fields[21]) * PAGE_KIB


def measure(command, log_path, *, observer=None, env=None):
    start = time.perf_counter()
    phase_starts = {}
    peak_by_phase = {}
    phase = "startup"
    cpu_now = 0.0
    errors = []
    trailing = b""
    with log_path.open("wb") as log, subprocess.Popen(
        command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0, env=env
    ) as process:
        fd = process.stdout.fileno()
        try:
            while True:
                ready, _, _ = select.select([fd], [], [], SAMPLE_SECONDS)
                sample = proc_sample(process.pid)
                if sample:
                    cpu_now, rss_kib = sample
                    peak_by_phase[phase] = max(rss_kib, peak_by_phase.get(phase, 0))
                if observer is not None:
                    observer(process.pid, phase)
                if not ready:
                    continue
                data = os.read(fd, 65536)
                if not data:
                    break
                log.write(data)
                trailing = trailing + data
                lines = trailing.split(b"\n")
                trailing = lines.pop()
                for raw in lines:
                    line = raw.decode(errors="replace").strip()
                    next_phase = MARKERS.get(line)
                    if line.startswith("Load graph from "):
                        next_phase = "load_graph"
                    if next_phase:
                        phase = next_phase
                        phase_starts[phase] = (time.perf_counter() - start, cpu_now)
                    if line.startswith("Alignment broke"):
                        errors.append(line)
            _, status, usage = os.wait4(process.pid, 0)
            process.returncode = os.waitstatus_to_exitcode(status)
        except BaseException:
            process.kill()
            process.wait()
            raise
    wall = time.perf_counter() - start
    if process.returncode or errors or set(phase_starts) != set(PHASES) | {"shutdown"}:
        raise RuntimeError(f"GraphAligner failed or lacked phase markers. See {log_path}")
    phase_metrics = {}
    for current, after in zip(PHASES, (*PHASES[1:], "shutdown")):
        phase_wall, phase_cpu = phase_starts[current]
        end_wall, end_cpu = phase_starts[after]
        phase_metrics[current] = {
            "wall_s": end_wall - phase_wall,
            "cpu_s": end_cpu - phase_cpu,
            "sampled_peak_rss_kib": peak_by_phase.get(current, 0),
        }
    return {
        "wall_s": wall,
        "cpu_s": usage.ru_utime + usage.ru_stime,
        "peak_rss_kib": usage.ru_maxrss,
        "major_page_faults": usage.ru_majflt,
        "voluntary_switches": usage.ru_nvcsw,
        "involuntary_switches": usage.ru_nivcsw,
        "phases": phase_metrics,
    }


def gaf_metrics(path, read_ids):
    rows = path.read_bytes().splitlines()
    alignments = set()
    core_rows = []
    for row in rows:
        fields = row.split(b"\t")
        if len(fields) < 12 or fields[0] not in read_ids:
            raise ValueError(f"Invalid GAF record in {path}")
        alignments.add(fields[0])
        cigar = next((field for field in fields[12:] if field.startswith(b"cg:Z:")), b"")
        core_rows.append(b"\t".join([*fields[:11], cigar]))
    return {
        "aligned_reads": len(alignments),
        "gaf_records": len(rows),
        "sorted_gaf_sha256": hashlib.sha256(b"\n".join(sorted(rows))).hexdigest(),
        "sorted_path_cigar_sha256": hashlib.sha256(b"\n".join(sorted(core_rows))).hexdigest(),
    }


def prewarm(paths):
    for path in paths:
        with path.open("rb") as stream:
            while stream.read(8 * 1024**2):
                pass


def capture_metadata(binary, inputs, matrix, build_prefix):
    repo = ROOT / "GraphAligner"
    version = subprocess.check_output([str(binary), "--version"], text=True).strip()
    commit = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    if binary == repo / "bin/GraphAligner" and commit not in version:
        raise ValueError("The source-build binary version does not match the checked-out commit")
    packages = []
    if build_prefix:
        for path in sorted((build_prefix / "conda-meta").glob("*.json")):
            package = json.loads(path.read_text())
            packages.append({key: package[key] for key in ("name", "version", "build", "url")})
    return {
        "binary": str(binary),
        "binary_sha256": digest(binary),
        "version": version,
        "source_commit": commit if commit in version else None,
        "submodules": subprocess.check_output(
            ["git", "-C", str(repo), "submodule", "status", "--recursive"], text=True
        ).splitlines(),
        "kernel": os.uname().release,
        "architecture": os.uname().machine,
        "cpu_topology": subprocess.check_output(["lscpu", "-e=CPU,CORE,SOCKET,MAXMHZ"], text=True),
        "cpu_model": next(line.split(":", 1)[1].strip()
                          for line in Path("/proc/cpuinfo").read_text().splitlines()
                          if line.startswith("model name")),
        "cpu_governors": sorted({path.read_text().strip() for path in Path("/sys/devices/system/cpu").glob(
            "cpu[0-9]*/cpufreq/scaling_governor"
        )}),
        "allowed_cpus": sorted(os.sched_getaffinity(0)),
        "build_packages": packages,
        "matrix": matrix,
        "inputs": inputs,
        "sampling_s": SAMPLE_SECONDS,
    }


def write_csv(output):
    metrics = [json.loads(path.read_text()) for path in sorted(output.glob("*/metrics.json"))]
    rows = []
    for result in metrics:
        phases = result.pop("phases")
        result.pop("command")
        for name, values in phases.items():
            result.update({f"{name}_{key}": value for key, value in values.items()})
        rows.append(result)
    temporary = output / "trials.tmp"
    with temporary.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(output / "trials.csv")


def run_trial(output, binary, inputs, label, specification, repetition, configuration, *, observer=None, env=None):
    placement, workers, cpus = configuration
    name = f"{label}-{placement}-t{workers:02d}-r{repetition:02d}"
    directory = output / name
    directory.mkdir(exist_ok=True)
    metrics_file = directory / "metrics.json"
    if metrics_file.exists():
        return
    graph = inputs[specification["graph"]]
    reads = inputs[specification["reads"]]
    graph_path, reads_path = ROOT / graph["file"], ROOT / reads["file"]
    gaf_path = directory / "alignment.gaf"
    with gzip.open(reads_path, "rb") as stream:
        read_ids = {name.split()[0] for name, _ in fasta_records(stream)}
    if len(read_ids) != reads["reads"]:
        raise ValueError(f"Read count does not match the manifest for {reads_path}")
    prewarm((graph_path, reads_path))
    command = [
        "taskset", "--cpu-list", cpus, str(binary),
        "-g", str(graph_path), "-f", str(reads_path), "-a", str(gaf_path),
        "-x", "vg", "-t", str(workers),
    ]
    log = directory / "graphaligner.log"
    print(f"Starting {name}", flush=True)
    result = measure(command, log, observer=observer, env=env)
    data = log.read_text(errors="replace")
    input_summary = re.search(r"^Input reads: (\d+) \((\d+)bp\)", data, re.MULTILINE)
    if not input_summary or tuple(map(int, input_summary.groups())) != (reads["reads"], reads["bases"]):
        raise ValueError(f"GraphAligner read totals differ from the manifest. See {log}")
    quality = gaf_metrics(gaf_path, read_ids)
    if not quality["aligned_reads"]:
        raise ValueError(f"No alignments in {gaf_path}")
    summary = {
        "workload": label,
        "placement": placement,
        "workers": workers,
        "cpus": cpus,
        "repetition": repetition,
        "reads": reads["reads"],
        "bases": reads["bases"],
        "graph_sha256": graph["sha256"],
        "reads_sha256": reads["sha256"],
        **result,
        **quality,
        "alignment_bases_per_s": reads["bases"] / result["phases"]["alignment"]["wall_s"],
        "end_to_end_bases_per_s": reads["bases"] / result["wall_s"],
        "command": command,
    }
    save_json(metrics_file, summary)
    write_csv(output)
    print(f"Finished {name}: {result['wall_s']:.1f} s, {result['peak_rss_kib'] / 1024**2:.2f} GiB", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", default=ROOT / "GraphAligner/bin/GraphAligner", type=Path)
    parser.add_argument("--build-prefix", default=ROOT / ".graphaligner-build-env", type=Path)
    parser.add_argument("--matrix", default=BENCHMARK / "cpu_matrix.json", type=Path)
    parser.add_argument("--output", default=BENCHMARK / "runs/cpu-baseline", type=Path)
    parser.add_argument("--workloads", nargs="+")
    args = parser.parse_args()
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    inputs = json.loads((BENCHMARK / "inputs/manifest.json").read_text())
    matrix = json.loads(args.matrix.read_text())
    binary = args.binary.resolve(strict=True)
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    metadata = capture_metadata(binary, inputs, matrix, args.build_prefix)
    manifest_file = output / "environment.json"
    if manifest_file.exists() and json.loads(manifest_file.read_text()) != metadata:
        raise ValueError("This output already contains runs from a different environment or matrix")
    save_json(manifest_file, metadata)
    labels = args.workloads or matrix.keys()
    verified = set()
    for label in labels:
        specification = matrix[label]
        for key in (specification["graph"], specification["reads"]):
            source = inputs[key]
            if key not in verified and digest(ROOT / source["file"]) != source["sha256"]:
                raise ValueError(f"Input checksum changed for {source['file']}")
            verified.add(key)
        for repetition in range(1, specification["repetitions"] + 1):
            configs = list(specification["configurations"])
            random.Random(repetition).shuffle(configs)
            for configuration in configs:
                run_trial(output, binary, inputs, label, specification, repetition, configuration)


if __name__ == "__main__":
    main()
