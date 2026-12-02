"""Statistics for the three-country cable-maker portfolio (Japan, Korea, India), used in the quant note of 2 Dec 2026.
Exploratory, not in the report. Same fixed rule and legs as cable_weights.py. All Sharpe ratios here count every
week from the first traded week, flat weeks included ("all weeks"); "while invested" counts only weeks with a position.
Outputs: cable_quant_stats_summary.txt, three_country_weekly_pnl.csv, three_country_yearly.csv, three_country_cum.csv.
Usage: CABLE_WORK=<dir> python cable_quant_stats.py"""
import os, itertools, importlib.util, numpy as np, pandas as pd
from scipy.stats import norm, skew, kurtosis
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("cs", os.path.join(HERE, "cable_search.py")); cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
ps, T, idxW, SIG, RET = cs.ps, cs.T, cs.idxW, cs.SIG, cs.RET
lines = []
def say(s=""): print(s, flush=True); lines.append(s)
def add(name, tks):
    L = pd.concat([(cs.fwd(t) - cs.fwd(cs.home(t))).loc["2013-01-01":].clip(-.5, .5).reindex(idxW) for t in tks], axis=1)
    RET[name] = L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
LEGS = {"JP": ["5801.T", "5802.T", "5803.T"], "KR": ["001440.KS", "000500.KS", "229640.KS", "006260.KS"],
        "IN": ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS"]}
for k, v in LEGS.items(): add(k, v)
x0 = SIG["Americas (candidate)"]

def run(x, inst, tr="chg8", sm=4, hold=8, delay=1, cost=4e-4):
    z = ps.transforms(x)[tr]; z = z.rolling(sm, min_periods=1).mean() if sm > 1 else z
    zt = T.to_trade_dates(z, delay).reindex(idxW).values
    raw = np.where(np.isnan(zt), np.nan, np.sign(zt)); raw = pd.Series(raw).rolling(hold, min_periods=1).mean().values if hold > 1 else raw
    r = RET[inst]; vol = T.past_vol(r).values
    w = np.nan_to_num(np.clip(np.nan_to_num(raw) * (0.10 / vol), -1, 1)); w[~r.notna().values] = 0
    p = w * r.fillna(0).values - cost * np.abs(np.diff(w, prepend=0))
    return pd.Series(p, index=idxW), pd.Series(w, index=idxW), pd.Series(np.sign(zt), index=idxW)
def port(x, **kw):
    out = {k: run(x, k, **kw) for k in LEGS}
    P = pd.DataFrame({k: v[0] for k, v in out.items()}); W = pd.DataFrame({k: v[1] for k, v in out.items()})
    P["EW"] = P[list(LEGS)].mean(axis=1); return P, W, out["JP"][2]
P, W, ZS = port(x0)
start = P.index[(W != 0).any(axis=1).values.argmax()]; P, W = P.loc[start:], W.loc[start:]
P = P.loc[:P.index[W.abs().sum(axis=1).gt(0) | P.EW.ne(0)].max()]; W = W.loc[P.index]
def sr(r): r = np.asarray(r, float); r = r[~np.isnan(r)]; return r.mean() / r.std() * np.sqrt(52) if len(r) > 20 and r.std() > 0 else np.nan
def sr_inv(r): r = np.asarray(r, float); return sr(r[r != 0])
def nw_t(r, L=8):
    r = np.asarray(r, float); n = len(r); e = r - r.mean(); g0 = e @ e / n
    s = g0 + 2 * sum((1 - l / (L + 1)) * (e[l:] @ e[:-l] / n) for l in range(1, L + 1)); return r.mean() / np.sqrt(s / n)
def mdd(r): c = np.cumsum(r); return (c - np.maximum.accumulate(c)).min()
def positions(p, w):
    s = np.sign(np.round(w.values, 6)); out = []; cur = 0; acc = 0.0; n = 0
    for si, pi in zip(s, p.values):
        if si != cur:
            if cur != 0: out.append((cur, acc, n))
            cur, acc, n = si, 0.0, 0
        if si != 0: acc += pi; n += 1
    if cur != 0: out.append((cur, acc, n))
    return out
rng = np.random.default_rng(11)
def boot_idx(n, L=8):
    idx = []; i = rng.integers(n)
    while len(idx) < n:
        idx.append(i); i = rng.integers(n) if rng.random() < 1 / L else (i + 1) % n
    return np.array(idx)
B = [boot_idx(len(P)) for _ in range(2000)]

say(f"[sample] {len(P)} weeks, {P.index[0]:%Y-%m-%d} to {P.index[-1]:%Y-%m-%d} ({len(P)/52:.1f} years)")
ch = ZS.loc[start:].replace(0, np.nan).ffill().dropna(); say(f"[signal] changes between positive and negative z, zero or undefined weeks carried forward (decisions shared by all legs): {int((ch != ch.shift()).sum() - 1)}")
say("\n== 1. Performance (all weeks unless stated)")
say(f"{'':4s} {'ret%/yr':>8s} {'vol%':>6s} {'SR':>5s} {'90% CI':>13s} {'NW t':>5s} {'SR inv':>6s} {'%inv':>5s} {'maxDD%':>7s} {'skew':>5s} {'xkurt':>5s} {'pos':>4s} {'win%':>5s} {'wks/pos':>7s} {'long%':>5s} {'turn/yr':>7s} {'cost%/yr':>8s}")
for c in ["JP", "KR", "IN", "EW"]:
    r = P[c].values; bs = np.array([sr(r[b]) for b in B])
    if c == "EW":
        ww = W.mean(axis=1); pos = sum((positions(P[k], W[k]) for k in LEGS), []); turn = sum(W[k].diff().abs().sum() for k in LEGS) / 3
        inv = (W != 0).any(axis=1).mean(); longs = np.nan
    else:
        pos = positions(P[c], W[c]); turn = W[c].diff().abs().sum(); inv = (W[c] != 0).mean(); longs = (W[c] > 0).sum() / max((W[c] != 0).sum(), 1)
    yrs = len(r) / 52
    say(f"{c:4s} {r.mean()*5200:8.2f} {r.std()*np.sqrt(52)*100:6.2f} {sr(r):5.2f} [{np.percentile(bs,5):5.2f},{np.percentile(bs,95):5.2f}] {nw_t(r):5.2f} {sr_inv(r):6.2f} {inv*100:5.0f} {mdd(r)*100:7.2f} {skew(r):5.2f} {kurtosis(r):5.2f} {len(pos):4d} {np.mean([a>0 for _,a,_ in pos])*100:5.0f} {np.mean([n for *_,n in pos]):7.1f} {longs*100:5.0f} {turn/yrs:7.2f} {turn/yrs*4e-4*100:8.3f}")
for c in LEGS:
    pos = positions(P[c], W[c]); lp = sum(a for s, a, _ in pos if s > 0); sp = sum(a for s, a, _ in pos if s < 0)
    say(f"   {c}: P&L from long positions {lp*100:+.1f}%, from short positions {sp*100:+.1f}%; mean |weight| when invested {W[c][W[c]!=0].abs().mean():.2f}; buy-and-hold basket SR {sr(RET[c].loc[P.index].fillna(0)):.2f}")
r = P.EW.values; s_w = r.mean() / r.std(); g3, g4 = skew(r), kurtosis(r, fisher=False)
psr0 = norm.cdf(s_w * np.sqrt(len(r) - 1) / np.sqrt(1 - g3 * s_w + (g4 - 1) / 4 * s_w ** 2))
mintrl = 1 + (1 - g3 * s_w + (g4 - 1) / 4 * s_w ** 2) * (norm.ppf(.95) / s_w) ** 2
say(f"   EW probabilistic Sharpe P(SR>0) {psr0:.4f}; minimum track record for SR>0 at 95%: {mintrl:.0f} weeks ({mintrl/52:.1f} years)")
say(f"   EW scaled to 10% vol ex post: {r.mean()*52/(r.std()*np.sqrt(52))*10:.1f}%/yr, max drawdown {mdd(r/(r.std()*np.sqrt(52))*0.10)*100:.1f}%")
say("\n== 2. Correlations of weekly P&L (all weeks)")
say(P[["JP", "KR", "IN"]].corr().round(2).to_string())
say(f"   share of weeks two or three legs hold a position at the same time: {((W != 0).sum(axis=1) >= 2).mean():.0%}; same sign when both JP and KR invested: {(np.sign(W.JP) == np.sign(W.KR))[(W.JP != 0) & (W.KR != 0)].mean():.0%}")
say("\n== 3. Sub-periods (SR all weeks)")
half = P.index[len(P) // 2]
for lbl, m in [("first half", P.index < half), ("second half", P.index >= half), ("2014-2019", P.index.year <= 2019), ("2020-2026", P.index.year >= 2020), ("last 5 years", P.index >= P.index[-1] - pd.Timedelta(weeks=260))]:
    say(f"   {lbl:13s} " + "  ".join(f"{c} {sr(P[c][m]):5.2f}" for c in ["JP", "KR", "IN", "EW"]))
Y = (P.groupby(P.index.year).sum() * 100).round(1); say("   yearly returns %:\n" + Y.to_string())
say("\n== 4. Exposures: weekly EW and legs regressed on same-week returns (OLS, NW t)")
fac = pd.DataFrame({"Nikkei": cs.fwd("^N225"), "KOSPI": cs.fwd("^KS11"), "Nifty": cs.fwd("^NSEI"), "COPX": cs.fwd("COPX"),
                    "basketJP": RET["JP"], "basketKR": RET["KR"], "basketIN": RET["IN"]}).reindex(P.index)
def ols(y, X):
    m = y.notna() & X.notna().all(axis=1); y, X = y[m].values, X[m].values; X1 = np.column_stack([np.ones(len(X)), X])
    b = np.linalg.lstsq(X1, y, rcond=None)[0]; e = y - X1 @ b; n = len(y); L = 8
    XtXi = np.linalg.inv(X1.T @ X1); S = (X1 * e[:, None]).T @ (X1 * e[:, None]) / n
    for l in range(1, L + 1):
        G = (X1[l:] * e[l:, None]).T @ (X1[:-l] * e[:-l, None]) / n; S += (1 - l / (L + 1)) * (G + G.T)
    V = n * XtXi @ S @ XtXi; t = b / np.sqrt(np.diag(V)); r2 = 1 - e.var() / y.var(); return b, t, r2, n
for c, cols in [("EW", ["Nikkei", "KOSPI", "Nifty", "COPX"]), ("JP", ["Nikkei", "COPX", "basketJP"]), ("KR", ["KOSPI", "COPX", "basketKR"]), ("IN", ["Nifty", "COPX", "basketIN"])]:
    b, t, r2, n = ols(P[c], fac[cols])
    say(f"   {c}: alpha {b[0]*5200:+.2f}%/yr (t {t[0]:.2f}); " + ", ".join(f"{k} {bb:+.3f} (t {tt:.1f})" for k, bb, tt in zip(cols, b[1:], t[1:])) + f"; R2 {r2:.3f}, n {n}")
say("\n== 5. Robustness of the EW portfolio")
def ew_sr(x=x0, **kw):
    Q, Wq, _ = port(x, **kw); return sr(Q.EW.loc[P.index])
for c in [4e-4, 10e-4, 20e-4, 40e-4]: say(f"   cost {c*1e4:.0f} bp: SR {ew_sr(cost=c):.2f}")
for d in [1, 2, 3, 5]: say(f"   decision applied {d} week(s) after the Sunday status (base 1): SR {ew_sr(delay=d):.2f}")
NB = [(tr, sm, h) for tr in ["chg4", "chg8", "chg13"] for sm in [1, 4] for h in [4, 8, 13]]
vals = {nb: ew_sr(tr=nb[0], sm=nb[1], hold=nb[2]) for nb in NB}
say(f"   18 neighbouring settings (change 4/8/13, smoothing 1/4, hold 4/8/13): median SR {np.median(list(vals.values())):.2f}, min {min(vals.values()):.2f}, max {max(vals.values()):.2f}, positive {np.mean(np.array(list(vals.values()))>0):.0%}")
say("   " + "; ".join(f"{a}/{b}/{c} {v:.2f}" for (a, b, c), v in vals.items()))
rng2 = np.random.default_rng(29); PL = []
for sh in [int(rng2.integers(52, 520)) for _ in range(300)]:
    PL.append(ew_sr(pd.Series(np.roll(x0.values, sh), index=x0.index)))
PL = np.array(PL); real = sr(P.EW)
say(f"   joint time-shift placebo (whole signal rolled 52-520 weeks, same shift for all legs, 300 draws): median {np.nanmedian(PL):.2f}, 95th pct {np.nanpercentile(PL,95):.2f}, max {np.nanmax(PL):.2f}; share >= real {np.nanmean(PL>=real):.3f}")
YS = [ew_sr(pd.Series(np.roll(x0.values, 52 * k), index=x0.index)) for k in range(1, 13)]
say(f"   whole-year shifts (52k weeks, k=1..12, keeps seasonality): median {np.median(YS):.2f}, max {np.max(YS):.2f}")
st, k = cs.st, cs.k
def share_ids(ids):
    m = st.site_id.isin(ids); mk = k.site_id.isin(ids); g = k[mk].groupby("week_end")[["run", "cap"]].sum(); tot = st[m].groupby("week_end").cap.sum()
    return (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index))
three = ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]
s3 = share_ids(three).reindex(x0.index); say(f"   three-plant share rebuilt: corr with candidate signal {s3.corr(x0):.3f}, EW SR {ew_sr(s3):.2f}")
for drop in three: say(f"   without {drop}: EW SR {ew_sr(share_ids([i for i in three if i != drop]).reindex(x0.index)):.2f}")
for keep in three: say(f"   {keep} alone: EW SR {ew_sr(share_ids([keep]).reindex(x0.index)):.2f}")
P.to_csv(cs.OUTC + "three_country_weekly_pnl.csv"); (P.groupby(P.index.year).sum() * 100).round(2).to_csv(cs.OUTC + "three_country_yearly.csv")
(P.cumsum() * 100).iloc[::4].round(2).to_csv(cs.OUTC + "three_country_cum.csv")
open(cs.OUTC + "cable_quant_stats_summary.txt", "w").write("\n".join(lines) + "\n")
