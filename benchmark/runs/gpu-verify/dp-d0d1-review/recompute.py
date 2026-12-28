"""Bagimsiz yeniden hesap: D0 tsv, t1 esitlik, A0-A0 t20, D1. Yazarin ozet betiklerini kullanmaz."""
import collections, glob, gzip, json, os, statistics as st
B=os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),"../../.."))
os.chdir(B)
# column indices written out by hand from D0Profile.h record("job", ...)
F=dict(read=1,cl=2,dir=3,seeds=4,bases=5,ns=6,traces=7,tns=8,trns=9,ttsc=10,stsc=11,scan=12,ntsc=13,sl=14,empty=15,vis=16,amb=17,nodes=18,mxn=19,mxv=20,cells=21,mxc=22,pops=23,tied=24,ins=25,live=26,heap=27,inc=28,xd=29,smax=30,xmin=31,xmax=32,xc=33,xi=34,mc=35)
def d0(p):
    j=[];r=[]
    for l in open(p):
        f=l.rstrip("\n").split("\t")
        if f[0]=="job": assert len(f)==36,len(f); j.append({k:(f[i] if k=="read" else int(f[i])) for k,i in F.items()})
        else: assert f[0]=="read" and len(f)==7; r.append([f[1]]+[int(x) for x in f[2:]])
    return j,r
def a0(p):
    o={}
    for l in open(p):
        f=l.rstrip("\n").split("\t")
        if f[0]!="read": continue
        # read name worker length seeds clusters extendClusters records wall cpu seed cluster ext sel gaf enq table trace slices visits repeated cells ...
        assert len(f)==1+15+11-0 or True
        o[f[1]]=(int(f[6]),)+tuple(int(x) for x in f[18:22])+(len(f),)
    return o
def per_read(j):
    d=collections.defaultdict(lambda:[0]*5)
    for x in j:
        v=d[x["read"]]; v[0]+=x["dir"]==0; v[1]+=x["sl"]; v[2]+=x["vis"]; v[3]+=x["vis"]-x["nodes"]; v[4]+=x["cells"]
    return {k:tuple(v) for k,v in d.items()}
print("== t1")
ref=a0("runs/gpu-dp-d0/t1/a0.tsv"); print("a0 reads",len(ref),"field counts",{v[5] for v in ref.values()})
for n in (1,2):
    g=per_read(d0(f"runs/gpu-dp-d0/t1/d0-{n}.tsv")[0])
    print(n,"reads",len(g),"value diffs",sum(a!=b for k in ref for a,b in zip(g[k],ref[k][:5])),"sum visits",sum(v[2] for v in g.values()))
print("== A0 self t20")
x=a0("runs/cpu-profile-a0/chr22-1536-all-t20-r01/profile.tsv"); y=a0(glob.glob("runs/cpu-profile-a0/calibration/timers-only/*/profile.tsv")[0])
print(len(x),len(y),{n:sum(x[k][i]!=y[k][i] for k in x) for i,n in enumerate(("clusters","slices","visits","revisits","cells"))})
print("== D0")
for w in ("chr22-1536","full-339","genome-4000"):
    j,r=d0(f"runs/gpu-dp-d0/tsv/{w}.tsv"); wall=sum(q[2] for q in r); S=lambda k,c=None: sum(q[k] for q in (c if c is not None else j))
    c5=[q for q in j if q["dir"]==0 and q["cl"]==4]
    print(w,"reads",len(r),"jobs",len(j),"table/read %.4f"%(S("tns")/wall),"cells %.4g"%S("cells"),"c5 cells %.4f n=%d nodes/slice %.1f"%(S("cells",c5)/S("cells"),len(c5),S("nodes",c5)/S("sl",c5)),
      "maxnodes",max(q["mxn"] for q in j),"maxDP %.2f"%(max(q["tns"] for q in j)/1e9),"node share %.4f scan %.4f rest %.4f"%(S("ntsc")/S("ttsc"),S("scan")/S("ttsc"),(S("stsc")-S("scan")-S("ntsc"))/S("ttsc")))
    print("   empty slices %d/%d  xdrop %d  tied/pops %.3f c5 tied %.3f  smax %d x %d..%d unfinished %d slices!=n %d dirs %s"%(S("empty"),S("sl"),S("xd"),S("tied")/S("pops"),S("tied",c5)/S("pops",c5),max(q["smax"] for q in j),min(q["xmin"] for q in j),max(q["xmax"] for q in j),sum(q["traces"]<0 for q in j),sum(q["sl"]!=q["ns"] for q in j),collections.Counter(q["dir"] for q in j)))
    m=sorted(q["nodes"]/q["sl"] for q in c5); print("   c5 per-job mean nodes/slice p10/50/90 %.0f %.0f %.0f"%(m[len(m)//10],m[len(m)//2],m[len(m)*9//10]),"max slice cells",max(q["mxc"] for q in j),"bwd slice share %.3f cells share %.4f"%(sum(q["sl"] for q in j if q["dir"]==1)/S("sl"),sum(q["cells"] for q in j if q["dir"]==1)/S("cells")),
      "c5 longest/total table %.4f"%(max(q["tns"] for q in j)/S("tns")),"total/20 %.1f s"%(S("tns")/2e10))
    p=f"runs/gpu-dp-d0/tsv/{w}-counts.tsv"
    if os.path.exists(p):
        k,_=d0(p); print("   counts build: xiter/xcall %.3f xcalls/cells %.4f"%(sum(q["xi"] for q in k)/sum(q["xc"] for q in k),sum(q["xc"] for q in k)/sum(q["cells"] for q in k)),"mergecalls/cells %.3f"%(sum(q["mc"] for q in k)/sum(q["cells"] for q in k)),"slices",sum(q["sl"] for q in k),"smax",max(q["smax"] for q in k),"xmin",min(q["xmin"] for q in k),"xmax",max(q["xmax"] for q in k))
        a=per_read(j);b=per_read(k); print("   timing vs counts run, reads differing",{n:sum(a[z][i]!=b[z][i] for z in a) for i,n in enumerate(("fwd","slices","visits","revisits","cells"))},"total cells",S("cells"),sum(q["cells"] for q in k))
print("== D1")
def recs(d):
    p=d+"/alignment.gaf"; o=open(p) if os.path.exists(p) else gzip.open(p+".gz","rt")
    return sorted(o.read().splitlines())
R={"chr22-1536":"runs/gpu-final-main/M1/chr22-1536-all-t20-r01","full-339":"runs/gpu-final-main/M1/full-339-all-t20-r01","genome-4000":"runs/genome-sample/series/M1/genome-4000-all-t20-r01"}
n=ok=0; T={}
for w,q in R.items():
    base=recs(q)
    for m in ("M7","M7n","nd","ndn"):
        T[w,m]={}
        for r in (1,2,3):
            d=f"runs/gpu-dp-d1/{m}/{w}-all-t20-r{r:02d}"
            if not os.path.exists(d+"/metrics.json"): print("missing",m,w,r); continue
            e=json.load(open(d+"/metrics.json")); n+=1; g=recs(d); ok+=g==base
            T[w,m][r]=(e["phases"]["alignment"]["wall_s"],e["wall_s"],e["involuntary_switches"],e["cpu_s"])
        v=T[w,m]; print(w,m,"n",len(v),"med %.2f"%st.median(z[0] for z in v.values()),{r:round(z[0],2) for r,z in v.items()},"wall",{r:round(z[1],1) for r,z in v.items()},"invol",{r:z[2] for r,z in v.items()})
    print("  ratio med/med %.3f"%(st.median(z[0] for z in T[w,"M7"].values())/st.median(z[0] for z in T[w,"ndn"].values())),"paired M7/ndn",{r:round(T[w,"M7"][r][0]/T[w,"ndn"][r][0],3) for r in T[w,"M7"]},"paired nd/ndn",{r:round(T[w,"nd"][r][0]/T[w,"ndn"][r][0],3) for r in T[w,"nd"]},"M7/M7n",{r:round(T[w,"M7"][r][0]/T[w,"M7n"][r][0],3) for r in T[w,"M7n"]},"M7/nd",{r:round(T[w,"M7"][r][0]/T[w,"nd"][r][0],3) for r in T[w,"nd"]})
print("runs",n,"gaf sorted-line equal",ok)
