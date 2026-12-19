"""Run W05 with known paths, a reverse read and an equally scoring alternative."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
from random import Random
import re
import subprocess

from compare_gaf import gaf_rows, validate_graph_paths


ROOT = Path(__file__).resolve().parents[1]
COMPLEMENT = str.maketrans("ACGT", "TGCA")
PATH = re.compile(r"([<>])(\d+)")


def fixture(directory):
    random = Random(53005)
    nodes = {i: "".join(random.choices("ACGT", k=length))
             for i, length in ((1, 704), (2, 320), (3, 320), (4, 704), (5, 640))}
    nodes[6] = nodes[5]
    edges = {(1, 2), (1, 3), (2, 4), (3, 4), (4, 5), (4, 6)}
    cases = {"forward": (">1>2>4",), "alternative": (">1>3>4",), "reverse": ("<4<2<1",),
             "equal_score": (">4>5", ">4>6")}
    graph = directory / "w05.gfa"
    graph.write_text("H\tVN:Z:1.0\n" + "".join(f"S\t{i}\t{bases}\n" for i, bases in nodes.items()) +
                     "".join(f"L\t{i}\t+\t{j}\t+\t0M\n" for i, j in sorted(edges)))
    reads = {name: "".join(nodes[int(node)] if orientation == ">" else nodes[int(node)].translate(COMPLEMENT)[::-1]
                           for orientation, node in PATH.findall(paths[0])) for name, paths in cases.items()}
    fasta = directory / "w05.fa"
    fasta.write_text("".join(f">{name}\n{bases}\n" for name, bases in reads.items()))
    return graph, fasta, cases, reads


def validate(gaf, cases, reads):
    valid = defaultdict(set)
    for line in gaf.read_text().splitlines():
        name, length, start, end, strand, path, path_length, path_start, path_end, matches, block, mapq, *tags = line.split("\t")
        if strand == "-":
            parts = PATH.findall(path)
            path = "".join(("<" if sign == ">" else ">") + node for sign, node in reversed(parts))
        expected = len(reads[name])
        exact = (int(length), int(start), int(end), int(path_end) - int(path_start), int(matches), int(block)) == (
            expected, 0, expected, expected, expected, expected)
        if exact and "NM:i:0" in tags and any(tag in (f"cg:Z:{expected}=", f"cg:Z:{expected}M") for tag in tags):
            if path not in cases[name]:
                raise ValueError(f"Unexpected full-length exact path for {name}: {path}")
            valid[name].add(path)
    for case in cases:
        if not valid[case]:
            raise ValueError(f"No full-length exact alignment for {case}")
    return {case: sorted(paths) for case, paths in sorted(valid.items())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, default=ROOT / "benchmark/runs/cpu-baseline/GraphAligner.cpu")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    graph, fasta, cases, reads = fixture(directory)
    gaf = directory / "alignment.gaf"
    command = [str(args.binary.resolve(strict=True)), "-g", str(graph), "-f", str(fasta), "-a", str(gaf), "-x", "vg", "-t", "2"]
    with (directory / "graphaligner.log").open("w") as log:
        subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
    validated_paths = validate_graph_paths(graph, gaf_rows(gaf))
    result = {"command": command, "fixture_seed": 53005, "inputs_sha256": {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (graph, fasta)},
        "expected_paths": cases, "validated_oriented_paths": validated_paths, "observed_exact_paths": validate(gaf, cases, reads)}
    (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["observed_exact_paths"], sort_keys=True))


if __name__ == "__main__":
    main()
