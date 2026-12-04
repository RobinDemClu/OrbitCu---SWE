"""Idea 4 (4 Dec 2026, exploratory): apply the frozen rule, unchanged, to downstream copper-exposed firms that are
not cable makers, pre-registered in data/trading/ideas_4_universe.json before their prices were looked at.
Prices: any ticker of the list found in the project's weekly Yahoo files (pairs_search, cable_search, and
ideas_2026-12-04/yahoo_ideas4_weekly_logret.csv when it exists, same format: week_monday = Monday of the bar's week).
Output: ideas_2026-12-04/idea4_new_firms_summary.txt."""
import os, json, re, numpy as np, pandas as pd, ideas_common as c
say = c.Log("idea4_new_firms_summary.txt")
U = json.load(open(os.path.join(c.HERE, "..", "data", "trading", "ideas_4_universe.json")))
REPO = os.path.join(c.HERE, "..", "data", "trading", "ideas_2026-12-04", "yahoo_ideas4_weekly_adjclose.csv")
extra = pd.DataFrame()
if os.path.exists(REPO):
    A = pd.read_csv(REPO, parse_dates=["bar_date"]).set_index("bar_date").sort_index()
    A.index = A.index - pd.to_timedelta(A.index.weekday, unit="D")  # Monday of the bar's week
    A = A[~A.index.duplicated(keep="last")]
    extra = np.log(A).diff()
    # label check against the project's Nikkei series (same convention as the fixed cable files)
    if "^N225" in extra and "^N225" in c.cs.LR:
        j = pd.concat([extra["^N225"], c.cs.LR["^N225"]], axis=1).dropna()
        best = max(range(-2, 3), key=lambda k: pd.concat([extra["^N225"].shift(k), c.cs.LR["^N225"]], axis=1).dropna().corr().iloc[0, 1])
        print(f"[label check] corr with project Nikkei at shift 0: {j.corr().iloc[0,1]:.3f}; best shift {best} weeks")
        if best: extra = extra.shift(best)
def fwd(tk):
    if tk in c.cs.LR: return c.cs.fwd(tk)
    if tk in extra: return (np.exp(extra[tk]) - 1).shift(-1).reindex(c.idxW)
    return None
HOME = {".T": "^N225", ".KS": "^KS11", ".NS": "^NSEI"}
rows = []
for cat, d in U["categories"].items():
    for ctry, lst in d.items():
        for s in lst:
            tk = s.split()[0]; r = fwd(tk)
            rows.append(dict(cat=cat, ctry=ctry, tk=tk, label=s, have=r is not None and r.notna().sum() > 104))
R = pd.DataFrame(rows); say("Pre-registered firms and price availability:")
for _, x in R.iterrows(): say(f"  [{'x' if x.have else ' '}] {x.ctry} {x.label}")
ex = {}
for _, x in R[R.have].iterrows():
    h = fwd(HOME[[k for k in HOME if x.tk.endswith(k)][0]])
    ex[x.tk] = (fwd(x.tk) - h).loc["2013-01-01":].clip(-.5, .5).reindex(c.idxW)
def basket(tks):
    L = pd.concat([ex[t] for t in tks], axis=1); return L.mean(axis=1).where(L.notna().sum(axis=1) >= min(2, len(tks)))
say("\n== single names (frozen rule, vs home index; information only)")
for t in ex:
    p, w = c.run(c.x0, "JP", r=ex[t]); say(f"  {t:14s} SR {c.sr(p.loc[c.START:c.END]):5.2f}  (prices from {ex[t].first_valid_index():%Y-%m})")
groups = {}
for ctry in ["JP", "KR", "IN"]:
    tks = list(R[R.have & (R.ctry == ctry)].tk)
    if len(tks) >= 1: groups["country " + ctry] = tks
for cat in R.cat.unique():
    tks = list(R[R.have & (R.cat == cat)].tk)
    if len(tks) >= 2: groups["category " + cat] = tks
say("\n== baskets")
legs = {}
for g, tks in groups.items():
    r = basket(tks); p, w = c.run(c.x0, "JP", r=r); legs[g] = (r, p)
    say(f"  {g:62s} n={len(tks)} SR {c.sr(p.loc[c.START:c.END]):5.2f}")
cl = [g for g in groups if g.startswith("country")]
if cl:
    def pooled(x):
        return c.sr(pd.concat([c.run(x, "JP", r=legs[g][0])[0] for g in cl], axis=1).mean(axis=1).loc[c.START:c.END])
    real = pooled(c.x0); PL = c.placebo(pooled, 300)
    say(f"\n== pooled portfolio of the country baskets ({', '.join(cl)}): SR {real:.2f}; joint time-shift placebo median {np.nanmedian(PL):.2f}, p {np.nanmean(PL >= real):.3f}")
    Pc = c.P0.EW.loc[c.START:c.END]; Pn = pd.concat([legs[g][1] for g in cl], axis=1).mean(axis=1).loc[c.START:c.END]
    say(f"   correlation of weekly P&L with the cable portfolio {np.corrcoef(Pc, Pn)[0,1]:+.2f}; cable + new firms 50/50 SR {c.sr(0.5*Pc + 0.5*Pn):.2f} (cable alone {c.sr(Pc):.2f})")
say.save()
