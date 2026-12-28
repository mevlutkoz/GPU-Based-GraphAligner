"""Hit rate of the speculative node calculations. Usage: summarize_d2spec.py <run.tsv>"""
import sys

F = "slices waves max_waves max_width capped calcs cells visits visit_cells hit_ordered hit_multiset hit_cells wrong".split()
rows = [dict(zip(F, map(int, line.split("\t")[2:]))) for line in open(sys.argv[1]) if line.startswith("spec\t")]
t = {k: sum(r[k] for r in rows) for k in F}
print(f"jobs={len(rows)} visits={t['visits']} hit_ordered={t['hit_ordered'] / t['visits']:.6f} hit_multiset={t['hit_multiset'] / t['visits']:.6f} "
      f"hit_cells={t['hit_cells'] / t['visit_cells']:.6f} misses={t['visits'] - t['hit_multiset']} wrong={t['wrong']} "
      f"extra_cells={t['cells'] / t['visit_cells'] - 1:.4f} waves/slice={t['waves'] / t['slices']:.2f} max_waves={max(r['max_waves'] for r in rows)} "
      f"max_width={max(r['max_width'] for r in rows)} capped={t['capped']} jobs_without_miss={sum(r['visits'] == r['hit_multiset'] for r in rows)}")
