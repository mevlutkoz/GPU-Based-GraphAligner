"""Independent recheck of G9_FINAL_RAPOR.md from raw files; uses none of the project's own scripts."""
import json, re, gzip, hashlib, statistics as st, collections, datetime
from pathlib import Path
B=Path(__file__).resolve().parents[3]; R=B/"runs"
def gaf(p):
    d=gzip.open(p).read() if p.suffix==".gz" else p.read_bytes()
    assert d.endswith(b"\n")
    c=collections.Counter(d.split(b"\n")[:-1])
    h=hashlib.sha256()
    for k in sorted(c): h.update(k+b"\t%d\n"%c[k])
    return h.hexdigest()[:16], sum(c.values()), c
W=["chr22-1536","full-339","genome-4000"]
P=["load_graph","build_graph","minimizer_index","alignment"]
sets={"up":(R/"gpu-dp-upstream",["upstream","gpu"]),"d5":(R/"gpu-dp-d5final",["M7","cpu","gpu"])}
G={}; V={}
for s,(d,kinds) in sets.items():
    for w in W:
        for k in kinds:
            for r in 1,2,3:
                o=d/f"{w}-{k}-r{r}"; ms=list(o.glob("*/metrics.json")); assert len(ms)==1,o
                m=json.loads(ms[0].read_text()); e=json.loads((o/"environment.json").read_text())
                log=(ms[0].parent/"graphaligner.log").read_text(errors="replace")
                h=gaf(ms[0].parent/"alignment.gaf"); G[s,w,k,r]=h
                V.setdefault((s,w,k),[]).append(m)
                dp=re.search(r"^GPUDPHOST (.*)",log,re.M); dj=re.search(r"^GPUDP jobs=(\d+) failed=(\d+)",log,re.M)
                bad=[l[:100] for l in log.splitlines() if re.search(r"error|degraded|warn|fail(?!ed=0|ures=0)|fallbacks?=(?!0|none)",l,re.I)]
                gb=re.findall(r"^GPUMIN chunks.*h2d_ms=([\d.]+).*h2d_bytes=(\d+)",log,re.M)
                print(s,w,k,r,"bin",e["binary_sha256"][:12],"in",m["graph_sha256"][:8],m["reads_sha256"][:8],m["cpus"],m["workers"],
                  "wall %.2f"%m["wall_s"],"ph"," ".join("%.2f"%m["phases"][p]["wall_s"] for p in P),"cpu %.0f"%m["cpu_s"],"rss %.2f"%(m["peak_rss_kib"]/2**20),"invol",m["involuntary_switches"],"majflt",m["major_page_faults"],
                  "gaf",h[0],h[1],"GAlines",len(re.findall(r"^(GA|GPU|ALIGN|INDEXEXTRA|GBUILD|MIN)",log,re.M)),"env",len(e.get("ga_environment",{})),
                  "date",datetime.datetime.fromtimestamp(ms[0].stat().st_mtime).strftime("%d.%m %H:%M"),"gov",e["cpu_governors"],
                  "h2d",[round(int(b)/float(a)/1e6,1) for a,b in gb],"BAD",bad)
                if dp: print("    ",dp.group(1),"|",dj.groups() if dj else None)
ref={"chr22-1536":"cpu-postreboot","full-339":"cpu-full-postreboot"}
for w in W:
    hs={v[0] for (s,ww,k,r),v in G.items() if ww==w}; print("GAF distinct",w,hs)
    base=G["up",w,"upstream",1][2]
    assert all(v[2]==base for (s,ww,k,r),v in G.items() if ww==w)
print("runs",len(G))
med=lambda s,w,k,p:st.median([m["wall_s"] if p=="wall" else m["phases"][p]["wall_s"] for m in V[s,w,k]])
for (s,w,k),ms in V.items():
    x=[m["wall_s"] for m in ms]
    print(s,w,k,"wall %.4f [%.2f-%.2f]"%(st.median(x),min(x),max(x)),{p:round(med(s,w,k,p),3) for p in P},"sum of medians %.2f"%sum(med(s,w,k,p) for p in P),"rss med %.2f max %.2f"%(st.median([m["peak_rss_kib"] for m in ms])/2**20,max(m["peak_rss_kib"] for m in ms)/2**20))
for w in W:
    print(w,{p:round(med("up",w,"upstream",p)/med("up",w,"gpu",p),3) for p in ["wall"]+P},
     "part1 %.3f part2 %.3f"%(med("up",w,"upstream","wall")/med("d5",w,"M7","wall"),med("d5",w,"M7","wall")/med("d5",w,"gpu","wall")),
     "series diff %.2f%%"%(100*(med("d5",w,"gpu","wall")/med("up",w,"gpu","wall")-1)),
     "align M7/cpu/gpu",[round(med("d5",w,k,"alignment"),2) for k in ("M7","cpu","gpu")],"cpu/gpu %.3f M7/gpu %.3f"%(med("d5",w,"cpu","alignment")/med("d5",w,"gpu","alignment"),med("d5",w,"M7","alignment")/med("d5",w,"gpu","alignment")),
     "align share gpu %.3f"%(med("up",w,"gpu","alignment")/med("up",w,"gpu","wall")))
print("--- G8 step table: raw runs of full-339 t20")
for d in sorted(R.glob("gpu-final-main*")):
    for m in sorted(d.glob("M*/full-339-all-t20-r*/metrics.json")):
        j=json.loads(m.read_text()); e=json.loads((m.parents[1]/"environment.json").read_text())
        print(m.relative_to(R).parent,"%.2f"%j["wall_s"],datetime.datetime.fromtimestamp(m.stat().st_mtime).strftime("%d.%m %H:%M"),e["binary_sha256"][:8],{k[3:]:v for k,v in e.get("ga_environment",{}).items() if v not in("0",)})
