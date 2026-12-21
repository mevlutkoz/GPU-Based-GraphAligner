#!/usr/bin/env python3
import json, os, subprocess, statistics, csv, hashlib
OUT = os.path.dirname(os.path.abspath(__file__))
R = os.path.normpath(os.path.join(OUT, '..', '..'))
B = os.path.dirname(R)
rows = json.load(open(f'{OUT}/runs.json'))
REF = {'chr22-384': f'{R}/cpu-baseline/chr22-384-all-t20-r01/alignment.gaf',
       'chr22-1536': f'{R}/cpu-postreboot/chr22-1536-all-t20-r01/alignment.gaf',
       'full-339': f'{R}/cpu-full-postreboot/full-339-all-t20-r01/alignment.gaf'}
# independent sorted-GAF sha (sort lines, sha256) to cross-check metrics' sorted_gaf_sha256
def sorted_sha(p):
    lines = sorted(open(p, 'rb').read().splitlines())
    return hashlib.sha256(b'\n'.join(lines) + b'\n').hexdigest(), hashlib.sha256(b''.join(l + b'\n' for l in lines)).hexdigest()
gaf_log = open(f'{OUT}/compare_gaf.log', 'w')
for r in rows:
    ref = REF.get(r['wl'])
    if ref:
        p = subprocess.run(['python3', f'{B}/compare_gaf.py', ref, r['gaf'], '--require-exact'], capture_output=True, text=True)
        r['gaf_rc'] = p.returncode
        gaf_log.write(f"{r['series']}/{r['mode']}/{r['run']} rc={p.returncode} {' '.join(p.stdout.split())}\n")
    else:
        r['gaf_rc'] = None
    r['my_sha'] = sorted_sha(r['gaf'])[0]
gaf_log.close()
# reference shas
refsha = {}
for wl, p in REF.items():
    s = sorted_sha(p)[0]; refsha[wl] = s
med = statistics.median
groups = {}
for r in rows:
    groups.setdefault((r['wl'], r['t'], r['mode']), []).append(r)
agg = {}
for k, g in sorted(groups.items()):
    v = [r for r in g if not r['degraded']]
    if not v:
        agg[k] = dict(n=0, n_all=len(g)); continue
    agg[k] = dict(n=len(v), n_all=len(g), wall=med([r['wall'] for r in v]), wmin=min(r['wall'] for r in v), wmax=max(r['wall'] for r in v),
        load=med([r['load'] for r in v]), build=med([r['build'] for r in v]), index=med([r['index'] for r in v]), align=med([r['align'] for r in v]),
        cpu=med([r['cpu'] for r in v]), rss=med([r['rss'] for r in v]), vram=med([r['vram'] for r in v]), vram_max=max(r['vram'] for r in v),
        imin=min(r['invol'] for r in v), imax=max(r['invol'] for r in v),
        gaf_exact=sum(1 for r in v if r['gaf_rc'] == 0), shas=sorted({r['sha'] for r in v}), myshas=sorted({r['my_sha'] for r in v}))
for k, a in agg.items():
    if a['n'] and (k[0], k[1], 'M1') in agg and agg[(k[0], k[1], 'M1')]['n']:
        a['speedup'] = agg[(k[0], k[1], 'M1')]['wall'] / a['wall']
# compare with the author's summary csv
claim = {}
for c in csv.DictReader(open(f'{R}/gpu-final-summary.csv')):
    claim[(c['workload'], int(c['threads']), c['mode'])] = c
fields = [('n', 'n', 0), ('wall', 'wall_s_med', 2), ('wmin', 'wall_s_min', 2), ('wmax', 'wall_s_max', 2), ('load', 'load_s_med', 2), ('build', 'build_s_med', 2),
          ('index', 'index_s_med', 2), ('align', 'align_s_med', 2), ('cpu', 'cpu_s_med', 1), ('rss', 'peak_rss_gib_med', 2), ('vram', 'vram_process_peak_mib_med', 1),
          ('imin', 'invol_min', 0), ('imax', 'invol_max', 0), ('speedup', 'speedup_vs_m1', 3)]
mism = []
out = open(f'{OUT}/recomputed_summary.csv', 'w', newline='')
w = csv.writer(out); w.writerow(['workload', 'threads', 'mode', 'n', 'wall_med', 'wall_min', 'wall_max', 'load', 'build', 'index', 'align', 'cpu', 'rss_gib', 'vram_mib_med', 'vram_mib_max', 'invol_min', 'invol_max', 'gaf_exact', 'speedup', 'distinct_sorted_sha'])
for k, a in sorted(agg.items()):
    if not a['n']:
        w.writerow([*k, 0] + [''] * 16); continue
    w.writerow([*k, a['n'], *(round(a[x], 3) for x in ('wall', 'wmin', 'wmax', 'load', 'build', 'index', 'align', 'cpu', 'rss', 'vram', 'vram_max')), a['imin'], a['imax'], f"{a['gaf_exact']}/{a['n']}", round(a.get('speedup', 0), 3), len(a['shas'])])
    c = claim.get(k)
    if not c: mism.append(f'{k}: missing in summary csv'); continue
    for mine, theirs, nd in fields:
        mv = round(a[mine], nd) if nd else int(a[mine]); tv = float(c[theirs])
        tol = 10 ** -nd / 2 + 1e-9 if nd else 0
        if abs(mv - tv) > max(tol, 10 ** -nd if nd else 0):
            mism.append(f'{k} {theirs}: claim {tv} recomputed {mv}')
    ex = c['gaf_exact_archive']
    if ex != f"{a['gaf_exact']}/{a['n']}": mism.append(f'{k} gaf_exact_archive claim {ex} mine {a["gaf_exact"]}/{a["n"]}')
for k in claim:
    if k not in agg or not agg[k]['n']: mism.append(f'{k}: in summary but no valid runs recomputed')
out.close()
print('MISMATCHES', len(mism)); print('\n'.join(mism))
# sha consistency
print('ref sorted sha (my method):', refsha)
for wl in ('chr22-384', 'chr22-1536', 'full-339', 'full-1536'):
    s = {r['sha'] for r in rows if r['wl'] == wl}; s2 = {r['my_sha'] for r in rows if r['wl'] == wl}
    print(wl, 'metrics sorted_gaf_sha256 distinct (all runs incl excluded):', s, ' my sha distinct:', s2)
print('gaf rc!=0:', [(r['series'], r['mode'], r['run'], r['gaf_rc']) for r in rows if r['gaf_rc'] not in (0, None)])
# noise per mode (valid runs)
for m in sorted({r['mode'] for r in rows}):
    v = [r['invol'] for r in rows if r['mode'] == m and not r['degraded'] and r['series'] == 'gpu-final-main']
    if v: print('invol', m, min(v), max(v), 'n', len(v))
big = sorted([r for r in rows if not r['degraded']], key=lambda r: -r['invol'])[:8]
for r in big: print('top invol', r['mode'], r['run'], r['invol'], round(r['wall'], 2))
json.dump({'|'.join(map(str, k)): v for k, v in agg.items()}, open(f'{OUT}/agg.json', 'w'), indent=1, default=str)
json.dump(rows, open(f'{OUT}/runs_with_gaf.json', 'w'), indent=1)
