"""Idea 5 (4 Dec 2026, exploratory): execution with index futures for the hedge leg, capital needed, and combining
the strategy with other sleeves while it is flat (about half of the weeks).
(a) Futures hedge. A short index future earns -(index total return - cash rate). The backtest subtracts the index
    PRICE return (Yahoo indices exclude dividends) from stock total returns, so it overstates long-basket weeks by the
    index dividend yield and understates short-basket weeks by the same amount. With a funded long basket and a
    futures hedge the leg earns exactly stock total return minus index total return. We apply that correction with
    constant dividend yields (Nikkei 1.8 %, KOSPI 1.8 %, Nifty 1.3 % a year), add a futures roll cost (4 rolls a
    year, 1 bp each way per unit of hedge) and, for Korea, basis risk from hedging with KOSPI 200 futures
    (KODEX 200 ETF 069500.KS stands in for KOSPI 200).
(b) Capital. Per unit of stock notional: 100 % cash for longs (unlevered), 50 % initial margin for borrowed shorts,
    futures initial margin 8 % (Nikkei mini), 10 % (KOSPI 200), 12 % (Nifty). Return on capital at the frozen 10 % vol
    target and at a 10 % realised-vol scaling.
(c) Other sleeves: generic, widely known strategies with free data in the project: time-series momentum (26 weeks)
    on the Nikkei, KOSPI and Nifty and on COMEX copper, each at 10 % vol target. Combined (i) always on with fixed
    risk weights, (ii) using the cable strategy's risk budget only while it is flat.
Output: ideas_2026-12-04/idea5_execution_summary.txt."""
import numpy as np, pandas as pd, ideas_common as c
say = c.Log("idea5_execution_summary.txt"); W = c.WIN; f = c.fwd_any
P0, W0 = c.P0, c.W0; say(f"Base: {c.fmt(c.stats(P0))}; EW return {P0.EW.loc[W].mean()*5200:.2f}%/yr, vol {P0.EW.loc[W].std()*np.sqrt(52)*100:.2f}%")
DY = {"JP": .018, "KR": .018, "IN": .013}; MARG = {"JP": .08, "KR": .10, "IN": .12}
say("\n== (a) futures hedge: dividend correction, roll cost, KOSPI 200 basis")
Pf = P0.copy()
for lg in c.LEGS:
    w = W0[lg]; Pf[lg] = P0[lg] - w * DY[lg] / 52 - np.abs(w) * 4 * 2e-4 / 52
    say(f"  {lg}: mean weight {w.loc[W].mean():+.4f}, mean |weight| {w.loc[W].abs().mean():.3f}; dividend correction {-(w*DY[lg]).loc[W].mean()*100:+.3f}%/yr, roll cost {-(np.abs(w)*8e-4).loc[W].mean()*100:.3f}%/yr")
rk = c.leg(c.LEGS["KR"], hedge=f("069500.KS")); pk, wk = c.run(c.x0, "KR", r=rk)
Pf["KR200"] = pk - wk * DY["KR"] / 52 - np.abs(wk) * 8e-4 / 52
Pf["EW"] = Pf[["JP", "KR", "IN"]].mean(axis=1); s = c.stats(Pf)
say(f"  futures-hedged legs: {c.fmt(s)}  (KR hedged with KOSPI 200 proxy: {c.sr(Pf.KR200.loc[W]):.2f}; EW with it {c.sr(Pf[['JP','KR200','IN']].mean(axis=1).loc[W]):.2f})")
say("\n== (b) capital and return on capital")
def capital(Wd, short_margin=.5):
    cap = 0
    for lg in c.LEGS:
        w = Wd[lg]; cap = cap + np.where(w > 0, w * (1 + MARG[lg]), -w * (short_margin + MARG[lg]))
    return pd.Series(cap / 3, index=Wd.index)
cap = capital(W0).loc[W]
r = Pf.EW.loc[W]
say(f"  frozen sizing (weight ~0.25 when invested): average capital used {cap.mean()*100:.1f}% of book, peak {cap.max()*100:.1f}%; return {r.mean()*5200:.2f}%/yr")
say(f"  return on average capital used {r.mean()*52/cap.mean()*100:.1f}%/yr; on peak capital {r.mean()*52/cap.max()*100:.1f}%/yr")
k = 0.10 / (r.std() * np.sqrt(52))
say(f"  scaled x{k:.1f} to 10 % realised vol: return {r.mean()*52*k*100:.1f}%/yr, max drawdown {c.mdd(r*k)*100:.1f}%, peak stock notional {k*W0.loc[W].abs().max().max():.2f} per leg (x book/3), peak capital {cap.max()*k*100:.0f}% of book")
say("\n== (c) other sleeves (time-series momentum 26w, 10 % vol target, 1-week lag) and combination")
def tsmom(r, L=26, cost=2e-4):
    s = np.sign(r.shift(1).rolling(L, min_periods=L // 2).sum()); w = (s * 0.10 / c.T.past_vol(r)).clip(-1, 1).fillna(0)
    return (w * r.fillna(0) - cost * w.diff().abs().fillna(0))
SL = {"TSMOM Nikkei": tsmom(f("^N225")), "TSMOM KOSPI": tsmom(f("^KS11")), "TSMOM Nifty": tsmom(f("^NSEI")), "TSMOM COMEX copper": tsmom(c.ps.RET["COMEX"].reindex(c.idxW))}
SL = pd.DataFrame(SL).loc[W]; SL["sleeves EW"] = SL.mean(axis=1)
for k2 in SL: say(f"  {k2:20s} SR {c.sr(SL[k2]):5.2f}, corr with cable EW {np.corrcoef(SL[k2], r)[0,1]:+.2f}")
flat = (W0.loc[W].abs().sum(axis=1) == 0)
say(f"  cable strategy flat in {flat.mean():.0%} of weeks")
def scale(x): return x / (x.std() * np.sqrt(52)) * 0.10
cab, sle = scale(r), scale(SL["sleeves EW"])
for a in [0.5, 0.7]:
    comb = a * cab + (1 - a) * sle
    say(f"  always on, risk weights cable {a:.0%} / sleeves {1-a:.0%}: SR {c.sr(comb):.2f}, maxDD {c.mdd(scale(comb))*100:.1f}% at 10 % vol")
fill = np.where(flat, sle, cab); fill = pd.Series(fill, index=W)
say(f"  sleeves only while the cable strategy is flat: SR {c.sr(fill):.2f} (cable alone {c.sr(r):.2f}; sleeves alone {c.sr(sle):.2f}; sleeves in flat weeks only {c.sr(sle[flat]):.2f}, in invested weeks {c.sr(sle[~flat]):.2f})")
half = W[len(W) // 2]
for lbl, m in [("first half", W < half), ("second half", W >= half)]:
    say(f"    {lbl}: cable {c.sr(r[m]):.2f}, sleeves {c.sr(sle[m]):.2f}, 50/50 {c.sr((0.5*cab+0.5*sle)[m]):.2f}, fill-flat {c.sr(fill[m]):.2f}")
say.save()
