"""Reviewer's recomputation from raw TSV/GAF; no author scripts."""
import gzip, collections, glob, os
J="read cluster dir seeds bases num_slices traces table_ns trace_ns table_tsc slice_tsc scan_tsc node_tsc slices empty visits amb nodes maxn maxv cells maxc pops tied".split()
T="read cluster dir waves maxw regions largest scc table order pos nodeset".split()
def rows(p,kind,names):
    for l in open(p):
        f=l.rstrip("\n").split("\t")
        if f[0]==kind: yield dict(zip(names,[f[1]]+[int(x) for x in f[2:]]))
def gaf(p):
    o=gzip.open if p.endswith("gz") else open
    d=collections.defaultdict(list)
    for l in o(p,"rt"): d[l.split("\t",1)[0]].append(l.rstrip("\n"))
    return {k:sorted(v) for k,v in d.items()}
def ref(w):
    g=glob.glob(("runs/genome-sample/series" if w.startswith("genome") else "runs/gpu-final-main")+f"/M1/{w}-all-t20-r01/alignment.gaf*")
    return gaf(sorted(g)[0])
W={"chr22-1536":["control1","control2","lifo","fifo","nodeasc","nodedesc","wave1","wave2"],"full-339":["control1","lifo","wave2"],"genome-4000":["control1","lifo","wave2"]}
for w,labs in W.items():
    R=ref(w); base=None; bj=None
    for lab in labs:
        G=gaf(glob.glob(f"runs/gpu-dp-d2/{lab}/{w}-all*/alignment.gaf*")[0])
        bad=[r for r in set(R)|set(G) if R.get(r)!=G.get(r)]
        # reads whose changed rows keep same query span and same score
        core=lambda L: sorted((l.split("\t")[2:4], [x for x in l.split("\t") if x[:5] in("AS:f:","NM:i:")]) for l in L)
        soft=sum(core(R.get(r,[]))==core(G.get(r,[])) for r in bad)
        p=f"runs/gpu-dp-d2/{w}-{lab}.tsv"
        t={}; 
        for d in rows(p,"d2",T):
            if d["dir"]==0: 
                k=(d["read"],d["cluster"]); assert k not in t; t[k]=d
        j={}; c5=collections.Counter(); ml=0
        for d in rows(p,"job",J):
            if d["dir"]==0: j[(d["read"],d["cluster"])]=(d["slices"],d["visits"],d["cells"],d["nodes"])
            if d["dir"]==0 and d["cluster"]==4:
                for k in("slices","empty","visits","cells","nodes","node_tsc","table_tsc","table_ns"): c5[k]+=d[k]
                c5["jobs"]+=1; ml=max(ml,d["slices"])
        if base is None: base,bj=t,j
        assert set(t)==set(base)
        big=[d for k,d in t.items() if k[1]==4]
        td=[k for k in base if base[k]["table"]!=t[k]["table"]]
        print(w,lab,"gaf_reads",len(bad),"same_span_score",soft,"| fwd table diff",len(td),"of",len(base),"c5",sum(k[1]==4 for k in td),"of",len(big),"c5 nodeset",sum(base[k]["nodeset"]!=t[k]["nodeset"] for k in base if k[1]==4),
          "jobcount diff",sum(bj[k]!=j[k] for k in bj))
        s=c5["slices"]
        print("   c5 slices",s,"empty",c5["empty"],"maxslices",ml,"slices/job %.1f nodes/slice %.1f visits/slice %.1f visits/node %.3f waves %.2f maxw %d regions %.1f largest %.1f scc %.4f cells/visit %.2f ns/visit(table) %.0f node_share %.3f"%(s/c5["jobs"],c5["nodes"]/s,c5["visits"]/s,c5["visits"]/c5["nodes"],sum(d["waves"] for d in big)/s,max(d["maxw"] for d in big),sum(d["regions"] for d in big)/s,sum(d["largest"] for d in big)/s,sum(d["scc"] for d in big)/c5["visits"],c5["cells"]/c5["visits"],c5["table_ns"]/c5["visits"],c5["node_tsc"]/c5["table_tsc"]),
          "nodes/visits %.6f"%(c5["nodes"]/c5["visits"]))
S="read slices waves maxw maxwidth capped calcs cells visits vcells hito hitm hitc wrong".split()
for w,s in (("chr22-1536",0),("chr22-1536",5),("chr22-1536",10),("full-339",0),("genome-4000",0)):
    p=f"runs/gpu-dp-d2spec/{w}-s{s}.tsv"; a=[dict(zip(S,[f[1]]+list(map(int,f[2:])))) for f in (l.rstrip("\n").split("\t") for l in open(p)) if f[0]=="spec"]
    t={k:sum(d[k] for d in a) for k in S[1:]}
    n=sum(d["nodes"] for d in rows(p,"job",J) if d["dir"]==0 and d["cluster"]==4)
    print("spec",w,s,len(a),"hito %.6f hitm %.6f hitc %.6f wrong %d misses %d extra %.4f waves/slice %.2f nodes %d revisits %d hitm/nodes %.6f calcs %d"%(t["hito"]/t["visits"],t["hitm"]/t["visits"],t["hitc"]/t["vcells"],t["wrong"],t["visits"]-t["hitm"],t["cells"]/t["vcells"]-1,t["waves"]/t["slices"],n,t["visits"]-n,t["hitm"]/n,t["calcs"]))
    G=gaf(glob.glob(f"runs/gpu-dp-d2spec/s{s}/{w}-all*/alignment.gaf*")[0]); print("   gaf equal",G==ref(w))
for w in("chr22-1536","full-339","genome-4000"):
    for p in glob.glob("runs/gpu-dp-d0/tsv/*"+w+"*"): print(p)
