"""Time shares of D0 profiles and the arithmetic bound if only node calculation is removed (cluster-5 forward jobs).
Usage: summarize_d3a.py <d0.tsv>..."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from summarize_d0 import load

for path in sys.argv[1:]:
    jobs, reads = load(path)
    wall = sum(r["wall_ns"] for r in reads)
    table = sum(j["table_ns"] for j in jobs)
    big = [j for j in jobs if (j["cluster"], j["direction"]) == (4, 0)]
    tsc = lambda k: sum(j[k] for j in big)
    c5 = sum(j["table_ns"] for j in big)
    # node time per job in ns: the job's own TSC share of its table time
    node = sum(j["table_ns"] * j["node_tsc"] / j["table_tsc"] for j in big)
    print(f"{Path(path).stem} read_s={wall/1e9:.2f} table_share={table/wall:.4f} c5_share_of_read={c5/wall:.4f} node/table={tsc('node_tsc')/tsc('table_tsc'):.4f} "
          f"scan/table={tsc('scan_tsc')/tsc('table_tsc'):.4f} node_ns_per_cell={node/tsc('cells'):.3f} rest_ns_per_visit={(c5-node)/tsc('visits'):.1f} "
          f"bound_table={c5/(c5-node):.2f} bound_read={wall/(wall-node):.2f} visits={tsc('visits')}")
