"""Reviewer model (NOT a measurement): cluster-5 jobs, shortest to the GPU, longest to 20 CPU threads; every split is tried.
Differences from gpu/model_dp_d4.py: per-lane rates by active lanes from real.cu, CPU table share corrected to the fast version,
longest single CPU job, CPU rebuild of the returned tables, transfer."""
import sys, heapq, bisect
R = '../../../'
sys.dont_write_bytecode = True
sys.path.insert(0, R + 'profile')
from summarize_d0 import load
# fast alignment stage (d3final, same series as M7), M7 alignment, M7 wall, new wall; ndn upstream-mode alignment (d3b) for the share correction
T = {'chr22-1536': (13.14, 22.56, 23.86, 14.33, 19.91), 'full-339': (14.83, 22.2, 39.64, 31.53, 18.89), 'genome-4000': (159.75, 223.43, 240.92, 176.99, 192.95)}
WARP = [(4, 84e3), (28, 72e3), (112, 63e3), (224, 51.8e3), (448, 34.2e3)]      # measured, waves + full payload (pops, biased low by unfinished slices)
THREAD = [(128, 18.0e3), (512, 15.6e3), (896, 14.4e3), (1024, 14.1e3)]          # measured, one thread per lane, full payload, queue phase only
def interp(tab, n):
    if n <= tab[0][0]: return tab[0][1]
    for (a, x), (b, y) in zip(tab, tab[1:]):
        if n <= b: return x + (y - x) * (n - a) / (b - a)
    return tab[-1][1] * tab[-1][0] / n
def lane_rate(design, n, chr22, optimistic):
    if design == 'warp':
        r = interp(WARP, n) * (13.2 / 15.2 if chr22 else 1)      # chr22 node inputs measured at 448 lanes
        if optimistic: return r * 1.2                             # nodes / 1.2 instead of pops: no unfinished slices
        q = 1 / interp([(28, 178e3), (112, 166e3), (224, 150e3), (448, 117e3)], n)
        return 1 / ((1 / r - q) * 1.3 + 2 * q)                    # ASSUMED: waves 30% worse, frontier + previous-slice scan doubles the queue cost
    q = 1 / interp(THREAD, n)
    if optimistic: return 1 / (q + 1.17 * n / 38.6e6)
    return 1 / (q * 1.27 + 1.17 * n / 12.5e6)                     # ASSUMED: 2048-thread node rate, 27% more queue work
def gpu(work, cap, rate):
    waiting = list(work); active, t, done = [], 0., 0.; cache = {}
    while waiting or active:
        while waiting and len(active) < cap: heapq.heappush(active, done + waiting.pop())
        n = len(active)
        if n not in cache: cache[n] = rate(n)
        f = heapq.heappop(active); t += (f - done) / cache[n]; done = f
    return t
for w, (fast, m7, m7wall, wall, ndn) in T.items():
    jobs, reads = load(R + f'runs/gpu-dp-d3a/tsv/{w}-r1.tsv')
    total = sum(r['wall_ns'] for r in reads)
    big = [j for j in jobs if j['cluster'] == 4 and j['direction'] == 0]
    share0 = sum(j['table_ns'] for j in big) / total
    other = (1 - share0) * ndn; share = 1 - other / fast
    v = sorted(j['visits'] for j in big); tot = sum(v); nodes = sum(j['nodes'] for j in big)
    table = fast * share
    print(f"{w}: table share {share0:.3f} (upstream mode) -> {share:.3f} (fast) | CPU {tot/table/1e6:.2f} M visits/s | table bytes {nodes*88/1e9:.1f} GB")
    for design, cap in (('warp', 448), ('thread', 1024)):
        for opt in (True, False):
            best = None
            rebuild = (150 if opt else 330) * 1e-9 * nodes / 20   # ASSUMED ns per returned node on one CPU thread (D3 split: new node 111-151, + record 182)
            rate = lambda n: lane_rate(design, n, w.startswith('chr'), opt)
            for q in range(0, 101, 2):
                k = len(v) * q // 100; g = sum(v[:k]) / tot
                cpu = max(other + table * (1 - g) + rebuild * g, v[-1] * table * 20 / tot if k < len(v) else 0)
                t = gpu(v[:k], cap, rate) + (0 if opt else nodes * g * 88 / 24e9)
                s = max(cpu, t)
                if best is None or s < best[0]: best = (s, cpu, t, g, q)
            card = min(cap, len(v)) * rate(min(cap, len(v)))
            s = best[0]
            print(f"  {design:6s} {cap:5d} {'optimistic ' if opt else 'pessimistic'} card {card/1e6:5.1f} M/s | alignment {s:6.1f} s (GPU {best[3]:.0%} of work) {fast/s:.2f}x fast, {m7/s:.2f}x M7 | wall {wall-fast+s:6.1f} s {wall/(wall-fast+s):.2f}x, {m7wall/(wall-fast+s):.2f}x M7")
