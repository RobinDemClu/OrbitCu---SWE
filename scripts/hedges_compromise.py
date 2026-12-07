"""Compromise hedge test (7 Dec 2026, exploratory): beta-neutral hedge for Japan and Korea, 1:1 for India, as defined in
data/trading/hedges_2026-12-07/compromise_hedge_definition.json before the combined result was computed.
Compared with the frozen hedge (three legs 1:1) and with all three legs beta-hedged. Reports Sharpe, drawdown, volatility,
market exposure of the P&L, behaviour in the worst market weeks, hedge-ratio turnover and a placebo p.
Output: <shared data>/trading/hedges_2026-12-07/compromise_summary.txt."""
import os, sys, numpy as np, pandas as pd
sys.argv = [sys.argv[0]]
src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "hedges_compare.py")).read().split("# ------------------------------------------------------------------ evaluation")[0]
exec(src)
say = c.Log("compromise_summary.txt")
REF = {"JP": "^N225", "KR": "^KS11", "IN": "^NSEI"}
LEG = {}
for lg in REF:
    h = fwd(REF[lg]); LEG[(lg, "1:1")] = ratio1(lg, h); LEG[(lg, "beta")] = beta_leg(lg, h, win=104)
VERS = {"frozen (1:1 all)": {"JP": "1:1", "KR": "1:1", "IN": "1:1"},
        "compromise (beta JP+KR, 1:1 IN)": {"JP": "beta", "KR": "beta", "IN": "1:1"},
        "beta all three": {"JP": "beta", "KR": "beta", "IN": "beta"}}
W = slice(START, END)
mkt = pd.concat([fwd(REF[lg]) for lg in REF], axis=1).mean(axis=1).loc[W]
worst = mkt <= mkt.quantile(0.10)
def ew_of(picks, x=None):
    x = c.x0 if x is None else x; ps, ws = {}, {}
    for lg, k in picks.items():
        p, w = c.run(x, lg, r=LEG[(lg, k)]); ps[lg], ws[lg] = p, w
    return pd.DataFrame(ps), pd.DataFrame(ws)
say(f"Compromise hedge test, window {START:%Y-%m-%d} .. {END:%Y-%m-%d}")
for name, picks in VERS.items():
    P, Wt = ew_of(picks); e = P.mean(axis=1).loc[W]
    say(f"\n== {name}")
    say(f"  EW Sharpe {c.sr(e):.2f}; legs " + ", ".join(f"{lg} {c.sr(P[lg].loc[W]):.2f}" for lg in P) +
        f"; return {e.mean()*52*100:.2f} %/yr; vol {e.std()*np.sqrt(52)*100:.2f} %/yr; max drawdown {c.mdd(e.values)*100:.2f} %; worst week {e.min()*100:+.2f} %")
    ok = e.notna() & mkt.notna(); b = np.cov(e[ok], mkt[ok])[0, 1] / mkt[ok].var()
    say(f"  EW P&L vs equal-weight of the three indices: beta {b:+.4f}, corr {np.corrcoef(e[ok], mkt[ok])[0,1]:+.3f}; "
        f"10 % worst index weeks: mean {e[worst].mean()*100:+.3f} %/week, std {e[worst].std()*100:.3f} % (all weeks: mean {e.mean()*100:+.3f}, std {e.std()*100:.3f})")
    for lg in P:
        pl = P[lg].loc[W]; m = fwd(REF[lg]).loc[W]; w = Wt[lg].loc[W]; on = w != 0
        rr = LEG[(lg, picks[lg])].loc[W]; o2 = rr.notna() & m.notna()
        bb = np.cov(rr[o2], m[o2])[0, 1] / m[o2].var()
        # conditional exposure: regression of leg P&L on sign(w) x index, i.e. market exposure in the direction of the position
        x = (np.sign(w) * m)[on]; y = pl[on]; o3 = x.notna() & y.notna()
        cb = np.cov(y[o3], x[o3])[0, 1] / x[o3].var(); cc = np.corrcoef(y[o3], x[o3])[0, 1]
        w5 = m <= m.quantile(0.05)
        say(f"  {lg}: hedged-basket beta to {REF[lg]} {bb:+.2f}; P&L on sign(position) x index: beta {cb:+.4f}, corr {cc:+.2f}; "
            f"P&L std in 5 % worst index weeks {pl[w5].std()*100:.3f} % vs all {pl.std()*100:.3f} %; worst week {pl.min()*100:+.2f} %; max DD {c.mdd(pl.values)*100:.2f} %")
    for lg in ("JP", "KR"):
        if picks[lg] != "beta": continue
        bs = pd.concat([roll_beta(y, fwd(REF[lg]), win=104) for y in STK[lg].values()], axis=1).mean(axis=1).loc[W]
        say(f"  {lg} average stock beta used: mean {bs.mean():.2f}, range {bs.min():.2f}..{bs.max():.2f}; mean weekly change {bs.diff().abs().mean():.3f}")
    say("  halves: " + ", ".join(f"{a[:4]}-{b_[:4]} {c.sr(e.loc[a:b_]):.2f}" for a, b_ in [("2014-08-01", "2020-06-30"), ("2020-07-01", "2026-12-31")]))
    g = np.random.default_rng(29); sims = []
    for _ in range(300):
        xs = pd.Series(np.roll(c.x0.values, int(g.integers(52, 520))), index=c.x0.index)
        sims.append(c.sr(ew_of(picks, xs)[0].mean(axis=1).loc[W]))
    say(f"  placebo p {(np.sum(np.array(sims) >= c.sr(e)) + 1) / 301:.3f} (300 time shifts; placebo median {np.median(sims):.2f})")
say.save()
