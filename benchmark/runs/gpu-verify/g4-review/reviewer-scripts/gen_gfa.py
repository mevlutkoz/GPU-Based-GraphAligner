#!/usr/bin/env python3
"""Adversarial GFA generator for reviewing GaGraphBuild (independent reviewer script).

usage: gen_gfa.py SEED OUTDIR [--numeric-names] [--nodes N]
Writes OUTDIR/graph.gfa, OUTDIR/reads.fa, OUTDIR/stats.txt
"""
import random
import sys
from pathlib import Path

IUPAC = "YRWSKMDVHBN"
ACGT = "ACGT"
BOUNDARY = [1, 2, 15, 16, 30, 31, 32, 33, 46, 47, 61, 62, 63, 64, 65, 93, 94, 95, 96, 124, 127, 128, 129, 155, 192, 193, 256, 257]


def rand_base(rng, lower_p):
    c = rng.choice(ACGT)
    return c.lower() if rng.random() < lower_p else c


def amb(rng, lower_p):
    c = rng.choice(IUPAC)
    return c.lower() if rng.random() < lower_p else c


def make_seq(rng, length, kind):
    lower_p = rng.choice([0.0, 0.0, 0.3, 1.0])
    s = [rand_base(rng, lower_p) for _ in range(length)]
    if kind == "clean":
        return "".join(s)
    if kind == "sparse":  # a few isolated IUPAC letters at random places
        for _ in range(rng.randint(1, 4)):
            s[rng.randrange(length)] = amb(rng, lower_p)
    elif kind == "boundary":  # ambiguous region that starts/ends exactly at 64-bp chunk boundaries (from 0)
        a = 64 * rng.randint(0, max(0, (length - 1) // 64))
        b = min(length, a + 64 * rng.randint(1, 3))
        for i in range(a, b):
            s[i] = amb(rng, lower_p) if rng.random() < 0.5 else ("N" if rng.random() < 0.5 else "n")
        # make sure at least one ambiguous char per affected chunk
        for c in range(a, b, 64):
            s[c] = "N"
    elif kind == "nrun":  # long N run at random place
        a = rng.randrange(length)
        b = min(length, a + rng.randint(1, 300))
        for i in range(a, b):
            s[i] = "N" if rng.random() < 0.8 else "n"
    elif kind == "alternate":  # ambiguous chars in every other 64-chunk, and mid-chunk single chars
        for c in range(0, length, 64):
            if (c // 64) % 2 == rng.randint(0, 1):
                s[min(length - 1, c + rng.randrange(64))] = amb(rng, lower_p)
    elif kind == "dense":  # many IUPAC everywhere, including W and S (complement quirk)
        for i in range(length):
            if rng.random() < 0.3:
                s[i] = rng.choice("WSws" + IUPAC)
    elif kind == "edgechar":  # ambiguous exactly at the first and/or last base
        if rng.random() < 0.7:
            s[0] = amb(rng, lower_p)
        if rng.random() < 0.7:
            s[-1] = amb(rng, lower_p)
    elif kind == "blockedge":  # IUPAC exactly at DNAString block boundaries (positions 14/15/30/31/...)
        for p in (14, 15, 29, 30, 31, 45, 46, 61, 62, 63, 64):
            if p < length and rng.random() < 0.4:
                s[p] = amb(rng, lower_p)
    return "".join(s)


def main():
    seed = int(sys.argv[1])
    out = Path(sys.argv[2])
    numeric = "--numeric-names" in sys.argv
    nodes = 400
    if "--nodes" in sys.argv:
        nodes = int(sys.argv[sys.argv.index("--nodes") + 1])
    rng = random.Random(seed)
    out.mkdir(parents=True, exist_ok=True)
    kinds = ["clean", "clean", "sparse", "boundary", "nrun", "alternate", "dense", "edgechar", "blockedge"]
    seqs = []
    names = []
    for i in range(nodes):
        r = rng.random()
        if r < 0.35:
            length = rng.choice(BOUNDARY)
        elif r < 0.9:
            length = rng.randint(1, 400)
        else:
            length = rng.randint(401, 3000)
        kind = rng.choice(kinds)
        seqs.append(make_seq(rng, length, kind))
        if numeric:
            names.append(str(i + 1))
        else:
            names.append(rng.choice([str(i + 1), "n%d" % i, "0%d" % i, "s%d_x" % i]))
    edges = []
    # edges: random pairs, random orientations, overlaps 0 or in [1, min(len)-1], with deliberate duplicates
    for _ in range(nodes * 3):
        a = rng.randrange(nodes)
        b = rng.randrange(nodes)
        la, lb = len(seqs[a]), len(seqs[b])
        m = min(la, lb)
        if m <= 1 or rng.random() < 0.3:
            ov = 0
        else:
            choice = rng.random()
            if choice < 0.25:
                ov = m - 1  # breakpoint at last base
            elif choice < 0.45:
                ov = min(m - 1, rng.choice([1, 31, 32, 63, 64, 65, 128]))
            else:
                ov = rng.randint(1, m - 1)
        oa = rng.choice("+-")
        ob = rng.choice("+-")
        edges.append((a, oa, b, ob, ov))
        if rng.random() < 0.15:  # duplicate line
            edges.append((a, oa, b, ob, ov))
        if rng.random() < 0.15 and m > 2:  # same target, same overlap from another source -> duplicate breakpoint
            c = rng.randrange(nodes)
            if len(seqs[c]) > ov:
                edges.append((c, rng.choice("+-"), b, ob, ov))
    with open(out / "graph.gfa", "w") as f:
        f.write("H\tVN:Z:1.0\n")
        for n, s in zip(names, seqs):
            f.write("S\t%s\t%s\n" % (n, s))
        for a, oa, b, ob, ov in edges:
            f.write("L\t%s\t%s\t%s\t%s\t%dM\n" % (names[a], oa, names[b], ob, ov))
    # reads: random substrings of long-ish nodes, IUPAC replaced by A
    with open(out / "reads.fa", "w") as f:
        k = 0
        for i in rng.sample(range(nodes), min(nodes, 40)):
            s = seqs[i].upper()
            s = "".join(c if c in ACGT else "A" for c in s)
            if len(s) < 60:
                continue
            a = rng.randrange(0, len(s) - 50)
            f.write(">r%d\n%s\n" % (k, s[a:]))
            k += 1
        if k == 0:
            f.write(">r0\n%s\n" % "".join(rng.choice(ACGT) for _ in range(200)))
    amb_nodes = sum(1 for s in seqs if any(c.upper() not in ACGT for c in s))
    with open(out / "stats.txt", "w") as f:
        f.write("seed=%d nodes=%d edges=%d ambiguous_nodes=%d total_bp=%d numeric=%s\n" % (seed, nodes, len(edges), amb_nodes, sum(map(len, seqs)), numeric))
    print(open(out / "stats.txt").read().strip())


if __name__ == "__main__":
    main()
