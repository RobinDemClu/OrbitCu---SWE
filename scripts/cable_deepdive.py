"""Follow-up of cable_search.py (exploratory, not in the report, 2 Dec 2026):
A. why adding the new Chilean smelters weakens the Japanese candidate (integrated vs custom smelters);
B. the Korean cable makers as a second candidate: checks of the same kind as for the Japanese rule;
C. India, and every pair, on the last five years only.
Usage: CABLE_WORK=<dir> python cable_deepdive.py"""
import os, sys, importlib.util, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("cs", os.path.join(HERE, "cable_search.py")); cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
idxW, pnl, shs, SIG, RET, share = cs.idxW, cs.pnl, cs.shs, cs.SIG, cs.RET, cs.share
def roll(x, sh): return pd.Series(np.roll(x.values, sh), index=x.index)
lines = []
def say(s): print(s, flush=True); lines.append(s)
def add(name, tks):
    legs = []
    for tk in tks:
        r = (cs.fwd(tk) - cs.fwd(cs.home(tk))).loc["2013-01-01":].clip(-0.5, 0.5).reindex(idxW); RET[tk] = r; legs.append(r)
    L = pd.concat(legs, axis=1); RET[name] = L.mean(axis=1).where(L.notna().sum(axis=1) >= min(2, len(tks)))
add("JP3", ["5801.T", "5802.T", "5803.T"])
add("KR untouched", ["103590.KS", "006340.KS", "012800.KS", "103140.KS"])
add("IN all cables", ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS", "RRKABEL.NS", "PARACABLES.NS", "DYCL.NS", "HPL.NS", "APARINDS.NS"])
rng = np.random.default_rng(11); SH = [int(rng.integers(52, 400)) for _ in range(300)]
def pval(x, inst, mask=None, shifts=SH):
    real = shs(pnl(x, inst)[0][mask] if mask is not None else pnl(x, inst)[0])
    pl = np.array([shs(pnl(roll(x, sh), inst)[0][mask] if mask is not None else pnl(roll(x, sh), inst)[0]) for sh in shifts])
    return real, float(np.nanmean(pl >= real))
OLD = ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]
INTEG = ["CL-POTRERILLOS", "CL-CHAGRES"]          # smelt the concentrate of their owner's own mines
CUSTOM = ["CL-ALTONORTE", "CL-VENTANAS", "CL-PAIPOTE"]  # buy concentrate from other miners (custom smelters)
# ----------------------------------------------------------------------------------------- A
say("== A. Japanese cable makers (Furukawa, Sumitomo Electric, Fujikura = JP3) and the Chilean smelters")
G = {"3 candidate plants (Chuqui, Caletones, Ilo)": OLD, "+ 2 integrated (Potrerillos, Chagres)": OLD + INTEG,
     "+ 3 custom (Altonorte, Ventanas, Paipote)": OLD + CUSTOM, "all 8": OLD + INTEG + CUSTOM,
     "2 integrated only": INTEG, "3 custom only": CUSTOM}
for n in ["CL-POTRERILLOS", "CL-CHAGRES", "CL-ALTONORTE", "CL-VENTANAS", "CL-PAIPOTE"]: G[f"3 candidate + {n}"] = OLD + [n]
for n, ids in G.items():
    x = share(ids=ids); p, w = pnl(x, "JP3")
    say(f"  {n:45s} Sharpe {shs(p):5.2f} (2013-19 {shs(p[idxW < '2020']):5.2f}, 2020-26 {shs(p[idxW >= '2020']):5.2f}), {x.round(3).diff().abs().gt(0).sum():3d} status changes")
cand = pnl(SIG["Americas (candidate)"], "JP3")[0]
for n, ids in [("3 custom only", CUSTOM), ("2 integrated only", INTEG)]:
    p = pnl(share(ids=ids), "JP3")[0]; m = (p != 0) & (cand != 0)
    say(f"  correlation of '{n}' with the candidate: {np.corrcoef(p[m], cand[m])[0, 1]:.2f}")
st = cs.st; c = st[st.site_id.isin(OLD + INTEG + CUSTOM)].pivot_table(index="week_end", columns="site_id", values="status", aggfunc="first")
run = (c == "running").astype(float).where(c != "unknown")
say("  weekly status correlation between plants (running = 1):\n" + run.corr().round(2).to_string())
say("  share of weeks unknown: " + ", ".join(f"{k} {v:.0%}" for k, v in (c == "unknown").mean().items()))
# ----------------------------------------------------------------------------------------- B
say("\n== B. Korean cable makers (Taihan, Gaon, LS Eco Energy, LS Corp)")
KR = "basket Korea"
for sname in ["Americas (candidate)", "Chile+Peru, 8 plants"]:
    x = SIG[sname]; p, w = pnl(x, KR); r, pv = pval(x, KR)
    say(f"[{sname}] Sharpe {r:.2f}, placebo p {pv:.3f}; 2013-19 {shs(p[idxW < '2020']):.2f}, 2020-26 {shs(p[idxW >= '2020']):.2f}")
    yr = pd.Series(p, index=idxW); ys = yr[yr != 0].groupby(yr[yr != 0].index.year).apply(lambda q: q.mean() / q.std() * np.sqrt(52) if len(q) > 10 else np.nan)
    say("   by year: " + ", ".join(f"{y} {v:.1f}" for y, v in ys.items()))
    s_ = np.sign(np.round(w, 6)); seg = (s_ != np.roll(s_, 1)).cumsum(); pos = pd.DataFrame({"s": s_, "p": p, "g": seg})[s_ != 0].groupby("g").agg(s=("s", "first"), p=("p", "sum"))
    say(f"   {len(pos)} positions, {int((pos.p > 0).sum())} gaining; long {int((pos.s > 0).sum())} ({pos.p[pos.s > 0].sum():+.1%}), short {int((pos.s < 0).sum())} ({pos.p[pos.s < 0].sum():+.1%})")
    grid = [shs(pnl(x, KR, tr, sm, h)[0]) for tr in ["chg4", "chg8", "chg13"] for sm in [1, 4] for h in [4, 8, 13, 17, 26]]
    say(f"   neighbouring settings positive: {np.mean(np.array(grid) > 0):.0%} of {len(grid)} (median {np.median(grid):.2f})")
    say("   holding period: " + ", ".join(f"{h} w {shs(pnl(x, KR, hold=h)[0]):.2f}" for h in [1, 4, 8, 13, 17, 26]))
    say("   traded later: " + ", ".join(f"+{l} w {shs(pnl(x.shift(l), KR)[0]):.2f}" for l in [1, 2, 4]))
    pc = p - 36e-4 * np.abs(np.diff(w, prepend=0)); say(f"   costs 40 bp instead of 4: Sharpe {shs(pc):.2f}")
    yshift = [52 * k for k in range(1, 8)] + [-52 * k for k in range(1, 6)]
    yp = [shs(pnl(roll(x, sh), KR)[0]) for sh in yshift]; say(f"   signal moved by whole years (keeps the season): median {np.median(yp):.2f}, max {np.max(yp):.2f}")
    for tk in ["001440.KS", "000500.KS", "229640.KS", "006260.KS", "103590.KS", "006340.KS", "012800.KS", "103140.KS", "KR untouched"]:
        r, pv = pval(x, tk, shifts=SH[:150]); say(f"   {tk:12s} Sharpe {r:5.2f} placebo p {pv:.3f}")
bh = RET[KR].dropna(); say(f"  buying the Korean basket against KOSPI always: Sharpe {bh.mean() / bh.std() * np.sqrt(52):.2f}")
x = SIG["Americas (candidate)"]
for n in OLD:
    ids = [i for i in OLD if i != n]; say(f"  without {n}: Sharpe {shs(pnl(share(ids=ids), KR)[0]):.2f}")
for n, ids in [("3 candidate plants", OLD), ("+ 2 integrated", OLD + INTEG), ("3 custom only", CUSTOM), ("2 integrated only", INTEG)]:
    say(f"  Korea with {n}: Sharpe {shs(pnl(share(ids=ids), KR)[0]):.2f}")
pk = pnl(x, KR)[0]; pj = pnl(x, "JP3")[0]; m = (pk != 0) & (pj != 0)
say(f"  Korea vs Japan pair: correlation {np.corrcoef(pk[m], pj[m])[0, 1]:.2f}; half each: Sharpe {shs((pk + pj) / 2):.2f} (Japan alone {shs(pj):.2f}, Korea alone {shs(pk):.2f})")
# ----------------------------------------------------------------------------------------- C
L5 = idxW >= pd.Timestamp("2021-12-01")
say("\n== C. Last five years only (Dec 2021 - Nov 2026), placebo on the same window")
for sname in ["Americas (candidate)", "Chile+Peru, 8 plants"]:
    for inst in ["JP3", "basket Korea", "basket India", "IN all cables", "basket Europe", "basket China", "basket Taiwan", "basket Indonesia",
                 "KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS", "PARACABLES.NS", "HPL.NS", "APARINDS.NS", "RRKABEL.NS", "DYCL.NS"]:
        p, w = pnl(SIG[sname], inst); r, pv = pval(SIG[sname], inst, L5, SH[:200])
        npos = cs.n_positions(np.where(L5, w, 0))
        say(f"  {sname:22s} {inst:14s} 5y Sharpe {r:5.2f} placebo p {pv:.3f} positions {npos:3d} | whole period {shs(p):5.2f}")
open(cs.OUTC + "cable_deepdive_summary.txt", "w").write("\n".join(lines) + "\n")
