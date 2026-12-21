"""Summarise an Nsight Compute raw CSV (--page raw --csv): per launch the speed-of-light and occupancy metrics,
then per kernel name the launch count, total duration and duration-weighted means.

G8 post-review: a launch with a missing, non-finite or zero duration is INVALID (e.g. the count kernel, whose ncu row
comes back with duration 0, NaN counters and block size 0,0,0; the display watchdog is a likely but unproven cause): it is listed as invalid and left out of every mean.
A metric that is missing or non-finite in a valid launch is left out of that metric's mean only; each metric is
weighted by the duration of the launches where it is valid. Missing values are printed as n/a, never as 0."""
import csv, sys, collections, re, math
cols = [
    ("dur_ms", "gpu__time_duration.sum", 1),
    ("mem%", "gpu__compute_memory_throughput.avg.pct_of_peak_sustained_elapsed", 1),
    ("dram%", "gpu__dram_throughput.avg.pct_of_peak_sustained_elapsed", 1),
    ("sm%", "sm__throughput.avg.pct_of_peak_sustained_elapsed", 1),
    ("occ%", "sm__warps_active.avg.pct_of_peak_sustained_active", 1),
    ("theo%", "sm__maximum_warps_per_active_cycle_pct", 1),
    ("regs", "launch__registers_per_thread", 1),
    ("thr/warp", "smsp__thread_inst_executed_per_inst_executed.ratio", 1),
    ("l2hit%", "lts__t_sector_hit_rate.pct", 1),
    ("bankconf", "l1tex__data_bank_conflicts_pipe_lsu_mem_shared.sum", 1),
]
r = csv.reader(open(sys.argv[1], newline=""))
h = next(r); unit = next(r); rows = list(r)
idx = {k: h.index(m) if m in h else None for k, m, _ in cols}
units = {k: unit[h.index(m)] if m in h else "-" for k, m, _ in cols}
name_i = h.index("Kernel Name")
def short(n):
    n = re.sub(r"\(.*", "", n); n = n.replace("<unnamed>::", ""); return n[:55]
scaleOf = {"ns": 1e-6, "us": 1e-3, "usecond": 1e-3, "ms": 1.0, "msecond": 1.0, "s": 1e3, "second": 1e3}
def val(row, k, scale):
    if k == "dur_ms": scale = scaleOf[units["dur_ms"]]
    i = idx[k]
    if i is None or row[i] in ("", "n/a"): return None
    try:
        x = float(row[i].replace(",", "")) * scale
    except ValueError:
        return None
    return x if math.isfinite(x) else None
print("duration column unit: " + units["dur_ms"] + " (converted to ms)")
print("id | kernel | " + " | ".join(k for k, _, _ in cols))
agg = collections.OrderedDict()
for n, row in enumerate(rows):
    v = {k: val(row, k, s) for k, _, s in cols}
    valid = v["dur_ms"] is not None and v["dur_ms"] > 0
    print(f"{n} | {short(row[name_i])} | " + " | ".join("n/a" if v[k] is None else f"{v[k]:.1f}" for k, _, _ in cols)
          + ("" if valid else " | INVALID (no duration)"))
    a = agg.setdefault(short(row[name_i]), {"n": 0, "invalid": 0, "dur": 0.0, **{k: 0.0 for k, _, _ in cols}, **{"w_" + k: 0.0 for k, _, _ in cols}})
    a["n"] += 1
    if not valid:
        a["invalid"] += 1
        continue
    d = v["dur_ms"]; a["dur"] += d
    for k, _, _ in cols:
        if k != "dur_ms" and v[k] is not None:
            a[k] += v[k] * d; a["w_" + k] += d
print("\nper kernel (duration-weighted means over valid launches; n/a = no valid value)")
print("kernel | launches | invalid | total_ms | " + " | ".join(k for k, _, _ in cols[1:]))
for name, a in sorted(agg.items(), key=lambda x: -x[1]["dur"]):
    print(f"{name} | {a['n']} | {a['invalid']} | {a['dur']:.2f} | "
          + " | ".join(f"{a[k]/a['w_' + k]:.1f}" if a["w_" + k] > 0 else "n/a" for k, _, _ in cols[1:]))
