import csv,sys,json
def union(iv):
    iv=sorted(iv); tot=0; cs=ce=None
    for s,e in iv:
        if cs is None or s>ce:
            if cs is not None: tot+=ce-cs
            cs,ce=s,e
        else: ce=max(ce,e)
    if cs is not None: tot+=ce-cs
    return tot/1e9
for d in sys.argv[1:]:
    rows=list(csv.DictReader(open(d+'/phase-workers.csv')))
    wall=json.load(open(d+'/metrics.json'))['wall_s']
    iv=lambda ph:[(int(r['steady_start_ns']),int(r['steady_start_ns'])+int(r['wall_ns'])) for r in rows if r['phase'] in ph]
    g2=('index_sort_unique','index_bbhash','index_positions')
    print(d, f"wall={wall:.2f}")
    for name,ph in [('positions',('index_positions',)),('sort_unique',('index_sort_unique',)),('bbhash',('index_bbhash',)),('G2 union',g2),('G2+generate union',g2+('index_generate_distribute','index_drain')),('index all union',g2+('index_generate_distribute','index_drain','index_node_offsets','index_frequencies'))]:
        u=union(iv(ph)); f=u/wall
        print(f"  {name:20s} union={u:8.2f} s f={100*f:6.2f}%  ceil_zero={1/(1-f):.3f}x  ceil_2x={1/(1-f/2):.3f}x")
    s=sum(union(iv((p,))) for p in g2); print(f"  sum of per-phase unions (old method) = {s:.2f} s = {100*s/wall:.2f}%  ceil={1/(1-s/wall):.3f}x")
