"""D4 arithmetic model, NOT a measurement: best split of cluster-5 jobs between GPU lanes and the CPU for measured component rates.
GPU: lanes share the card equally; queue rate by active lanes (bench_dp_queue, contiguous), node rate (bench_dp_node), speculative extra work.
Left out: waves, small batches, misses, graph reads, table output, transfers, imbalance, so the GPU side is optimistic."""
import sys
from pathlib import Path
bench = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(bench / "profile"))
from summarize_d0 import load

LANES = [(512, 15.3e6), (1024, 27.8e6), (2048, 42.5e6), (4096, 56.5e6)]
NODES, EXTRA = 38.6e6, 1.17


def queue_rate(n):
    if n <= 512:
        return n * LANES[0][1] / 512
    for (a, x), (b, y) in zip(LANES, LANES[1:]):
        if n <= b:
            return x + (y - x) * (n - a) / (b - a)
    return LANES[-1][1]


def gpu_time(work, cap):
    """Equal sharing with refill, longest jobs first."""
    waiting = sorted(work)
    active, t, done = [], 0.0, 0.0
    import heapq
    while waiting or active:
        while waiting and len(active) < cap:
            heapq.heappush(active, done + waiting.pop())
        n = len(active)
        lane = 1 / (1 / queue_rate(n) + EXTRA / NODES) / n
        finish = heapq.heappop(active)
        t += (finish - done) / lane
        done = finish
    return t


workload, align = sys.argv[1], float(sys.argv[2])  # alignment stage of the CPU version, seconds at t20
jobs, reads = load(bench / f"runs/gpu-dp-d3a/tsv/{workload}-r1.tsv")
wall = sum(r["wall_ns"] for r in reads)
big = [j for j in jobs if (j["cluster"], j["direction"]) == (4, 0)]
share = sum(j["table_ns"] for j in big) / wall
visits = sorted(j["visits"] for j in big)
total = sum(visits)
print(f"{workload}: jobs {len(big)} visits {total} median {visits[len(visits)//2]} max {visits[-1]} | cluster-5 table share of read time {share:.3f}")
for cap in (1024, 2048, 4000):
    best = None
    for q in range(0, 101, 2):
        cut = visits[min(len(visits) - 1, q * len(visits) // 100)]
        on_gpu = [v for v in visits if v <= cut] if q else []
        cpu = align * ((1 - share) + share * (1 - sum(on_gpu) / total))
        gpu = gpu_time(on_gpu, cap)
        if best is None or max(cpu, gpu) < best[0]:
            best = (max(cpu, gpu), cpu, gpu, cut, len(on_gpu), sum(on_gpu) / total)
    print(f"  lanes {cap}: best {best[0]:.1f} s (cpu {best[1]:.1f}, gpu {best[2]:.1f}) jobs <= {best[3]} visits on the GPU: {best[4]} jobs, {best[5]:.0%} of the work | {align / best[0]:.2f}x | everything on the GPU {gpu_time(visits, cap):.1f} s")
