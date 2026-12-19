"""Run the separate A0 binary with source timers and task-level /proc samples."""

import csv
import json
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_cpu import BENCHMARK, ROOT, capture_metadata, digest, run_trial, save_json


MATRIX = {
    "chr22-1536": {"graph": "chr22_graph", "reads": "chr22_reads_1536", "repetitions": 1,
                   "configurations": [["all", 20, "0-19"]]},
    "full-339": {"graph": "full_graph", "reads": "pilot_reads", "repetitions": 1,
                 "configurations": [["all", 20, "0-19"]]},
}
INTERVAL_S = 0.2
TASK_COLUMNS = ("elapsed_s", "phase", "tid", "start_clock_ticks", "cpu_clock_ticks", "last_cpu",
                "voluntary_switches", "involuntary_switches")


class TaskSampler:
    def __init__(self, output):
        self.writer = csv.writer(output)
        self.writer.writerow(TASK_COLUMNS)
        self.start = time.monotonic()
        self.next_sample = self.start

    def __call__(self, pid, phase):
        now = time.monotonic()
        if now < self.next_sample:
            return
        self.next_sample = now + INTERVAL_S
        tasks = Path(f"/proc/{pid}/task")
        try:
            names = list(tasks.iterdir())
        except FileNotFoundError:
            return
        for task in names:
            try:
                stat = (task / "stat").read_text().rsplit(")", 1)[1].split()
                status = (task / "status").read_text().splitlines()
            except (FileNotFoundError, ProcessLookupError):
                continue
            switches = {key: int(value) for key, _, value in (line.partition(":") for line in status)
                        if key in {"voluntary_ctxt_switches", "nonvoluntary_ctxt_switches"}}
            self.writer.writerow((now - self.start, phase, task.name, stat[19], int(stat[11]) + int(stat[12]),
                                  stat[36], switches.get("voluntary_ctxt_switches"), switches.get("nonvoluntary_ctxt_switches")))


def calibration(output, profile_binary, inputs):
    specification = MATRIX["chr22-1536"]
    configuration = specification["configurations"][0]
    archived_binary = BENCHMARK / "runs/cpu-baseline/GraphAligner.cpu"
    for name, binary in (("archive", archived_binary), ("timers-only", profile_binary)):
        folder = output / "calibration" / name
        directory = folder / "chr22-1536-all-t20-r01"
        directory.mkdir(parents=True, exist_ok=True)
        env = {**os.environ, "GRAPHALIGNER_A0_TSV": str(directory / "profile.tsv")}
        run_trial(folder, binary, inputs, "chr22-1536", specification, 1, configuration, env=env)


def main():
    output = BENCHMARK / "runs/cpu-profile-a0"
    binary = output / "GraphAligner.a0"
    prefix = ROOT / ".graphaligner-build-env"
    inputs = json.loads((BENCHMARK / "inputs/manifest.json").read_text())
    metadata = capture_metadata(binary, inputs, MATRIX, prefix)
    metadata["task_sample_s"] = INTERVAL_S
    metadata["clock_ticks_per_s"] = os.sysconf("SC_CLK_TCK")
    save_json(output / "environment.json", metadata)
    for label, specification in MATRIX.items():
        for kind in ("graph", "reads"):
            source = inputs[specification[kind]]
            if digest(ROOT / source["file"]) != source["sha256"]:
                raise ValueError(f"Unexpected hash for {source['file']}")
        directory = output / f"{label}-all-t20-r01"
        directory.mkdir(exist_ok=True)
        if (directory / "metrics.json").exists():
            continue
        env = {**os.environ, "GRAPHALIGNER_A0_TSV": str(directory / "profile.tsv")}
        with (directory / "tasks.csv").open("w", newline="") as stream:
            run_trial(output, binary, inputs, label, specification, 1, specification["configurations"][0],
                      observer=TaskSampler(stream), env=env)
    calibration(output, binary, inputs)


if __name__ == "__main__":
    main()
