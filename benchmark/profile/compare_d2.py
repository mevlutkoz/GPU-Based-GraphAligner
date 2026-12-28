"""Compare the per-job table hashes of D2 runs with a reference run. Usage: compare_d2.py <reference.tsv> <run.tsv>..."""
import sys

FIELDS = "waves max_waves regions largest_region scc_visits table order position node_set".split()


def load(path):
    """Return ({(read, cluster, direction, ordinal): d2 fields}, {is_cluster5_forward: [slices, visits, cells]})."""
    tables, jobs, seen = {}, {}, {}
    for line in open(path):
        f = line.rstrip("\n").split("\t")
        if f[0] == "d2":  # backward jobs of one cluster are numbered in execution order
            base = (f[1], int(f[2]), int(f[3]))
            seen[base] = seen.get(base, 0) + 1
            tables[(*base, seen[base])] = dict(zip(FIELDS, map(int, f[4:])))
        elif f[0] == "job":
            total = jobs.setdefault((int(f[2]), int(f[3])) == (4, 0), [0, 0, 0])
            for i, column in enumerate((14, 16, 21)):  # slices visits cells
                total[i] += int(f[column])
    return tables, jobs


reference, _ = load(sys.argv[1])
for path in sys.argv[1:]:
    tables, jobs = load(path)
    forward = [k for k in reference if k[2] == 0]
    out = [path.split("/")[-1], f"fwd_jobs={len(forward)}", f"back_jobs={sum(k[2] == 1 for k in tables)}/{sum(k[2] == 1 for k in reference)}"]
    for field in ("table", "node_set", "order", "position"):
        out.append(f"fwd_{field}_diff={sum(reference[k][field] != tables[k][field] for k in forward)}")
    big = [tables[k] for k in forward if k[1] == 4]
    slices, visits, cells = jobs[True]
    out += [f"c5_visits={visits}", f"c5_cells={cells}", f"c5_waves/slice={sum(b['waves'] for b in big) / slices:.2f}", f"max_waves={max(b['max_waves'] for b in big)}",
            f"c5_regions/slice={sum(b['regions'] for b in big) / slices:.1f}", f"c5_largest/slice={sum(b['largest_region'] for b in big) / slices:.1f}",
            f"c5_scc_visit_share={sum(b['scc_visits'] for b in big) / visits:.4f}"]
    print(" ".join(out))
