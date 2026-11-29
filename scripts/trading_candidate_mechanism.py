import os, sys, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "trading_search_candidate_robust.py")).read()
cut=src.split("BASE = dict(")[0]
exec(compile(cut, "candidate_prefix", "exec"))
JPN = pd.read_csv(R + "japan_copper_stocks_weekly.csv", parse_dates=["week_monday"]).set_index("week_monday")
n225 = wret(JPN["^N225"])
for t in ["5805.T","5711.T","5713.T","5706.T","5714.T"]: RET[t]=(wret(JPN[t])-n225).reindex(idxW).clip(-.5,.5)
z=zsig(AM)  # trade-date aligned
ch=(AM-AM.shift(1)); ch=ch[ch.ne(0)&ch.notna()]
ev=pd.Series(np.sign(ch.values), index=ch.index+pd.Timedelta(days=1))  # Monday after the status-change week
ev=ev[ev.index>="2013-06-01"]
print("status-change events", len(ev), "up", (ev>0).sum(), "down", (ev<0).sum())
def car(inst, a, b):
    r=RET[inst]; out=[]
    for d,s in ev.items():
        i=r.index.searchsorted(d); 
        if i+b>len(r) or i+a<0: continue
        out.append(s*r.iloc[i+a:i+b].sum())
    o=np.array(out); return o.mean()*100, o.mean()/o.std()*np.sqrt(len(o))
for inst in ["JP_basket","5805.T","JP_new_smelters" if "JP_new_smelters" in RET else "5713.T","COMEX","Fab_Prysmian"]:
    print(inst, " | ".join(f"[{a},{b}) {m:+.2f}% t{t:+.1f}" for a,b in [(-12,-4),(-4,0),(0,1),(1,9),(9,17)] for m,t in [car(inst,a,b)]))
