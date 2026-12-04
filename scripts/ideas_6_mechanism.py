"""Economic explanation of the cable-maker effect (4 Dec 2026, exploratory, after ideas 1-5).
(a) Decision periods: P&L of each period between sign changes of z, with dates, the plant(s) that moved and the
    direction, to see which episodes carry the result.
(b) Earnings channel: if the signal works through cable makers' margins, the gain should surface when results are
    published. Japanese companies with March year-ends report in late Jan/early Feb, late Apr/mid May,
    late Jul/mid Aug and late Oct/mid Nov; Korea and India report in similar windows. Share of P&L earned in
    those weeks versus their share of invested weeks.
(c) Macro state: is the sign of z predictable from past copper, market, value or basket returns? If so the signal
    could be a proxy of a commodity or style cycle rather than plant news.
(d) Where the excess return sits: by stock and by year for the Japanese leg (e.g. the 2024-25 data-centre rally).
Output: ideas_2026-12-04/idea6_mechanism_summary.txt."""
import os, numpy as np, pandas as pd, ideas_common as c
from scipy.stats import spearmanr
say = c.Log("idea6_mechanism_summary.txt"); W = c.WIN; P0, W0 = c.P0.loc[W], c.W0.loc[W]
z = c.zscore(c.x0); zt = c.T.to_trade_dates(z, 1).reindex(c.idxW).loc[W]
sg = np.sign(zt).replace(0, np.nan).ffill()
per = (sg != sg.shift()).cumsum()
st = c.cs.st; st = st[st.site_id.isin(["CL-CHUQUI", "CL-CALETONES", "PE-ILO"])]
say("== (a) decision periods (z sign; P&L summed over the period, % of capital, legs and portfolio)")
rows = []
for k, g in P0.groupby(per):
    if sg.loc[g.index].isna().all(): continue
    d0, d1 = g.index[0], g.index[-1]; s = int(sg.loc[d0])
    # which plants changed status in the 12 weeks before the decision
    wk = st[(st.week_end > d0 - pd.Timedelta(days=8 + 84)) & (st.week_end <= d0 - pd.Timedelta(days=8))]
    ch = []
    for sid, h in wk.sort_values("week_end").groupby("site_id"):
        kn = h[h.status != "unknown"].status
        if len(kn) and kn.nunique() > 1: ch.append(f"{sid.split('-')[1].title()} {kn.iloc[0][:3]}->{kn.iloc[-1][:3]}")
    rows.append(dict(start=d0, end=d1, weeks=len(g), dir="long" if s > 0 else "short", JP=g.JP.sum() * 100, KR=g.KR.sum() * 100, IN=g.IN.sum() * 100, EW=g.EW.sum() * 100, moves="; ".join(ch)))
R = pd.DataFrame(rows); R.to_csv(c.OUT + "idea6_decision_periods.csv", index=False)
for _, r in R.iterrows(): say(f"  {r.start:%Y-%m-%d} {r.weeks:3d}w {r.dir:5s} JP {r.JP:+5.1f} KR {r.KR:+5.1f} IN {r.IN:+5.1f} EW {r.EW:+5.1f}  {r.moves}")
say(f"  {len(R)} periods; EW positive {np.mean(R.EW > 0):.0%}; top 5 periods = {R.EW.nlargest(5).sum() / R.EW.sum():.0%} of EW total; long periods EW {R[R.dir=='long'].EW.sum():+.1f}%, short {R[R.dir=='short'].EW.sum():+.1f}%")
say("\n== (b) earnings-season weeks (P&L earned in reporting windows)")
def season(d):  # week (Monday) whose Friday-to-Friday return covers a typical reporting window
    m, dd = d.month, d.day
    return (m == 1 and dd >= 20) or (m == 2 and dd <= 14) or (m == 4 and dd >= 20) or (m == 5 and dd <= 20) or (m == 7 and dd >= 20) or (m == 8 and dd <= 16) or (m == 10 and dd >= 20) or (m == 11 and dd <= 16)
E = pd.Series([season(d + pd.Timedelta(days=4)) for d in W], index=W)
for lg in ["JP", "KR", "IN", "EW"]:
    inv = (W0[lg] != 0) if lg != "EW" else (W0.abs().sum(axis=1) > 0)
    p = P0[lg]; tot = p[inv].sum()
    say(f"  {lg}: reporting weeks are {E[inv].mean():.0%} of invested weeks and earn {p[inv & E].sum() / tot:.0%} of the P&L; mean weekly P&L in/out {p[inv & E].mean()*1e4:+.1f}/{p[inv & ~E].mean()*1e4:+.1f} bp, t of difference {(p[inv & E].mean() - p[inv & ~E].mean()) / np.sqrt(p[inv & E].var() / (inv & E).sum() + p[inv & ~E].var() / (inv & ~E).sum()):.2f}")
say("\n== (c) is the signal predictable from past market state? (Spearman of z at decision with past 13/26-week returns)")
f = c.fwd_any
past = {"COMEX copper": c.ps.RET["COMEX"].reindex(c.idxW), "Nikkei": f("^N225"), "JP basket - Nikkei": c.RET["JP"], "KR basket - KOSPI": c.RET["KR"], "IN basket - Nifty": c.RET["IN"], "JP steel&nonferrous - Nikkei": f("1623.T") - f("^N225"), "CLP per USD": f("CLP=X")}
for n, r in past.items():
    out = []
    for L in [13, 26]:
        pr = r.shift(1).rolling(L, min_periods=L // 2).sum().reindex(W); d = pd.concat([zt.rename("z"), pr.rename("p")], axis=1).dropna()
        rho, pv = spearmanr(d.z, d.p); out.append(f"{L}w {rho:+.2f} (p {pv:.2f})")
    say(f"  {n:30s} " + ", ".join(out))
# value factor (Japan, French) past returns
RAW = os.path.join(c.HERE, "..", "data", "trading", "ideas_2026-12-04")
try:
    import importlib.util
    sp = importlib.util.spec_from_file_location("fr", os.path.join(c.HERE, "ideas_2b_french.py"))
    src = open(os.path.join(c.HERE, "ideas_2b_french.py")).read().split("P0 = c.P0.loc[c.WIN]")[0]
    ns = {}; exec(src.replace('say = c.Log("idea2b_french_summary.txt"); ', ''), ns)
    F = ns["weekly"](ns["read_zip"]("Japan_5_Factors_Daily_CSV.zip"))
    for k in ["HML", "CMA", "Mkt-RF"]:
        out = []
        for L in [13, 26]:
            pr = F[k].shift(1).rolling(L, min_periods=L // 2).sum().reindex(W); d = pd.concat([zt.rename("z"), pr.rename("p")], axis=1).dropna()
            rho, pv = spearmanr(d.z, d.p); out.append(f"{L}w {rho:+.2f} (p {pv:.2f})")
        say(f"  JP French {k:24s} " + ", ".join(out))
    # forward: does the sign of z predict the value factor over the next 8 weeks?
    for k in ["HML", "CMA"]:
        fw = F[k].rolling(8).sum().shift(-8).reindex(W); d = pd.concat([sg.rename("s"), fw.rename("f")], axis=1).dropna()
        say(f"  next-8-week JP {k} after long vs short decisions: {d.f[d.s > 0].mean()*100:+.2f}% vs {d.f[d.s < 0].mean()*100:+.2f}%")
except Exception as e: say(f"  French factors not available: {e}")
say("\n== (d) Japanese leg by stock and year (sum of weight x stock-minus-Nikkei return, %)")
wj = W0.JP
tab = {}
for t in c.LEGS["JP"] + ["5805.T"]:
    r = (c.cs.fwd(t) - c.cs.fwd("^N225")).clip(-.5, .5).reindex(W).fillna(0)
    tab[t] = (wj * r).groupby(W.year).sum() * 100
T_ = pd.DataFrame(tab).round(1); say(T_.to_string())
say(f"  totals: " + ", ".join(f"{k} {v:+.1f}" for k, v in T_.sum().items()))
say.save()
