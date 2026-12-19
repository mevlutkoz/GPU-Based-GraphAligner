#!/usr/bin/env python3
"""Independent model of upstream BuildFromGFA + AddNode/addIntermediateNodes counts.
usage: expect_counts.py graph.gfa  -> prints bigraph_nodes intermediates normal ambiguous bp allnum"""
import sys

ACGTU = set("acgtuACGTU")


def is_number(name):
    if name[0] < '1' or name[0] > '9':
        return False
    return all('0' <= c <= '9' for c in name[1:])


def main():
    ids = {}
    names = []
    seqs = []

    def nid(n):
        if n not in ids:
            ids[n] = len(names)
            names.append(n)
            seqs.append("")
        return ids[n]

    edges = set()
    for line in open(sys.argv[1]):
        f = line.rstrip("\n").split("\t")
        if f[0] == "S":
            seqs[nid(f[1])] = f[2]
        elif f[0] == "L":
            a = nid(f[1]); b = nid(f[3]); ov = int(f[5][:-1])
            ae = f[2] == "+"; be = f[4] == "+"
            edges.add(((a, ae), (b, be), ov))
            edges.add(((b, not be), (a, not ae), ov))
    bps = [[] for _ in range(2 * len(names))]
    for (fa, fe), (ta, te), ov in edges:
        to = ta * 2 + (0 if te else 1)
        rfe = not fe
        frm = fa * 2 + (0 if rfe else 1)
        bps[frm].append(ov)
        bps[to].append(ov)
    inter = normal = ambig = 0
    bp = 0
    for i, s in enumerate(names):
        seq = seqs[i]
        L = len(seq)
        bp += 2 * L
        ambflags = [c not in ACGTU for c in seq]
        for o, flags in ((0, ambflags), (1, ambflags[::-1])):
            b = sorted(bps[2 * i + o] + [0, L])
            for k in range(1, len(b)):
                if b[k] == b[k - 1]:
                    continue
                start, end = b[k - 1], b[k]
                cur = None
                for off in range(start, end, 64):
                    size = min(64, end - off)
                    a = any(flags[off:off + size])
                    if cur is None or a != cur:
                        inter += 1
                        cur = a
                    if a:
                        ambig += 1
                    else:
                        normal += 1
    allnum = all(is_number(n) for n in names)
    print("bigraph_nodes=%d intermediates=%d normal_dinodes=%d ambiguous_dinodes=%d bp=%d allnum=%s" % (2 * len(names), inter, normal, ambig, bp, allnum))


if __name__ == "__main__":
    main()
