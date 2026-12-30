import re,glob,os,json
rx=re.compile(r"\[server\] s\d+ done\s+pp=(\d+)/(\d+)c\s+([\d.]+)s\s*(?:(\d+)t/s)?\s+tg=(\d+)\s+([\d.]+)t/s(?:\s+acc=(\d+)%)?(?:\s+dl=([\d.]+))?")
tags=["qwen4-heretic22","qwen4-base","muse-stq350","muse-stq300","qwen4-darrellbest","qwen4-shockem","qwen4-swift","muse-pfrdn-uncensored","muse-l3-heretic"]
logs=[f for f in sorted(glob.glob("bench-*.log"), key=os.path.getmtime) if len(rx.findall(open(f,encoding="utf-8",errors="replace").read()))>=50]
out={}
for t,f in zip(tags,logs):
    rows=[(int(m.group(1)),int(m.group(2)),int(m.group(4) or 0),int(m.group(5)),float(m.group(6)),int(m.group(7)) if m.group(7) else None,float(m.group(8)) if m.group(8) else None) for m in rx.finditer(open(f,encoding="utf-8",errors="replace").read())]
    nine=[r for r in rows if r[3]==900]
    pre=[r for r in rows if r[0]>=10000 and r[1]==0 and r[2]]
    out[t]={"conv":nine[0][4] if nine else None,"conv_acc":nine[0][5] if nine else None,"conv_dl":nine[0][6] if nine else None,
            "prose":nine[1][4] if len(nine)>1 else None,"prose_acc":nine[1][5] if len(nine)>1 else None,
            "prefill_15k":max([r[2] for r in pre[:2]]) if pre else None, "log":f}
    print(t, {k:v for k,v in out[t].items() if k!="log"})
json.dump(out,open("logspeed.json","w"),indent=1)
