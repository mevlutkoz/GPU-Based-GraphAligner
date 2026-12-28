"""Bağımsız yeniden hesap: metrics.json, graphaligner.log ve GAF'lardan (yazarın betikleri kullanılmaz)."""
import json,re,gzip,hashlib,math
from pathlib import Path
from statistics import median as md
B=Path(__file__).resolve().parents[3]; S=B/'runs/gpu-dp-d3final'
W=['chr22-1536','full-339','genome-4000']; P=['load_graph','build_graph','minimizer_index','alignment']
def lines(p):
    o=gzip.open if p.suffix=='.gz' else open
    with o(p,'rb') as f: b=f.read()
    return b
def J(d): return json.loads((d/'metrics.json').read_text())
refs={}
for w in W:
    r=(B/'runs/genome-sample/series/M1' if w=='genome-4000' else B/'runs/gpu-final-main/M1')/f'{w}-all-t20-r01'
    g=r/'alignment.gaf'; g=g if g.exists() else r/'alignment.gaf.gz'
    b=lines(g); refs[w]=(sorted(b.splitlines()),J(r),b)
D={}
print('## koşular')
for d in sorted(S.glob('*-r[123]')):
    w,m,r=re.match(r'(.*)-(M7|new)-r(\d)$',d.name).groups(); t=d/f'{w}-all-t20-r01'
    x=J(t); L=(t/'graphaligner.log').read_text(errors='replace'); E=json.loads((d/'environment.json').read_text())
    ref,rj,_=refs[w]; b=lines(t/'alignment.gaf'); mine=sorted(b.splitlines())
    diff=sum(a!=c for a,c in zip(mine,ref))+abs(len(mine)-len(ref))
    ib=re.findall(r'^IDXB .*',L,re.M); gi=re.findall(r'^GPUIDX bucket=.*',L,re.M)
    sm=re.search(r'^GPUIDX summary.*',L,re.M).group()
    f=lambda k:re.search(k+r'=(\d+)',sm).group(1)
    gm=re.search(r'^GPUMIN .*',L,re.M).group()
    mb=float(re.search(r'h2d_bytes=(\d+)',gm).group(1)); ms=float(re.search(r'event_upload_ms=([\d.]+)',gm).group(1))
    aligns=re.findall(r'^ALIGN.*',L,re.M)
    print(d.name,'recs',len(mine),len(ref),'farkli_satir',diff,'girdi_sha_ayni',x['graph_sha256']==rj['graph_sha256'] and x['reads_sha256']==rj['reads_sha256'],
      'bin',E['binary_sha256'][:8],'ALIGN',aligns,'| idx kova',len(ib),'full',sum('full=1' in l for l in ib),'mode=gpu',sum('mode=gpu' in l for l in ib),'fallback=none',sum('fallback=none' in l for l in ib),'batches=1',sum(' batches=1 ' in l for l in gi),
      'fb/oom/retry/regfail',f('fallbacks'),f('oom_events'),f('retries'),f('register_failures'),'degraded',len(re.findall('degraded',L,re.I)),'mingen',re.search(r'MINGEN mode=(\w+)',L).group(1),
      'H2D_GB/s %.2f'%(mb/ms/1e6),'invol',x['involuntary_switches'],'cpu_s %.1f'%x['cpu_s'],'align_cpu %.1f'%x['phases']['alignment']['cpu_s'],'rssGiB %.2f'%(x['peak_rss_kib']/2**20),'majflt',x['major_page_faults'])
    D[w,m,int(r)]=x
def g(x,s): return x['wall_s'] if s=='wall' else x['wall_s']-sum(x['phases'][p]['wall_s'] for p in P) if s=='diger' else x['wall_s']-x['phases']['alignment']['wall_s'] if s=='hizalama_disi' else x['phases'][s]['cpu_s'] if s==0 else x['phases']['alignment']['cpu_s'] if s=='align_cpu' else x['phases'][s]['wall_s']
print('## aşamalar: medyan (min-max), oran, eşli')
for w in W:
    R=[r for r in (1,2,3) if (w,'M7',r) in D and (w,'new',r) in D]
    for s in P+['diger','hizalama_disi','wall','align_cpu']:
        a=[g(D[w,'M7',r],s) for r in R]; b=[g(D[w,'new',r],s) for r in R]
        q=[u/v for u,v in zip(a,b)]
        print(f"{w:12}{s:16} n={len(R)} {md(a):8.3f} ({min(a):.3f}-{max(a):.3f}) {md(b):8.3f} ({min(b):.3f}-{max(b):.3f}) oran {md(a)/md(b):.4f} esli",' '.join('%.3f'%z for z in q),'geo %.3f'%math.exp(sum(map(math.log,q))/len(q)))
print('## arşiv')
arch={}
for w in W:
    base=B/'runs/genome-sample/series' if w=='genome-4000' else B/'runs/gpu-final-main'
    for m in ('M1','M2','M7','M7n'):
        xs=[J(p.parent) for p in sorted((base/m).glob(f'{w}-all-t20-r0*/metrics.json'))]
        if xs:
            arch[w,m]=md([x['wall_s'] for x in xs]); E=json.loads((base/m/'environment.json').read_text())
            print(w,m,'n',len(xs),'wall %.2f'%arch[w,m],['%.2f'%x['wall_s'] for x in xs],'align %.2f'%md([x['phases']['alignment']['wall_s'] for x in xs]),E['binary_sha256'][:8],E['kernel'])
    n=md([D[w,'new',r]['wall_s'] for r in (1,2,3) if (w,'new',r) in D]); s=md([D[w,'M7',r]['wall_s'] for r in (1,2,3) if (w,'M7',r) in D])
    print(w,'M1/yeni %.3f'%(arch[w,'M1']/n),'M1/M7(yeni seri) %.3f'%(arch[w,'M1']/s),'M1/M7 arşiv %.3f'%(arch[w,'M1']/arch[w,'M7']),'zincir %.3f'%(arch[w,'M1']/arch[w,'M7']*s/n),'M7 kayması %.3f'%(s/arch[w,'M7']))
print('## bayrak / kod (hizalama, eşli geo ve medyan oranı)')
def ser(ps): return [J(p.parent)['phases']['alignment']['wall_s'] for p in ps]
geo=lambda a,b: math.exp(sum(math.log(x/y) for x,y in zip(a,b))/len(a))
for w in W:
    f=lambda m:ser(sorted((B/'runs/gpu-dp-d1'/m).glob(f'{w}-*/metrics.json')))
    h=lambda d,m:ser(sorted((B/f'runs/gpu-dp-{d}/timing').glob(f'{w}-{m}-r*/{w}-*/metrics.json')))
    M,N=f('M7'),f('ndn'); T=[(M,N),(h('d3b','upstream'),h('d3b','fast')),(h('d3d','upstream'),h('d3d','fast'))]
    R=[r for r in (1,2,3) if (w,'M7',r) in D and (w,'new',r) in D]
    T.append(([g(D[w,'M7',r],'alignment') for r in R],[g(D[w,'new',r],'alignment') for r in R]))
    G=[geo(*t) for t in T]; Q=[md(a)/md(b) for a,b in T]
    for name,v in (('geo',G),('medyan',Q)):
        pr=v[0]*v[1]*v[2]; print(w,name,'bayrak %.3f avx2 %.3f dugum %.3f carpim %.3f dogrudan %.3f | log pay: bayrak/zincir %.0f%%  bayrak/dogrudan %.0f%% | dogrudan/bayrak=kod %.3f'%(*v[:3],pr,v[3],100*math.log(v[0])/math.log(pr),100*math.log(v[0])/math.log(v[3]),v[3]/v[0]))
    print('   bayrak eşli',['%.3f'%(a/b) for a,b in zip(M,N)])
print('## d1 aşama medyanları (yalnız bayrak): M7 / ndn')
for w in W:
    X={m:[J(p.parent) for p in sorted((B/'runs/gpu-dp-d1'/m).glob(f'{w}-*/metrics.json'))] for m in ('M7','ndn')}
    print(w,{s:'%.3f'%(md([g(x,s) for x in X['M7']])/md([g(x,s) for x in X['ndn']])) for s in P+['hizalama_disi','wall']},'eşli duvar',['%.3f'%(a['wall_s']/b['wall_s']) for a,b in zip(X['M7'],X['ndn'])])
print('## CPU doluluğu (hizalama cpu / 20*duvar) ve yük duyarlılığı')
for k,x in sorted(D.items()):
    a=x['phases']['alignment']; print(*k,'%.3f'%(a['cpu_s']/20/a['wall_s']),'cpu/20 = %.2f'%(a['cpu_s']/20),'invol/sn %.0f'%(x['involuntary_switches']/x['wall_s']))
print('## günlük H2D (GPUMIN event_upload): arşiv')
for p in sorted((B/'runs/gpu-final-main/M7').glob('*t20*/graphaligner.log'))+sorted((B/'runs/genome-sample/series/M7').glob('*/graphaligner.log')):
    l=re.search(r'^GPUMIN .*',p.read_text(errors='replace'),re.M).group()
    print(p.parent.name,'%.2f'%(float(re.search(r'h2d_bytes=(\d+)',l).group(1))/float(re.search(r'event_upload_ms=([\d.]+)',l).group(1))/1e6))
