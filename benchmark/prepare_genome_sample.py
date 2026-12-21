#!/usr/bin/env python3
"""Genome-wide random read sample from HG00096 (all chromosomes), same selection rule as prepare_inputs.py.

Rule (identical to the chr22 inputs except that there is no region): primary mapped records (exclude SAM flags 2308 =
unmapped | secondary | supplementary), ranked by ascending sha256(SAMPLE_SALT + read name), first N taken.
Pass 1 reads only QNAME/FLAG/RNAME (no reference needed). Pass 2 decodes sequences; the CRAM reference contigs are
looked up by MD5 in local files only: the chr22 copy in data/HG00096 and data/HG00096/ref-cache. The cache was filled on
21 Dec 2026 from CHM13 v2.0 (s3 human-pangenomics analysis_set chm13v2.0.fa.gz; 23 contigs match the CRAM @SQ M5) and,
for chrY (PARs N-masked) and chrM (rCRS), from the EBI CRAM registry by MD5; see data/HG00096/ref-download/. Every contig
is checked against its MD5 and length (@SQ M5/LN) before the sample is written.
Writes benchmark/inputs/HG00096-genome-<N>.fa.gz and benchmark/inputs/genome_sample_manifest.json (manifest.json is
not modified).
"""
import argparse, gzip, hashlib, json, os, subprocess, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = ROOT / "benchmark"
SAMPLE = ROOT / "data" / "HG00096"
CRAM = SAMPLE / "HG00096.t2t.cram"
CACHE = SAMPLE / "ref-cache"
SAMPLE_SALT = b"HG00096-graphaligner-benchmark-v1\0"   # same salt as prepare_inputs.py
EBI = "http://www.ebi.ac.uk/ena/cram/md5/%s"


def md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 24), b""):
            h.update(block)
    return h.hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 24), b""):
            h.update(block)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--samtools", default="/home/ubuntu/miniconda3/envs/somatic/bin/samtools")
    ap.add_argument("--reads", type=int, required=True)
    ap.add_argument("--threads", type=int, default=8)
    a = ap.parse_args()
    st = a.samtools
    header = subprocess.check_output([st, "view", "-H", str(CRAM)], text=True)
    contigs = {}
    for line in header.splitlines():
        if line.startswith("@SQ"):
            f = dict(x.split(":", 1) for x in line.split("\t")[1:])
            contigs[f["SN"]] = {"length": int(f["LN"]), "md5": f["M5"]}

    # pass 1: names only
    cmd = [st, "view", "--input-fmt-option", "required_fields=0x7", "-F", "2308", str(CRAM)]
    keys, chrom_all, seen = [], Counter(), set()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
        for line in p.stdout:
            name, _flag, chrom = line.split(b"\t", 3)[:3]
            if name in seen:
                raise ValueError(f"duplicate primary read name {name!r}")
            seen.add(name)
            chrom_all[chrom.decode()] += 1
            keys.append((hashlib.sha256(SAMPLE_SALT + name).digest(), name, chrom.decode()))
        if p.wait():
            raise RuntimeError("pass 1 samtools failed")
    del seen
    keys.sort()
    chosen = keys[:a.reads]
    rank = {name: i for i, (_, name, _) in enumerate(chosen)}
    chosen_chrom = {name: chrom for _, name, chrom in chosen}
    print(f"pass1 candidates={len(keys)} chosen={len(chosen)}", flush=True)
    del keys

    # pass 2: sequences (needs every reference contig)
    CACHE.mkdir(exist_ok=True)
    env = {**os.environ, "REF_PATH": f"{SAMPLE}/%s:{CACHE}/%s", "REF_CACHE": f"{CACHE}/%s"}   # local only, no network
    view = [st, "view", "-u", "-@", str(a.threads), "-F", "2308", str(CRAM)]
    fasta = [st, "fasta", "-n", "-"]
    seqs = {}
    with subprocess.Popen(view, stdout=subprocess.PIPE, env=env) as src:
        with subprocess.Popen(fasta, stdin=src.stdout, stdout=subprocess.PIPE) as conv:
            src.stdout.close()
            name, buf = None, []
            def flush():
                if name is not None and name in rank:
                    seqs[name] = b"".join(buf)
            for line in conv.stdout:
                if line.startswith(b">"):
                    flush()
                    name, buf = line[1:].strip().split()[0], []
                else:
                    buf.append(line.strip())
            flush()
            if conv.wait() or src.wait():
                raise RuntimeError("pass 2 samtools failed")
    missing = [n for n in rank if n not in seqs]
    if missing:
        raise RuntimeError(f"{len(missing)} chosen reads not decoded, e.g. {missing[:3]}")

    # reference check: every contig file used must match its MD5
    refcheck = {}
    for sn, c in contigs.items():
        path = SAMPLE / c["md5"] if (SAMPLE / c["md5"]).exists() else CACHE / c["md5"]
        if not path.exists():
            refcheck[sn] = "not fetched"
            continue
        got = md5_file(path)
        refcheck[sn] = "ok" if got == c["md5"] and path.stat().st_size == c["length"] else f"MISMATCH md5={got} size={path.stat().st_size}"
    bad = {k: v for k, v in refcheck.items() if v != "ok"}
    if bad:
        raise RuntimeError(f"reference check failed: {bad}")

    out = BENCHMARK / "inputs" / f"HG00096-genome-{a.reads}.fa.gz"
    tmp = out.with_suffix(".part")
    order = sorted(rank, key=rank.get)
    with tmp.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=3) as g:
            for n in order:
                g.write(b">" + n + b"\n" + seqs[n] + b"\n")
    tmp.replace(out)
    lengths = [len(seqs[n]) for n in order]
    per_chrom = Counter(chosen_chrom[n] for n in order)
    man = {
        "sample": "HG00096", "cram": str(CRAM.relative_to(ROOT)), "cram_sha256": None,
        "exclude_sam_flags": 2308, "ranking": "ascending sha256 of salt + read name (same salt as manifest.json)",
        "salt_hex": SAMPLE_SALT.hex(), "candidate_reads": sum(chrom_all.values()),
        "candidate_reads_per_chrom": dict(chrom_all),
        "file": str(out.relative_to(ROOT)), "sha256": sha256_file(out), "reads": len(order), "bases": sum(lengths),
        "read_length": {"min": min(lengths), "median": sorted(lengths)[len(lengths) // 2], "max": max(lengths),
                        "mean": round(sum(lengths) / len(lengths), 1)},
        "reads_per_chrom": dict(per_chrom),
        "bases_per_chrom": {c: sum(len(seqs[n]) for n in order if chosen_chrom[n] == c) for c in per_chrom},
        "reference_check": refcheck, "reference_source": "local only: data/HG00096 chr22 copy + data/HG00096/ref-cache (CHM13 v2.0 analysis_set for 23 contigs, EBI CRAM registry for chrY masked-PAR and chrM rCRS; MD5 verified)",
        "samtools_version": subprocess.check_output([st, "--version"], text=True).splitlines()[0],
    }
    man["cram_sha256"] = sha256_file(CRAM)
    mp = BENCHMARK / "inputs" / "genome_sample_manifest.json"
    allm = json.loads(mp.read_text()) if mp.exists() else {}
    allm[f"genome_reads_{a.reads}"] = man
    mp.write_text(json.dumps(allm, indent=2) + "\n")
    print(json.dumps({k: man[k] for k in ("reads", "bases", "read_length", "sha256")}), flush=True)


if __name__ == "__main__":
    main()
