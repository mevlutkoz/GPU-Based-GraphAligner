import sys; sys.argv=[""]
import glob, os, contextlib, io
src=open("runs/gpu-verify/dp-d2-review/recompute.py").read().split('W={"chr22')[0]; exec(src)
C="read cluster dir first revisit hitFirst hitRevisit revisitCells pureChecked pureWrong used slices nonempty orderCutSlices orderCuts revisitSlices cleanSlices cleanVisits".split()
S="read slices waves maxw maxwidth capped calcs cells visits vcells hito hitm hitc wrong".split()
B="runs/gpu-verify/dp-d2-review/runs/"; R=ref("chr22-1536")
def fwd(p,f="table"): return {(d["read"],d["cluster"]):d[f] for d in rows(p,"d2",T) if d["dir"]==0}
ctl="runs/gpu-dp-d2/chr22-1536-control1.tsv"; w2="runs/gpu-dp-d2/chr22-1536-wave2.tsv"
def cmp(a,b,f): 
    x,y=fwd(a,f),fwd(b,f); assert set(x)==set(y); return sum(x[k]!=y[k] for k in x)
for lab in ["base","use","wave"]+["mut%d"%i for i in range(1,8)]:
    p=B+lab+".tsv"
    g=glob.glob(B+lab+"/chr22-1536-all*/alignment.gaf*")
    G=gaf(g[0]) if g else {}
    print(lab,"gaf diff vs M1:",sum(R.get(r)!=G.get(r) for r in set(R)|set(G)),"fwd table diff vs control:",cmp(p,ctl,"table"),"order diff",cmp(p,ctl,"order"),"position diff",cmp(p,ctl,"pos"))
    a=[l.split("\t") for l in open(p) if l.startswith("spec\t")]
    if a:
        t={k:sum(int(r[i+2]) for r in a) for i,k in enumerate(S[1:])}; print("   visits %d hito %.6f hitm %.6f wrong %d"%(t["visits"],t["hito"]/t["visits"],t["hitm"]/t["visits"],t["wrong"]))
    if lab in("base","use"):
        for name,sel in(("c5fwd",lambda d:d["dir"]==0 and d["cluster"]==4),("all",lambda d:True)):
            c=collections.Counter()
            for d in rows(p,"rev",C):
                if sel(d):
                    for k in C[3:]: c[k]+=d[k]
            print("  ",name,dict(c))
    if lab=="wave":
        print("   vs author's wave2: table diff",cmp(p,w2,"table"),"nodeset diff",cmp(p,w2,"nodeset"),"jobs",len(fwd(p)))
        A=gaf(glob.glob("runs/gpu-dp-d2/wave2/chr22-1536-all*/alignment.gaf*")[0]); print("   gaf diff vs author's wave2:",sum(A.get(r)!=G.get(r) for r in set(A)|set(G)))
# control vs the D0 run: work counters per job, all directions
key=lambda p:collections.Counter((d["read"],d["cluster"],d["dir"],d["slices"],d["visits"],d["cells"],d["nodes"],d["maxn"],d["maxc"],d["tied"]) for d in rows(p,"job",J))
for w in("chr22-1536","full-339","genome-4000"):
    a=key(f"runs/gpu-dp-d0/tsv/{w}.tsv"); print("control vs D0",w,"jobs",a.total(),"different",(a-key(f"runs/gpu-dp-d2/{w}-control1.tsv")).total(),"spec s0:",(a-key(f"runs/gpu-dp-d2spec/{w}-s0.tsv")).total())
# D0 split for the bound, genome etc.
for w in("chr22-1536","full-339","genome-4000"):
    c=collections.Counter()
    for d in rows(f"runs/gpu-dp-d0/tsv/{w}.tsv","job",J):
        q="c5" if d["cluster"]==4 and d["dir"]==0 else "rest"
        for k in("table_ns","table_tsc","slice_tsc","scan_tsc","node_tsc","visits","cells","nodes"): c[q,k]+=d[k]
        if q=="c5": c["maxs"]=max(c["maxs"],d["slices"])
    read=sum(int(l.split("\t")[3]) for l in open(f"runs/gpu-dp-d0/tsv/{w}.tsv") if l.startswith("read\t"))
    tab=c["c5","table_ns"]+c["rest","table_ns"]; ns=c["c5","node_tsc"]/c["c5","table_tsc"]
    print(w,"c5 table share of read time %.4f"%(c["c5","table_ns"]/read),"all tables %.4f"%(tab/read),"c5 node %.4f scan %.4f"%(ns,c["c5","scan_tsc"]/c["c5","table_tsc"]),"c5 worker-s %.1f read worker-s %.1f"%(c["c5","table_ns"]/1e9,read/1e9),"ns/visit node %.0f other %.0f"%(ns*c["c5","table_ns"]/c["c5","visits"],(1-ns)*c["c5","table_ns"]/c["c5","visits"]),"node records GB %.1f"%(c["c5","nodes"]*80/1e9))
