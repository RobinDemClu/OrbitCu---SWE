"""Idea 2 (4 Dec 2026, exploratory): neutralise factors.
The Kenneth French Data Library cannot be reached from the project's environment, so style factors are built from
free weekly ETF and index series already in the project (data/trading/etf_search, pairs_search, cable_search):
  market = home index; cap-weighted market (TOPIX ETF 1306.T, KODEX 200 069500.KS, Nifty BeES); price-weighted tilt
  (Nikkei minus TOPIX); sector (TOPIX-17 Steel & Nonferrous 1623.T, the TSE sector of the three Japanese cable makers;
  Electric Appliances 1625.T; KODEX Steels & Materials 139240.KS, Heavy Industry 139230.KS; Nifty Infra BeES);
  copper (COPX); and the basket's own time-series momentum (sign of its past 26-week excess return).
Tests: (1) the frozen rule applied to each basket hedged with another instrument; (2) the frozen rule applied to the
basket's residual return after a rolling 104-week regression on the factors (betas known in advance);
(3) regression of the strategy's weekly P&L on factor returns and on factor-timing returns (sign(z) x factor).
Output: ideas_2026-12-04/idea2_factors_summary.txt."""
import numpy as np, pandas as pd, ideas_common as c
say = c.Log("idea2_factors_summary.txt")
f = c.fwd_any; W = c.WIN
P0 = c.P0; say(f"Base (frozen rule, home index hedge): {c.fmt(c.stats(P0))}")
H = {"JP": {"Nikkei 225 (frozen)": "^N225", "TOPIX ETF 1306.T": "1306.T", "Steel & Nonferrous 1623.T": "1623.T", "Electric Appliances 1625.T": "1625.T", "Machinery 1624.T": "1624.T"},
     "KR": {"KOSPI (frozen)": "^KS11", "KODEX 200 069500.KS": "069500.KS", "Steels & Materials 139240.KS": "139240.KS", "Heavy Industry 139230.KS": "139230.KS", "Construction 117700.KS": "117700.KS"},
     "IN": {"Nifty 50 (frozen)": "^NSEI", "Nifty BeES": "NIFTYBEES.NS", "Infrastructure BeES": "INFRABEES.NS", "CPSE ETF": "CPSEETF.NS"}}
say("\n== (1) frozen rule, basket hedged with another instrument (1:1)")
best = {}
for lg, hs in H.items():
    for n, tk in hs.items():
        r = c.leg(c.LEGS[lg], hedge=f(tk)); p, w = c.run(c.x0, lg, r=r)
        first = r.first_valid_index(); s = c.sr(p.loc[max(c.START, first):c.END])
        say(f"  {lg} vs {n:30s} SR {s:5.2f}  (hedge data from {first:%Y-%m}; basket-minus-hedge vol {r.loc[W].std()*np.sqrt(52)*100:4.1f}%/yr)")
# common period check for Japan (1623.T starts later?)
say("\n== (1b) portfolio with sector hedges (JP 1623.T, KR 139240.KS, IN INFRABEES) and with cap-weighted broad ETFs")
for lbl, hm in [("sector", {"JP": "1623.T", "KR": "139240.KS", "IN": "INFRABEES.NS"}), ("cap-weighted broad", {"JP": "1306.T", "KR": "069500.KS", "IN": "NIFTYBEES.NS"})]:
    rets = {lg: c.leg(c.LEGS[lg], hedge=f(t)) for lg, t in hm.items()}; P, _ = c.port(rets=rets); say(f"  {lbl:20s} {c.fmt(c.stats(P))}")
# beta-hedged against home index: rolling 104-week beta of each stock, known in advance
say("\n== (1c) beta-hedged against the home index (rolling 104-week beta per stock, lagged)")
def beta_leg(tks, hedge_fn):
    cols = []
    for t in tks:
        y = c.cs.fwd(t).loc["2013-01-01":].reindex(c.idxW); x = hedge_fn(t)
        b = (y.rolling(104, min_periods=52).cov(x) / x.rolling(104, min_periods=52).var()).shift(2)  # betas from returns already known
        cols.append((y - b * x).clip(-.5, .5))
    L = pd.concat(cols, axis=1); return L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
rets = {lg: beta_leg(c.LEGS[lg], lambda t: c.cs.fwd(c.cs.home(t)).reindex(c.idxW)) for lg in c.LEGS}
P, _ = c.port(rets=rets); say(f"  beta-hedged: {c.fmt(c.stats(P))}")
say("\n== (2) residual returns after a rolling 104-week regression of each basket (excess over home index) on factors")
FAC = {"JP": {"tilt Nikkei-TOPIX": f("^N225") - f("1306.T"), "sector 1623-Nikkei": f("1623.T") - f("^N225"), "elec 1625-Nikkei": f("1625.T") - f("^N225"), "COPX": f("COPX")},
       "KR": {"steel 139240-KOSPI": f("139240.KS") - f("^KS11"), "heavy 139230-KOSPI": f("139230.KS") - f("^KS11"), "COPX": f("COPX")},
       "IN": {"infra-Nifty": f("INFRABEES.NS") - f("^NSEI"), "COPX": f("COPX")}}
def resid(y, X, win=104):
    """y - X b, b from a rolling OLS on weeks ending two weeks earlier (no look-ahead)."""
    out = pd.Series(np.nan, index=y.index); Xv = X.values; yv = y.values
    for i in range(win, len(y)):
        lo = i - win - 2; hi = i - 2
        if lo < 0: continue
        Y, Z = yv[lo:hi], Xv[lo:hi]; m = ~np.isnan(Y) & ~np.isnan(Z).any(axis=1)
        if m.sum() < 52 or np.isnan(yv[i]) or np.isnan(Xv[i]).any(): continue
        Z1 = np.column_stack([np.ones(m.sum()), Z[m]]); b = np.linalg.lstsq(Z1, Y[m], rcond=None)[0]
        out.iloc[i] = yv[i] - Xv[i] @ b[1:]
    return out
rets = {}
for lg in c.LEGS:
    X = pd.DataFrame(FAC[lg]).reindex(c.idxW); rets[lg] = resid(c.RET[lg], X)
    p, w = c.run(c.x0, lg, r=rets[lg]); first = rets[lg].first_valid_index()
    p0, _ = c.run(c.x0, lg); 
    say(f"  {lg}: residual on {', '.join(FAC[lg])}: SR {c.sr(p.loc[max(first, c.START):c.END]):.2f} vs frozen {c.sr(p0.loc[max(first, c.START):c.END]):.2f} on the same weeks (from {first:%Y-%m})")
P, _ = c.port(rets=rets); first = max(r.first_valid_index() for r in rets.values())
say(f"  portfolio of residual legs, from {first:%Y-%m}: EW {c.sr(P.EW.loc[first:c.END]):.2f} vs frozen {c.sr(P0.EW.loc[first:c.END]):.2f}")
say("\n== (3) regression of the strategy's weekly P&L on factor returns (OLS, Newey-West t, 8 lags)")
def ols(y, X):
    d = pd.concat([y.rename("y"), X], axis=1).loc[W].dropna(); yv, Xv = d.y.values, d.drop(columns="y").values
    X1 = np.column_stack([np.ones(len(Xv)), Xv]); b = np.linalg.lstsq(X1, yv, rcond=None)[0]; e = yv - X1 @ b; n = len(yv)
    Xi = np.linalg.inv(X1.T @ X1); S = (X1 * e[:, None]).T @ (X1 * e[:, None]) / n
    for l in range(1, 9):
        G = (X1[l:] * e[l:, None]).T @ (X1[:-l] * e[:-l, None]) / n; S += (1 - l / 9) * (G + G.T)
    V = n * Xi @ S @ Xi; t = b / np.sqrt(np.diag(V)); return b, t, 1 - e.var() / yv.var(), n, list(d.columns[1:])
def mom_strategy(r, L=26):
    """Basket time-series momentum: sign of past L-week excess return, 1-week lag, same vol target."""
    s = np.sign(r.shift(1).rolling(L, min_periods=L // 2).sum()); vol = c.T.past_vol(r)
    return (s * (0.10 / vol)).clip(-1, 1) * r
for lg in c.LEGS:
    X = pd.DataFrame(FAC[lg]).reindex(c.idxW); X["basket momentum 26w"] = mom_strategy(c.RET[lg]); X["basket"] = c.RET[lg]
    b, t, r2, n, cols = ols(P0[lg], X)
    say(f"  {lg}: alpha {b[0]*5200:+.2f}%/yr (t {t[0]:.2f}); " + ", ".join(f"{k} {bb:+.3f} (t {tt:.1f})" for k, bb, tt in zip(cols, b[1:], t[1:])) + f"; R2 {r2:.3f}, n {n}")
# factor timing: would the same sign(z) applied to each factor earn money? (i.e. is the signal timing a style factor?)
say("\n== (3b) does sign(z) time the factors themselves? frozen rule applied to each factor return (SR, all weeks)")
for lg in c.LEGS:
    for k, v in FAC[lg].items():
        p, w = c.run(c.x0, lg, r=v.reindex(c.idxW)); say(f"  {lg} factor {k:22s} SR {c.sr(p.loc[W]):5.2f}")
    p, w = c.run(c.x0, lg, r=mom_strategy(c.RET[lg])); say(f"  {lg} basket momentum 26w      SR {c.sr(p.loc[W]):5.2f}")
# correlation of position with the basket's past return: is the signal a momentum proxy?
for lg in c.LEGS:
    _, w = c.run(c.x0, lg); past = c.RET[lg].shift(1).rolling(26, min_periods=13).sum()
    m = (w != 0) & past.notna(); say(f"  {lg}: corr(position, basket past 26w return) {np.corrcoef(w[m], past[m])[0,1]:+.2f}; same sign {np.mean(np.sign(w[m]) == np.sign(past[m])):.0%}")
say.save()
