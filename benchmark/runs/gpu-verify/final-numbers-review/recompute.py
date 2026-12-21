#!/usr/bin/env python3
"""Independent recomputation of the G8 final matrix numbers (reads files only)."""
import json, re, os, sys, glob, statistics, csv, datetime
R = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
R = os.path.normpath(R)
OUT = os.path.dirname(os.path.abspath(__file__))
kv = re.compile(r'(\w+)=("[^"]*"|\S+)')
def parse(line):
    return {k: v for k, v in kv.findall(line)}
rows = []
for series in ('gpu-final-main', 'gpu-final-scaling'):
    for d in sorted(glob.glob(f'{R}/{series}/*/*-r0[0-9]')):
        mode = d.split('/')[-2]; run = d.split('/')[-1]
        m = re.match(r'(.+?)-(all|p-physical|p-and-e-physical|p-smt)-t(\d+)-r(\d+)$', run)
        wl, pl, t, rep = m.group(1), m.group(2), int(m.group(3)), int(m.group(4))
        mj = json.load(open(f'{d}/metrics.json'))
        log = open(f'{d}/graphaligner.log', errors='replace').read().splitlines()
        idx_b = idx_ms = 0.0; nb = 0; gmin = None; summ = None; vram = []
        flags = []
        for L in log:
            if L.startswith('GPUIDX bucket='):
                p = parse(L); nb += 1
                idx_b += float(p['h2d_bytes']); idx_ms += float(p['h2d_ms'])
                vram.append(float(p['process_reserved_peak_mib']))
                if p.get('fallback', 'none') != 'none' or p.get('retries', '0') != '0': flags.append('idx:' + p.get('fallback') + '/' + p.get('retries'))
            elif L.startswith('GPUMIN chunks='):
                gmin = parse(L); vram.append(float(gmin['process_peak_mib']))
                if gmin.get('retries', '0') != '0': flags.append('min:retries=' + gmin['retries'])
            elif L.startswith('GPUIDX summary'):
                summ = parse(L); vram.append(float(summ['peak_reserved_mib']))
                for k in ('oom_events', 'retries', 'fallbacks', 'register_failures', 'live_bytes_after_finish', 'busy_pinned_slots'):
                    if summ.get(k, '0') != '0': flags.append(f'sum:{k}={summ[k]}')
            if re.search(r'(?i)fallback to cpu|degraded|cuda error|out of memory', L): flags.append('log:' + L[:80])
        idx_bw = (idx_b / idx_ms / 1e6) if idx_ms else None  # bytes/ms /1e6 = GB/s
        min_bw = (float(gmin['h2d_bytes']) / float(gmin['h2d_ms']) / 1e6) if gmin else None
        ph = mj['phases']
        rows.append(dict(series=series, mode=mode, run=run, wl=wl, pl=pl, t=t, rep=rep,
            wall=mj['wall_s'], cpu=mj['cpu_s'], rss=mj['peak_rss_kib'] / 1048576, invol=mj['involuntary_switches'],
            load=ph['load_graph']['wall_s'], build=ph['build_graph']['wall_s'], index=ph['minimizer_index']['wall_s'],
            align=ph['alignment']['wall_s'], sha=mj['sorted_gaf_sha256'], nb=nb, idx_bw=idx_bw, min_bw=min_bw,
            vram=max(vram) if vram else 0.0, has_gpu=bool(nb or gmin or summ), flags=';'.join(flags),
            mtime=datetime.datetime.fromtimestamp(os.path.getmtime(f'{d}/metrics.json')).strftime('%m-%d %H:%M:%S'),
            gaf=f'{d}/alignment.gaf'))
for r in rows:
    bws = [b for b in (r['idx_bw'], r['min_bw']) if b is not None]
    r['bw_min'] = min(bws) if bws else None
    r['degraded'] = r['bw_min'] is not None and r['bw_min'] < 5.0
json.dump(rows, open(f'{OUT}/runs.json', 'w'), indent=1)
with open(f'{OUT}/runs.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, fieldnames=[k for k in rows[0] if k != 'gaf']); w.writeheader()
    for r in rows: w.writerow({k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k != 'gaf'})
print('runs', len(rows))
