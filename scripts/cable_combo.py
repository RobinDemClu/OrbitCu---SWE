"""Combinations of the cable-maker pairs (exploratory, not in the report, 2 Dec 2026).
1. Japanese rule with only the large new Chilean smelters added: strength vs number of positions;
   scaled positions (size of the change matters) as an alternative to the sign.
2. Correlations between the Japan, Korea and India pairs.
3. Equal-weight portfolios of the three pairs: Sharpe, halves, last 5 years, positions, worst fall, 40 bp costs,
   and a joint placebo (the same time shift applied to the signal of every leg).
Usage: CABLE_WORK=<dir> python cable_combo.py"""
import os, sys, importlib.util, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("cs", os.path.join(HERE, "cable_search.py")); cs = importlib.util.module_from_spec(spec); spec.loader.exec_module(cs)
idxW, shs, SIG, RET, share, T, ps = cs.idxW, cs.shs, cs.SIG, cs.RET, cs.share, cs.T, cs.ps
lines = []
def say(s): print(s, flush=True); lines.append(s)
def add(name, tks):
    L = pd.concat([(cs.fwd(t) - cs.fwd(cs.home(t))).loc["2013-01-01":].clip(-.5, .5).reindex(idxW) for t in tks], axis=1)
    RET[name] = L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
add("JP3", ["5801.T", "5802.T", "5803.T"]); add("KR", ["001440.KS", "000500.KS", "229640.KS", "006260.KS"])
add("IN", ["KEI.NS", "FINCABLES.NS", "HAVELLS.NS", "UNIVCABLES.NS", "POLYCAB.NS"])
def pnl(x, inst, pos="sign", cost=4e-4, hold=8):
    z = ps.transforms(x)["chg8"].rolling(4, min_periods=1).mean(); zt = T.to_trade_dates(z, 1).reindex(idxW).values
    raw = np.sign(zt) if pos == "sign" else np.clip(zt / 2, -1, 1); raw = np.where(np.isnan(zt), np.nan, raw)
    raw = pd.Series(raw).rolling(hold, min_periods=1).mean().values
    r = RET[inst]; vol = T.past_vol(r).values
    w = np.nan_to_num(np.clip(np.nan_to_num(raw) * (0.10 / vol), -1, 1)); w[~r.notna().values] = 0
    return w * r.fillna(0).values - cost * np.abs(np.diff(w, prepend=0)), w
def positions(w, since=None):
    s = np.sign(np.round(w, 6)); start = (s != 0) & (s != np.roll(s, 1)); g = np.cumsum(start)
    return start, g
def stats(p, w):
    start, g = positions(w); d = pd.DataFrame({"p": p, "g": g, "s": np.sign(np.round(w, 6))})[np.sign(np.round(w, 6)) != 0]
    pos = d.groupby("g").p.sum(); yrs = (idxW[-1] - idxW[np.argmax(w != 0)]).days / 365.25
    L5 = idxW >= pd.Timestamp("2021-12-01")
    return dict(sharpe=shs(p), h1=shs(p[idxW < "2020"]), h2=shs(p[idxW >= "2020"]), y5=shs(p[L5]), n_pos=len(pos), per_year=len(pos) / yrs, win=float((pos > 0).mean()))
def roll(x, sh): return pd.Series(np.roll(x.values, sh), index=x.index)
rng = np.random.default_rng(5); SH = [int(rng.integers(52, 400)) for _ in range(300)]
OLD = ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]
# ------------------------------------------------------------------------------------------- 1
say("== 1. Japanese cable makers (JP3): which Chilean smelters, and sign vs scaled positions")
VAR = {"3 candidate plants": OLD, "+ Altonorte (290 kt)": OLD + ["CL-ALTONORTE"], "+ Altonorte, Potrerillos": OLD + ["CL-ALTONORTE", "CL-POTRERILLOS"],
       "+ Altonorte, Chagres": OLD + ["CL-ALTONORTE", "CL-CHAGRES"], "+ Altonorte, Chagres, Potrerillos (3 largest)": OLD + ["CL-ALTONORTE", "CL-CHAGRES", "CL-POTRERILLOS"],
       "all 8": OLD + ["CL-ALTONORTE", "CL-CHAGRES", "CL-POTRERILLOS", "CL-VENTANAS", "CL-PAIPOTE"]}
for n, ids in VAR.items():
    x = share(ids=ids)
    for pos in ["sign", "scaled"]:
        p, w = pnl(x, "JP3", pos); s = stats(p, w)
        pl = np.array([shs(pnl(roll(x, sh), "JP3", pos)[0]) for sh in SH[:200]])
        say(f"  {n:46s} {pos:6s} Sharpe {s['sharpe']:5.2f} (halves {s['h1']:5.2f}/{s['h2']:5.2f}, 5y {s['y5']:5.2f}) placebo p {np.nanmean(pl >= s['sharpe']):.3f} | "
            f"{s['n_pos']:3d} positions ({s['per_year']:.1f}/yr), {s['win']:.0%} gaining")
# ------------------------------------------------------------------------------------------- 2
say("\n== 2. Correlations of weekly results (candidate signal, sign rule)")
x = SIG["Americas (candidate)"]; P = {k: pnl(x, k)[0] for k in ["JP3", "KR", "IN"]}
D = pd.DataFrame(P, index=idxW); L5 = idxW >= pd.Timestamp("2021-12-01")
for lbl, msk in [("whole period, weeks where both trade", None), ("last 5 years", L5)]:
    d = D if msk is None else D[msk]
    say(f"  {lbl}:\n" + d.replace(0, np.nan).corr().round(2).to_string())
say("  correlation of the underlying baskets (no signal): \n" + pd.DataFrame({k: RET[k] for k in ["JP3", "KR", "IN"]}).corr().round(2).to_string())
# ------------------------------------------------------------------------------------------- 3
say("\n== 3. Equal-weight portfolios")
SIGS = {"Americas": SIG["Americas (candidate)"], "Americas + Altonorte": share(ids=OLD + ["CL-ALTONORTE"]),
        "3 largest added": share(ids=VAR["+ Altonorte, Chagres, Potrerillos (3 largest)"]), "all 8": share(ids=VAR["all 8"])}
PORT = {"JP": ["JP3"], "JP+KR": ["JP3", "KR"], "JP+IN": ["JP3", "IN"], "JP+KR+IN": ["JP3", "KR", "IN"]}
def port(xs, legs, pos="sign", cost=4e-4):
    out = [pnl(xs, l, pos, cost) for l in legs]; p = np.mean([o[0] for o in out], 0); return p, out
for sn, xs in SIGS.items():
    for pn, legs in PORT.items():
        for pos in ["sign", "scaled"]:
            p, out = port(xs, legs, pos); pc = port(xs, legs, pos, 40e-4)[0]
            npos = sum(stats(o[0], o[1])["n_pos"] for o in out); win = np.mean([stats(o[0], o[1])["win"] for o in out])
            cum = np.cumsum(p); dd = float((cum - np.maximum.accumulate(cum)).min())
            pl = np.array([shs(port(roll(xs, sh), legs, pos)[0]) for sh in SH[:200]])
            say(f"  {sn:22s} {pn:9s} {pos:6s} Sharpe {shs(p):5.2f} (halves {shs(p[idxW < '2020']):5.2f}/{shs(p[idxW >= '2020']):5.2f}, 5y {shs(p[L5]):5.2f}, 40bp {shs(pc):5.2f}) "
                f"placebo p {np.nanmean(pl >= shs(p)):.3f} | {npos} positions, {win:.0%} gaining, worst fall {dd:.1%}, {np.mean(p[p != 0]) * 52:.1%}/yr")
open(cs.OUTC + "cable_combo_summary.txt", "w").write("\n".join(lines) + "\n")
