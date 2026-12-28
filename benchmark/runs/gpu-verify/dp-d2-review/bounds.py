"""Arithmetic upper bounds for D3 (zero-cost GPU, zero-cost lookup) and lockstep shape, from raw D0 / spec TSVs."""
import collections
WALL={"genome-4000":(243.17,225.39)}
for w in("chr22-1536","full-339","genome-4000"):
    job=[l.rstrip("\n").split("\t") for l in open(f"runs/gpu-dp-d0/tsv/{w}.tsv")]
    read=sum(int(f[3]) for f in job if f[0]=="read")
    c5=[f for f in job if f[0]=="job" and f[2]=="4" and f[3]=="0"]
    t=sum(int(f[8]) for f in c5); tsc=sum(int(f[10]) for f in c5); node=sum(int(f[13]) for f in c5)/tsc
    sp=[f for f in (l.split("\t") for l in open(f"runs/gpu-dp-d2spec/{w}-s0.tsv")) if f[0]=="spec"]
    hit=sum(int(f[13]) for f in sp)/sum(int(f[10]) for f in sp); calcs=sum(int(f[7]) for f in sp)
    rest=1-node*hit; share=t/read; b=1/(1-share*(1-rest))
    sl=sorted(int(f[14]) for f in c5); v=sorted(int(f[16]) for f in c5)
    print(w,"node %.4f hit_cells %.4f c5 remaining %.4f c5 bound %.2f read-time bound %.2f remaining c5 worker-s %.0f"%(node,hit,rest,1/rest,b,t*rest/1e9),
      "| rounds(max slices)",sl[-1],"median",sl[len(sl)//2],"mean %.0f"%(sum(sl)/len(sl)),"active-lane fraction in one full lockstep %.3f"%(sum(sl)/len(sl)/sl[-1]),
      "| visits/job mean %.0f max %d"%(sum(v)/len(v),v[-1]),"| spec results at 80 B: %.1f GB"%(calcs*80/1e9))
    if w in WALL: a,s=WALL[w]; print("   wall bound vs M7: %.1f s -> %.2fx"%(a-s+s/b, a/(a-s+s/b)))
