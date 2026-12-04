"""Margin channel test (4 Dec 2026, exploratory). Hypothesis and expected signs were written BEFORE the test was run.
Hypothesis: a restart (or running) of the Chilean/Peruvian plants makes physical copper more available in Asia; cable
makers pass metal costs to customers with a lag, so their margins improve in the quarter of the change or the next one;
stops do the opposite. Data: stand-alone quarterly results of Furukawa Electric, Sumitomo Electric, Fujikura and SWCC,
FY2013Q1-FY2026Q2, as first published in their kessan tanshin (TDnet PDFs via irbank),
data/trading/ideas_2026-12-04/japan_cable_quarterly.csv.
Pre-registered tests (one primary, two secondary):
  primary   : pooled Spearman, across the 4 companies, between the quarter's mean sign(z) (trade-dated weeks inside the
              quarter) and the change in operating margin vs the same quarter a year earlier. Expected sign: positive.
  secondary : same with the previous quarter's mean sign(z) (one-quarter lag); same with gross margin.
  p-values  : 500 joint time-shift placebos of the satellite signal (52-520 weeks), one-sided.
Output: ideas_2026-12-04/idea7_margins_summary.txt."""
import os, numpy as np, pandas as pd, ideas_common as c
from scipy.stats import spearmanr
say = c.Log("idea7_margins_summary.txt")
Q = pd.read_csv(os.path.join(c.HERE, "..", "data", "trading", "ideas_2026-12-04", "japan_cable_quarterly.csv"), parse_dates=["period_end", "publish_date"])
Q["q"] = Q.period_end.dt.to_period("Q"); Q = Q.sort_values(["ticker", "q"])
Q["om"] = Q.operating_income / Q.net_sales; Q["gm"] = Q.gross_profit / Q.net_sales
for m in ["om", "gm"]: Q["d_" + m] = Q.groupby("ticker")[m].diff(4)
def qsig(x):
    z = c.zscore(x); s = np.sign(c.T.to_trade_dates(z, 1).reindex(c.idxW))
    return s.groupby(s.index.to_period("Q")).mean()
def stat(x, var="d_om", lag=0):
    s = qsig(x).shift(lag); d = Q[["q", var]].assign(s=Q.q.map(s)).dropna()
    return spearmanr(d.s, d[var])[0], len(d)
say(f"quarters per company with a margin change: {Q.dropna(subset=['d_om']).groupby('ticker').size().to_dict()}")
g = np.random.default_rng(17); shifts = [int(g.integers(52, 520)) for _ in range(500)]
for lbl, var, lag in [("PRIMARY  operating margin, same quarter", "d_om", 0), ("secondary operating margin, next quarter", "d_om", 1),
                      ("secondary gross margin, same quarter", "d_gm", 0), ("extra     gross margin, next quarter", "d_gm", 1)]:
    r, n = stat(c.x0, var, lag)
    PL = np.array([stat(pd.Series(np.roll(c.x0.values, sh), index=c.x0.index), var, lag)[0] for sh in shifts])
    say(f"  {lbl:44s} Spearman {r:+.3f} (n {n}); placebo median {np.nanmedian(PL):+.3f}, one-sided p {np.nanmean(PL >= r):.3f}")
# per company, primary
s0 = qsig(c.x0)
for t, h in Q.groupby("ticker"):
    d = h.assign(s=h.q.map(s0)).dropna(subset=["s", "d_om"]); r = spearmanr(d.s, d.d_om)[0]
    up, dn = d[d.s > 0.25].d_om.mean(), d[d.s < -0.25].d_om.mean()
    say(f"  {t}: Spearman {r:+.2f}; margin change in mostly-long quarters {up*100:+.2f} pts (n {(d.s>0.25).sum()}), mostly-short {dn*100:+.2f} pts (n {(d.s<-0.25).sum()})")
say.save()
