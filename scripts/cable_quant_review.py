"""Checks asked in the review of the quant note (2 Dec 2026): survivorship bias of the cable-maker baskets,
decision-period statistics by leg, portfolio position statistics, fixed-membership portfolio.
Exploratory, not in the report. Reuses the definitions of cable_quant_stats.py.
Usage: CABLE_WORK=<dir> python cable_quant_review.py"""
import os, itertools, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
src = open(os.path.join(HERE, "cable_quant_stats.py")).read().split('say(f"[sample]')[0]
exec(compile(src, "cable_quant_stats_defs", "exec"))
lines = []
def say(s=""): print(s, flush=True); lines.append(s)
idx = P.index
say(f"[sample] {len(P)} weeks {idx[0]:%Y-%m-%d} to {idx[-1]:%Y-%m-%d}; EW SR {sr(P.EW):.2f}")

say("\n== 1. Decision periods by leg (P&L summed over each period of constant direction of z)")
zd = np.sign(T.to_trade_dates(ps.transforms(x0)["chg8"].rolling(4, min_periods=1).mean(), 1).reindex(idxW)).loc[idx].replace(0, np.nan).ffill()
dec = (zd != zd.shift()).cumsum()
for c in ["JP", "KR", "IN", "EW"]:
    g = P[c].groupby(dec.values).sum(); g = g[g != 0]
    say(f"   {c}: {len(g)} periods, mean {g.mean()*100:.2f}%, t {g.mean()/g.std()*np.sqrt(len(g)):.2f}, share positive {np.mean(g>0):.0%}")

say("\n== 2. Portfolio positions (all legs pooled)")
pos = [q for c in LEGS for q in positions(P[c], W[c])]
say(f"   {len(pos)} positions, long {np.mean([q[0] > 0 for q in pos]):.0%}, mean length {np.mean([q[2] for q in pos]):.1f} weeks, gaining {np.mean([q[1] > 0 for q in pos]):.0%}")

say("\n== 3. Fixed membership (stocks priced since 2013) for every leg and the portfolio")
FIX = {"JP": ["5801.T", "5802.T", "5803.T"], "KR": ["001440.KS", "000500.KS", "006260.KS"], "IN": ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS"]}
for c, t in FIX.items(): add(c + "_fx", t)
F = pd.DataFrame({c: run(x0, c + "_fx")[0].loc[idx] for c in FIX}); F["EW"] = F.mean(axis=1)
for c in F: say(f"   {c}: SR {sr(F[c]):.2f}, 2014-19 {sr(F[c][:'2019']):.2f}, 2020-26 {sr(F[c]['2020':]):.2f}")
say(f"   reference (actual baskets): " + ", ".join(f"{c} {sr(P[c]):.2f} ({sr(P[c][:'2019']):.2f} / {sr(P[c]['2020':]):.2f})" for c in ["JP", "KR", "IN", "EW"]))

say("\n== 4. Survivorship bias")
say("   (a) analytic bound: the bias raises the basket's mean excess return; the strategy earns it only through its average weight")
for c in LEGS:
    mw = W[c].mean(); say(f"   {c}: mean weight {mw:+.4f}; a survivorship premium of 5 / 10 %/yr on the basket adds {mw*5:+.3f} / {mw*10:+.3f} %/yr to a {P[c].mean()*5200:.2f} %/yr leg")
say("   (b) baskets widened to every other listed cable maker with prices (younger listings enter when priced)")
WIDE = {"JP": FIX["JP"] + ["5805.T"], "KR": LEGS["KR"] + ["103590.KS", "006340.KS", "012800.KS"],
        "IN": LEGS["IN"] + ["RRKABEL.NS", "PARACABLES.NS", "DYCL.NS", "HPL.NS", "APARINDS.NS"]}
for c, t in WIDE.items(): add(c + "_wide", t)
Wd = pd.DataFrame({c: run(x0, c + "_wide")[0].loc[idx] for c in WIDE}); Wd["EW"] = Wd.mean(axis=1)
say("   " + ", ".join(f"{c} {sr(Wd[c]):.2f}" for c in Wd) + f" (stocks: JP {len(WIDE['JP'])}, KR {len(WIDE['KR'])}, IN {len(WIDE['IN'])})")
say("   (c) leave one stock out (portfolio SR, each stock of each leg dropped in turn)")
loo = []
for c, tks in LEGS.items():
    for t in tks:
        add("_loo", [u for u in tks if u != t]); q = P.copy(); q[c] = run(x0, "_loo")[0].loc[idx]; v = sr(q[["JP", "KR", "IN"]].mean(axis=1)); loo.append(v)
        say(f"   without {t}: {v:.2f}")
say(f"   range {min(loo):.2f} to {max(loo):.2f}")
say("   (d) random half-baskets: two stocks drawn per leg from the widened baskets, 500 draws")
rg = np.random.default_rng(11); RS = []
for _ in range(500):
    q = {}
    for c, tks in WIDE.items():
        add("_rnd", list(rg.choice(tks, 2, replace=False))); q[c] = run(x0, "_rnd")[0].loc[idx]
    RS.append(sr(pd.DataFrame(q).mean(axis=1)))
RS = np.array(RS); say(f"   portfolio SR: median {np.nanmedian(RS):.2f}, 5th pct {np.nanpercentile(RS,5):.2f}, 95th pct {np.nanpercentile(RS,95):.2f}, share > 0 {np.mean(RS>0):.0%}")
open(cs.OUTC + "cable_quant_review_summary.txt", "w").write("\n".join(lines) + "\n")
