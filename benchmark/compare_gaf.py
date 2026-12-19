"""Compare GraphAligner GAF records and identify sequence-equivalent path differences."""

import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import re


PATH_TOKEN = re.compile(rb"([<>])([^<>]+)")
COMPLEMENT = bytes.maketrans(b"ACGTRYMKWSBDHVN", b"TGCAYRKMWSVHDBN")
ORIENTATION = {b"+": b">", b"-": b"<"}
REVERSE = {b">": b"<", b"<": b">"}


def gaf_rows(path):
    with path.open("rb") as stream:
        rows = Counter(tuple(line.rstrip(b"\n").split(b"\t")) for line in stream)
    if any(len(row) < 12 for row in rows):
        raise ValueError(f"Missing required GAF columns in {path}")
    return rows


def path_segments(row):
    tokens = PATH_TOKEN.findall(row[5])
    if not tokens or b"".join(orientation + node for orientation, node in tokens) != row[5]:
        raise ValueError(f"Unsupported GraphAligner path field: {row[5]!r}")
    return tokens


def gfa_sequences(path, names):
    opener = gzip.open if path.suffix == ".gz" else open
    sequences = {}
    with opener(path, "rb") as stream:
        for line in stream:
            if not line.startswith(b"S\t"):
                continue
            _, name, sequence, *_ = line.rstrip(b"\n").split(b"\t", 3)
            if name in names:
                sequences[name] = sequence.upper()
                if len(sequences) == len(names):
                    return sequences
    raise ValueError(f"At least one GAF path node is missing from {path}")


def sequence_signatures(rows, sequences):
    counts = Counter()
    for row, count in rows.items():
        parts = []
        for orientation, node in path_segments(row):
            sequence = sequences[node]
            parts.append(sequence if orientation == b">" else sequence.translate(COMPLEMENT)[::-1])
        target = b"".join(parts)
        length, start, end = map(int, row[6:9])
        if length != len(target) or not 0 <= start < end <= length:
            raise ValueError("Expected an in-bounds path in a zero-overlap GFA")
        signature = (*row[:5], *row[9:], target[start:end])
        counts[signature] += count
    return counts


def validate_graph_paths(path, rows):
    paths = {row[5]: path_segments(row) for row in rows}
    names = {node for parts in paths.values() for _, node in parts}
    missing = {edge for parts in paths.values() for edge in zip(parts, parts[1:])}
    lengths = {}
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rb") as stream:
        for line in stream:
            if line.startswith(b"S\t"):
                _, name, sequence, *_ = line.rstrip(b"\n").split(b"\t", 3)
                if name in names and sequence != b"*":
                    lengths[name] = len(sequence)
            elif line.startswith(b"L\t"):
                _, left, left_sign, right, right_sign, overlap, *_ = line.rstrip(b"\n").split(b"\t")
                if overlap == b"0M" and left in names and right in names:
                    first, second = ORIENTATION[left_sign], ORIENTATION[right_sign]
                    missing.discard(((first, left), (second, right)))
                    missing.discard(((REVERSE[second], right), (REVERSE[first], left)))
            if not missing and len(lengths) == len(names):
                break
    if missing or len(lengths) != len(names):
        raise ValueError(f"GAF uses {len(missing)} missing or nonzero-overlap directed edges and {len(names - lengths.keys())} missing segments")
    path_lengths = {text: sum(lengths[node] for _, node in parts) for text, parts in paths.items()}
    for row in rows:
        length, start, end = map(int, row[6:9])
        if length != path_lengths[row[5]] or not 0 <= start < end <= length:
            raise ValueError(f"GAF has invalid target coordinates for {row[0]!r}")
    return len(paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--graph", type=Path, help="Zero-overlap GFA for interpreting changed target paths")
    parser.add_argument("--check-paths", action="store_true", help="Check directed GFA links and target coordinates in all paths")
    parser.add_argument("--require-exact", action="store_true", help="Return a nonzero exit status if any complete record differs")
    args = parser.parse_args()
    if args.check_paths and not args.graph:
        parser.error("--check-paths requires --graph")
    reference = gaf_rows(args.reference)
    candidate = gaf_rows(args.candidate)
    removed = reference - candidate
    added = candidate - reference
    comparison = {
        "reference_rows": reference.total(),
        "candidate_rows": candidate.total(),
        "exact_common_rows": (reference & candidate).total(),
        "reference_only_rows": removed.total(),
        "candidate_only_rows": added.total(),
        "affected_read_ids": len({row[0] for rows in (removed, added) for row in rows}),
    }
    if args.graph:
        names = {node for rows in (removed, added) for row in rows for _, node in path_segments(row)}
        sequences = gfa_sequences(args.graph, names) if names else {}
        comparison["sequence_equivalent_changed_rows"] = (
            sequence_signatures(removed, sequences) & sequence_signatures(added, sequences)
        ).total()
        if args.check_paths:
            comparison["validated_oriented_paths"] = validate_graph_paths(args.graph, reference | candidate)
    print(json.dumps(comparison, indent=2))
    if args.require_exact and (removed or added):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
