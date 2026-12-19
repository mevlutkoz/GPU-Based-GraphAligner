"""Validate published CPU timing rows against their trial JSON, GAF and plan."""

from collections import Counter
import csv
from functools import lru_cache
import gzip
import hashlib
import json
import math
from pathlib import Path
import re
from statistics import median
import sys

from prepare_inputs import BENCHMARK, ROOT, digest, fasta_records
from run_cpu import PHASES


CIGAR = re.compile(rb"(\d+)([MIDNSHP=X])")


@lru_cache(maxsize=None)
def read_lengths(path):
    with gzip.open(path, "rb") as stream:
        return {name.split()[0]: len(seq) for name, seq in fasta_records(stream)}


@lru_cache(maxsize=None)
def checked_input(path, expected):
    if digest(path) != expected:
        raise ValueError(f"SHA-256 mismatch for {path}")
    return path


def gaf(path, reads):
    rows = path.read_bytes().splitlines()
    core = []
    observed = set()
    for row in rows:
        fields = row.split(b"\t")
        name, length, start, end, strand, _, target_len, target_start, target_end = fields[:9]
        length, start, end, target_len, target_start, target_end = map(
            int, (length, start, end, target_len, target_start, target_end))
        if reads.get(name) != length or not 0 <= start < end <= length or strand not in (b"+", b"-"):
            raise ValueError(f"Invalid query interval in {path}")
        if not 0 <= target_start < target_end <= target_len:
            raise ValueError(f"Invalid target interval in {path}")
        cigar = next((field for field in fields[12:] if field.startswith(b"cg:Z:")), b"")
        if not cigar:
            raise ValueError(f"Missing CIGAR in {path}")
        ops = list(CIGAR.finditer(cigar[5:]))
        if b"".join(m[0] for m in ops) != cigar[5:]:
            raise ValueError(f"Invalid CIGAR in {path}")
        query = sum(int(m[1]) for m in ops if m[2] in (b"M", b"I", b"=", b"X"))
        target = sum(int(m[1]) for m in ops if m[2] in (b"M", b"D", b"N", b"=", b"X"))
        if (query, target) != (end - start, target_end - target_start):
            raise ValueError(f"CIGAR span differs from interval in {path}")
        observed.add(name)
        core.append(b"\t".join([*fields[:11], cigar]))
    return {
        "gaf_records": len(rows), "aligned_reads": len(observed),
        "sorted_gaf_sha256": hashlib.sha256(b"\n".join(sorted(rows))).hexdigest(),
        "sorted_path_cigar_sha256": hashlib.sha256(b"\n".join(sorted(core))).hexdigest(),
    }


def assert_equal(expected, actual, context):
    equal = math.isclose(float(expected), float(actual), rel_tol=1e-11) if isinstance(expected, (int, float)) else expected == actual
    if not equal:
        raise ValueError(f"{context}: {expected!r} differs from {actual!r}")


def audit(folder):
    env = json.loads((folder / "environment.json").read_text())
    binary = checked_input(Path(env["binary"]), env["binary_sha256"])
    inputs = env["inputs"]
    matrix = env["matrix"]
    expected = {(label, placement, workers, cpus, rep)
                for label, job in matrix.items() for placement, workers, cpus in job["configurations"]
                for rep in range(1, job["repetitions"] + 1)}
    with (folder / "trials.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    seen = Counter()
    groups = {}
    for row in rows:
        label, placement, workers, cpus, rep = key = (
            row["workload"], row["placement"], int(row["workers"]), row["cpus"], int(row["repetition"]))
        seen[key] += 1
        directory = folder / f"{label}-{placement}-t{workers:02d}-r{rep:02d}"
        result = json.loads((directory / "metrics.json").read_text())
        job = matrix[label]
        for kind in ("graph", "reads"):
            entry = inputs[job[kind]]
            checked_input(ROOT / entry["file"], entry["sha256"])
            assert_equal(entry["sha256"], result[f"{kind}_sha256"], (key, kind))
        reads = read_lengths(ROOT / inputs[job["reads"]]["file"])
        assert_equal(len(reads), result["reads"], (key, "reads"))
        assert_equal(sum(reads.values()), result["bases"], (key, "bases"))
        command = result.pop("command")
        assert_equal(["taskset", "--cpu-list", cpus, str(binary), "-g", str(ROOT / inputs[job["graph"]]["file"]),
                      "-f", str(ROOT / inputs[job["reads"]]["file"]), "-a", str(directory / "alignment.gaf"),
                      "-x", "vg", "-t", str(workers)], command, (key, "command"))
        phases = result.pop("phases")
        if set(phases) != set(PHASES) or not 0 < sum(p["wall_s"] for p in phases.values()) <= result["wall_s"]:
            raise ValueError(f"Invalid phase totals for {key}")
        for name, phase in phases.items():
            result.update({f"{name}_{field}": value for field, value in phase.items()})
        for name, value in result.items():
            assert_equal(value, row[name], (key, name))
        for name, value in gaf(directory / "alignment.gaf", reads).items():
            assert_equal(value, result[name], (key, name))
        log = (directory / "graphaligner.log").read_text()
        markers = ("Load graph from", "Build alignment graph", "Build minimizer seeder from the graph", "\nAlign\n", "Alignment finished")
        order = [log.index(marker) for marker in markers]
        if order != sorted(order):
            raise ValueError(f"Unexpected phase order for {key}")
        groups.setdefault((label, workers, placement), []).append(result)
    if set(seen) != expected or any(n != 1 for n in seen.values()):
        raise ValueError(f"Unexpected or missing trial keys in {folder}")
    if len(list(folder.glob("*/metrics.json"))) != len(rows):
        raise ValueError(f"JSON and CSV trial counts differ in {folder}")
    if (folder / "summary.csv").exists():
        check_summary(folder / "summary.csv", groups)
    print(f"{folder.name}: {len(rows)} distinct trials, {len(groups)} conditions, {env['kernel']}; CSV, JSON, GAF and phase markers match")


def check_summary(path, groups):
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    seen = set()
    for row in rows:
        label, workers, placement = key = row["workload"], int(row["workers"]), row["cpu_placement"]
        if key in seen:
            raise ValueError(f"Repeated summary row in {path}: {key}")
        seen.add(key)
        group = groups[key]
        walls = [trial["wall_s"] for trial in group]
        baseline = groups[min(k for k in groups if k[0] == label)]
        reference_s = median(t["wall_s"] for t in baseline)
        expected = {"repetitions": len(group), "wall_median_s": median(walls), "wall_min_s": min(walls),
                    "wall_max_s": max(walls), "wall_speedup": reference_s / median(walls),
                    "distinct_gaf_hashes": len({t["sorted_gaf_sha256"] for t in group}),
                    "peak_rss_max_gib": max(t["peak_rss_kib"] for t in group) / (1024 ** 2)}
        for phase in PHASES:
            expected[f"{phase}_wall_median_s"] = median(t[f"{phase}_wall_s"] for t in group)
        for name, value in expected.items():
            assert_equal(value, row[name], (key, name))
    if seen != set(groups):
        raise ValueError(f"Missing summary conditions in {path}")


if __name__ == "__main__":
    for series in sys.argv[1:] or ("cpu-baseline", "cpu-postreboot", "cpu-full-postreboot"):
        audit(BENCHMARK / "runs" / series)
