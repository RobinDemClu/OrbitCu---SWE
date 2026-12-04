"""Copper-price channel check (4 Dec 2026): the frozen rule on copper, cable baskets' copper beta, copper after new long/short decisions."""
import numpy as np, pandas as pd, ideas_common as c
W=c.WIN; f=c.fwd_any
hg=c.ps.RET["COMEX"].reindex(c.idxW); lme=c.ps.RET["LME"].reindex(c.idxW); jpy=f("JPY=X")
hgj=(1+hg)*(1+jpy)-1
for n,r in [("COMEX",hg),("LME",lme),("COMEX in JPY",hgj),("COPX",f("COPX"))]:
    p,w=c.run(c.x0,"JP",r=r); print(f"rule on {n}: SR {c.sr(p.loc[W]):.2f}")
for lg in c.LEGS:
    d=pd.concat([c.RET[lg],hg,jpy],axis=1).loc[W].dropna(); d.columns=["b","hg","jpy"]
    X=np.column_stack([np.ones(len(d)),d.hg,d.jpy]); b=np.linalg.lstsq(X,d.b,rcond=None)[0]
    # lagged copper: basket excess vs past 4/8 weeks copper
    pc=[np.corrcoef(c.RET[lg].loc[W].fillna(0), hg.shift(k).loc[W].fillna(0))[0,1] for k in [1,2,4,8]]
    print(lg, "same-week beta to copper %.3f, to USDJPY %.3f; corr with copper k weeks earlier:"%(b[1],b[2]), np.round(pc,3))
# event: copper return over the 8 weeks after the decision, by direction of z
z=c.zscore(c.x0); zt=c.T.to_trade_dates(z,1).reindex(c.idxW).loc[W]; s=np.sign(zt).replace(0,np.nan)
chg=(s!=s.ffill().shift())&s.notna()
for n,r in [("COMEX",hg),("COMEX JPY",hgj)]:
    fw=r.rolling(8).sum().shift(-8).reindex(W)
    print(n,"next 8w after new long: %+.2f%%, after new short: %+.2f%%; n %d/%d"%(fw[chg&(s>0)].mean()*100, fw[chg&(s<0)].mean()*100,(chg&(s>0)).sum(),(chg&(s<0)).sum()))
    fw=r.rolling(13).sum().shift(-13).reindex(W)
    print(n,"next 13w: long %+.2f%%, short %+.2f%%"%(fw[chg&(s>0)].mean()*100, fw[chg&(s<0)].mean()*100))
