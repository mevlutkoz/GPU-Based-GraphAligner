"""Prepare the regional GraphAligner workloads from the local HPRC and IGSR data."""

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import subprocess


ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmark"
SAMPLE = ROOT / "data" / "HG00096"
GRAPH = ROOT / "hprc-v2.0-mc-chm13.sv.gfa.gz"
CRAM = SAMPLE / "HG00096.t2t.cram"
REGION = "chr22:18000001-24000000"
REFERENCE_MD5 = "0068189b6b7c95e860cce0815662293f"
SAMPLE_SIZES = (384, 1536)
SAMPLE_SALT = b"HG00096-graphaligner-benchmark-v1\0"


def digest(path, algorithm="sha256"):
    result = hashlib.new(algorithm)  # hashlib.file_digest needs Python 3.11
    with path.open("rb") as stream:
        while block := stream.read(1 << 20):
            result.update(block)
    return result.hexdigest()


def link_endpoints(line):
    fields = line.split(b"\t", 5)
    return fields[1], fields[3]


def chromosome_nodes():
    reference = set()
    alternative_parent = {}
    chromosome = b"SN:Z:CHM13#0#chr22"
    anchors = set()
    in_links = False

    def group(node):
        while alternative_parent[node] != node:
            alternative_parent[node] = alternative_parent[alternative_parent[node]]
            node = alternative_parent[node]
        return node

    with gzip.open(GRAPH, "rb") as source:
        for line in source:
            if line.startswith(b"S\t"):
                if in_links:
                    raise ValueError("Expected all segments before links in the HPRC graph")
                _, name, _, tags = line.rstrip(b"\n").split(b"\t", 3)
                tags = tags.split(b"\t")
                if b"SR:i:0" in tags:
                    if chromosome in tags:
                        reference.add(name)
                else:
                    alternative_parent[name] = name
            elif line.startswith(b"L\t"):
                in_links = True
                left, right = link_endpoints(line)
                if left in alternative_parent and right in alternative_parent:
                    alternative_parent[group(left)] = group(right)
                elif left in reference and right in alternative_parent:
                    anchors.add(right)
                elif right in reference and left in alternative_parent:
                    anchors.add(left)

    selected_groups = {group(node) for node in anchors}
    alternatives = {node for node in alternative_parent if group(node) in selected_groups}
    if not reference or not alternatives:
        raise ValueError("Expected both CHM13 chr22 reference nodes and alternative nodes")
    return reference | alternatives, len(reference)


def write_graph(path):
    selected, reference_count = chromosome_nodes()
    segments = links = bases = 0
    temporary = path.with_suffix(".part")
    with gzip.open(GRAPH, "rb") as source, temporary.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=3) as output:
            for line in source:
                if line.startswith(b"S\t"):
                    _, node, sequence, _ = line.split(b"\t", 3)
                    if node in selected:
                        output.write(line)
                        segments += 1
                        bases += len(sequence)
                elif line.startswith(b"L\t"):
                    left, right = link_endpoints(line)
                    if left in selected and right in selected:
                        output.write(line)
                        links += 1
    if segments != len(selected) or not links:
        raise ValueError("Unexpected chr22 graph size")
    temporary.replace(path)
    return {
        "file": str(path.relative_to(ROOT)),
        "sha256": digest(path),
        "nodes": segments,
        "reference_nodes": reference_count,
        "links": links,
        "sequence_bases": bases,
    }


def fasta_records(stream):
    name = None
    sequence = []
    for line in stream:
        if line.startswith(b">"):
            if name is not None:
                yield name, b"".join(sequence)
            name = line[1:].strip()
            sequence = []
        else:
            sequence.append(line.strip())
    if name is not None:
        yield name, b"".join(sequence)


def select_reads(samtools):
    if digest(SAMPLE / REFERENCE_MD5, "md5") != REFERENCE_MD5:
        raise ValueError("The chr22 reference does not match the CRAM reference MD5")
    env = {**os.environ, "REF_PATH": str(SAMPLE / "%s"), "REF_CACHE": str(SAMPLE / "%s")}
    view = [samtools, "view", "-u", "-F", "2308", str(CRAM), REGION]
    fasta = [samtools, "fasta", "-n", "-"]
    with subprocess.Popen(view, stdout=subprocess.PIPE, env=env) as source:
        with subprocess.Popen(fasta, stdin=source.stdout, stdout=subprocess.PIPE) as converter:
            source.stdout.close()
            reads = list(fasta_records(converter.stdout))
            converter_exit = converter.wait()
            if source.wait() or converter_exit:
                raise RuntimeError("samtools could not extract the benchmark reads")
    if len(reads) < max(SAMPLE_SIZES):
        raise ValueError("The selected interval has too few reads")
    if len({name.split()[0] for name, _ in reads}) != len(reads):
        raise ValueError("Expected unique read IDs in the primary CRAM records")
    reads.sort(key=lambda record: (hashlib.sha256(SAMPLE_SALT + record[0]).digest(), record[0]))
    return reads


def write_reads(path, reads):
    temporary = path.with_suffix(".part")
    with temporary.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=3) as output:
            for name, sequence in reads:
                output.write(b">" + name + b"\n" + sequence + b"\n")
    temporary.replace(path)
    return {
        "file": str(path.relative_to(ROOT)),
        "sha256": digest(path),
        "reads": len(reads),
        "bases": sum(len(sequence) for _, sequence in reads),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samtools", default="samtools")
    args = parser.parse_args()
    inputs = BENCHMARK / "inputs"
    inputs.mkdir(exist_ok=True)
    manifest = {"chr22_graph": write_graph(inputs / "hprc-chm13-chr22.gfa.gz")}
    print(f"Prepared chr22 graph ({manifest['chr22_graph']['nodes']} segments).", flush=True)
    reads = select_reads(args.samtools)
    manifest["read_selection"] = {
        "sample": "HG00096",
        "interval": REGION,
        "exclude_sam_flags": 2308,
        "candidate_reads": len(reads),
        "reference_md5": REFERENCE_MD5,
        "ranking": "ascending sha256 of salt + read name",
        "salt_hex": SAMPLE_SALT.hex(),
        "samtools_version": subprocess.check_output([args.samtools, "--version"], text=True).splitlines()[0],
    }
    for count in SAMPLE_SIZES:
        manifest[f"chr22_reads_{count}"] = write_reads(inputs / f"HG00096-chr22-{count}.fa.gz", reads[:count])
    pilot = SAMPLE / "HG00096.chr22-20000001-20100000.fa.gz"
    with gzip.open(pilot, "rb") as source:
        pilot_lengths = [len(sequence) for _, sequence in fasta_records(source)]
    manifest["full_graph"] = {"file": str(GRAPH.relative_to(ROOT)), "sha256": digest(GRAPH)}
    manifest["pilot_reads"] = {
        "file": str(pilot.relative_to(ROOT)),
        "sha256": digest(pilot),
        "reads": len(pilot_lengths),
        "bases": sum(pilot_lengths),
    }
    (inputs / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Prepared read sets from {len(reads)} primary chr22 reads.", flush=True)


if __name__ == "__main__":
    main()
