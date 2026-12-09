"""Figures of the cable-maker quant note that are not produced by cable_quant_stats.py / cable_quant_extra.py /
cable_quant_review.py: concentration of the gains, volatility and notional, Taihan suspension, status-threshold grid,
bootstrap checkpoint and drawdown-trigger probabilities, current drawdown, stress windows at pilot size, capacity
(weekly trade per name), position caps, as-traded configuration, Universal Cables. Rule unchanged (ideas_common.py).
OLD_LABELS=1 rebuilds the figures with 229640.KS and POLYCAB.NS one week late, as before the 9 Dec 2026 fix,
so that each figure can be checked against the earlier note.
Usage: python cable_note_figures.py   Output: <data>/trading/cable_search/cable_note_figures[_old]_summary.txt"""
import os, numpy as np, pandas as pd
import ideas_common as c
OLD = os.environ.get("OLD_LABELS") == "1"
cs, ps, T, idxW, RET = c.cs, c.ps, c.T, c.idxW, c.RET
if OLD:
    for tk in ["229640.KS", "POLYCAB.NS"]: cs.LR[tk] = cs.LR[tk].shift(1)
    for k, v in c.LEGS.items(): RET[k] = c.leg(v)
LEGS = ["JP", "KR", "IN"]
P, W = c.port(); WIN = c.WIN; P, W = P.loc[WIN], W.loc[WIN]
out = []
def say(s=""): print(s, flush=True); out.append(str(s))
sr = c.sr
say(f"[base] " + c.fmt({k: sr(P[k]) for k in LEGS + ['EW']}))
# ---------------------------------------------------------------- concentration of gains
for k in LEGS + ["EW"]:
    p = P[k]; top = p.nlargest(5); bot = p.nsmallest(5)
    say(f"[best5] {k}: five best weeks {top.sum() / p.sum():.0%} of total; SR without them {sr(p.drop(top.index)):.2f}; without best and worst five {sr(p.drop(top.index).drop(bot.index)):.2f}")
# ---------------------------------------------------------------- vol and notional
inv = (W.abs() > 1e-9).any(axis=1)
say(f"[vol] EW all weeks {P.EW.std() * np.sqrt(52):.2%}, invested weeks {P.EW[inv].std() * np.sqrt(52):.2%}")
gross = W.abs().sum(axis=1) * 2 / 3
say(f"[notional] gross both sides x NAV: mean {gross.mean():.2f}, mean invested {gross[inv].mean():.2f}, peak {gross.max():.2f}")
cum = P.EW.cumsum(); dd = cum - cum.cummax()
say(f"[drawdown] max {dd.min():.2%} ({dd.idxmin():%Y-%m-%d}); current {dd.iloc[-1]:.2%}, peak {cum.idxmax():%Y-%m-%d}; at x1.35 {1.35 * dd.iloc[-1]:.2%}")
# ---------------------------------------------------------------- Taihan suspension, clip
r = cs.LR["001440.KS"]; z = (r == 0).astype(int); runs = z.groupby((z == 0).cumsum()).cumsum()
end = runs.idxmax(); n = int(runs.max()); susp = r.index[(r.index > end - pd.Timedelta(weeks=n)) & (r.index <= end)]
LRm = cs.LR.copy(); LRm.loc[susp, "001440.KS"] = np.nan
def leg_from(LRx, tks, clip=True):
    f = lambda tk: (np.exp(LRx[tk]) - 1).shift(-1).reindex(idxW)
    L = pd.concat([(f(t) - f(cs.home(t))).loc["2013-01-01":].pipe(lambda s: s.clip(-.5, .5) if clip else s).reindex(idxW) for t in tks], axis=1)
    return L.mean(axis=1).where(L.notna().sum(axis=1) >= min(2, len(tks)))
Pt, _ = c.port(rets={"KR": leg_from(LRm, c.LEGS["KR"])})
say(f"[taihan] {n} zero weeks ending {end:%Y-%m-%d} masked: KR {sr(Pt.KR.loc[WIN]):.2f}, EW {sr(Pt.EW.loc[WIN]):.2f}")
Pn, _ = c.port(rets={k: leg_from(cs.LR, v, clip=False) for k, v in c.LEGS.items()})
say(f"[clip] without the 50 % clip: EW {sr(Pn.EW.loc[WIN]):.2f}")
# ---------------------------------------------------------------- status threshold grid (cut x min_ref, carry 4)
S = ps.st[ps.st.site_id.isin(["CL-CHUQUI", "CL-CALETONES", "PE-ILO"])].copy()
def share_with(cut, mr, carry=4):
    rows = []
    for sid, d in S.groupby("site_id"):
        d = d.sort_values("week_end"); raw = np.where((d.ref < mr) | d.r.isna(), "unknown", np.where(d.r < cut, "stopped", "running"))
        rows.append(d.assign(status=pd.Series(raw, index=d.index).where(raw != "unknown").ffill(limit=carry).fillna("unknown").values))
    s = pd.concat(rows); k = s[s.status != "unknown"].assign(run=lambda q: (q.status == "running") * q.cap)
    g = k.groupby("week_end")[["run", "cap"]].sum(); tot = s.groupby("week_end").cap.sum()
    return (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index)).reindex(c.x0.index)
grid = {}
for mr in [0.2, 0.3, 0.4]:
    for cut in [0.5, 0.55, 0.6, 0.65, 0.7]:
        Pg, _ = c.port(x=share_with(cut, mr)); grid[(mr, cut)] = (sr(Pg.EW.loc[WIN]), sr(Pg.JP.loc[WIN]))
    say(f"[grid] min ref {mr}: " + ", ".join(f"cut {cut} {grid[(mr, cut)][0]:.2f}/{grid[(mr, cut)][1]:.2f}" for cut in [0.5, 0.55, 0.6, 0.65, 0.7]))
v = np.array([g[0] for g in grid.values()])
say(f"[grid] all {len(v)}: positive {(v > 0).sum()}, median {np.median(v):.2f}, range {v.min():.2f} to {v.max():.2f}; cut +-0.1 at min ref 0.3: {grid[(0.3, 0.5)][0]:.2f} to {max(grid[(0.3, 0.7)][0], grid[(0.3, 0.65)][0]):.2f}"
    f" (cuts 0.5/0.55/0.65/0.7: {grid[(0.3, 0.5)][0]:.2f} {grid[(0.3, 0.55)][0]:.2f} {grid[(0.3, 0.65)][0]:.2f} {grid[(0.3, 0.7)][0]:.2f})")
# ---------------------------------------------------------------- bootstrap checkpoints (Sharpe condition only)
rng = np.random.default_rng(3)
def boot_idx(n, length, L=8):
    i = rng.integers(n); idx = []
    while len(idx) < length:
        idx.append(i); i = rng.integers(n) if rng.random() < 1 / L else (i + 1) % n
    return np.array(idx)
x = P.EW.values; mu, sd = x.mean(), x.std()
def rescaled(target, base=x):
    return base - base.mean() + target * base.std() / np.sqrt(52)
def obs_sr(y): return y.mean() / y.std() * np.sqrt(52) if y.std() > 0 else 0
IDX2 = [boot_idx(len(x), 104) for _ in range(4000)]; IDX4 = [boot_idx(len(x), 208) for _ in range(4000)]
for tgt in [1.0, 0.6, 0.0]:
    y = rescaled(tgt); s2 = np.array([obs_sr(y[i]) for i in IDX2]); s4 = np.array([obs_sr(y[i]) for i in IDX4])
    say(f"[checkpoint] true SR {tgt}: 2y P(SR>0.5) {np.mean(s2 > 0.5):.0%}, P(SR<=0) {np.mean(s2 <= 0):.0%}; 4y P(>0.5) {np.mean(s4 > 0.5):.0%}, P(0.2-0.5) {np.mean((s4 > 0.2) & (s4 <= 0.5)):.0%}, P(<=0.2) {np.mean(s4 <= 0.2):.0%}")
# drawdown at natural scale, 2 years, rescaled to SR 0.6: P(DD <= current max)
y = rescaled(0.6); mdd_nat = dd.min()
pdd = np.mean([(np.cumsum(y[i]) - np.maximum.accumulate(np.cumsum(y[i]))).min() <= mdd_nat for i in IDX2])
say(f"[drawdown] P(2-year drawdown <= {mdd_nat:.2%}) at true SR 0.6: {pdd:.0%}")
# drawdown triggers at pilot scale: invested-only weeks scaled to 5 % vol, and all weeks x1.35
xi = P.EW[inv].values
for name, base, scale in [("invested throughout", xi, 0.05 / (xi.std() * np.sqrt(52))), ("with flat spells", x, 1.35)]:
    IDXb = [boot_idx(len(base), 104) for _ in range(4000)]
    for tgt in [0.6, 0.0]:
        y = rescaled(tgt, base) * scale
        mdds = np.array([(np.cumsum(y[i]) - np.maximum.accumulate(np.cumsum(y[i]))).min() for i in IDXb])
        say(f"[triggers] {name}, true SR {tgt}: P(DD<=-7%) {np.mean(mdds <= -.07):.0%}, <=-10% {np.mean(mdds <= -.10):.0%}, <=-12.5% {np.mean(mdds <= -.125):.0%}")
# ---------------------------------------------------------------- stress windows at pilot size (full vol-target weight, no clip)
say("[stress] worst windows, pilot x1.35, leg at full vol-target weight, % of NAV (dated by last week)")
for k in LEGS:
    r = leg_from(cs.LR, c.LEGS[k], clip=False); rc = RET[k]; vol = T.past_vol(rc)
    wf = (0.10 / vol).clip(upper=1) * 1.35 / 3
    for side, sgn in [("long", 1), ("short", -1)]:
        txt = []
        for L in (4, 8):
            s = (sgn * wf * r).rolling(L).sum().loc[WIN]
            txt.append(f"{L}w {100 * s.min():.1f} (to {s.idxmin():%Y-%m-%d})")
        say(f"   {k} against a {side}: " + "; ".join(txt))
    if k == "KR":
        s = (-wf * r).loc[WIN]; say(f"   KR worst single week against a short {100 * s.min():.1f} ({s.idxmin():%Y-%m-%d})")
for L in (4, 8):
    leg_w = {k: (P[k].rolling(L).sum() / 3 * 1.35).min() for k in LEGS}
    say(f"[realised] worst {L}-week loss at pilot size, % NAV: " + ", ".join(f"{k} {100 * v:.1f}" for k, v in leg_w.items()) + f", EW {100 * (P.EW.rolling(L).sum() * 1.35).min():.1f} (to {(P.EW.rolling(L).sum()).idxmin():%Y-%m-%d})")
# ---------------------------------------------------------------- capacity: weekly trade per name, % of sleeve, pilot x1.35
for k in LEGS:
    dw = W[k].diff().abs() * 1.35 / 3 / len(c.LEGS[k])
    say(f"[trade] {k}: per-name weekly trade, % of sleeve: 99th pct {100 * dw.quantile(.99):.1f}, largest {100 * dw.max():.1f}")
Wk = W.KR.clip(-0.2 * 3 / 1.35, 0.2 * 3 / 1.35); dwk = Wk.diff().abs() * 1.35 / 3 / 4  # long-side gross w x 1.35/3 <= 20 % of sleeve
say(f"[trade] KR with the leg cap (gross <= 20 % of sleeve): 99th pct {100 * dwk.quantile(.99):.1f}, largest {100 * dwk.max():.1f}")
# ---------------------------------------------------------------- position caps at pilot scale
capn = {"JP": 0.10, "KR": 0.07, "IN": 0.07}; invk = {k: (W[k].abs() > 1e-9) for k in LEGS}
Wc = W.copy()
for k in LEGS:
    lim = capn[k] * 3 * len(c.LEGS[k]) / 1.35            # per-name cap expressed as a leg weight
    bn = int((W[k].abs() > lim + 1e-12).sum())
    if k == "KR":
        lk = 0.2 * 3 / 1.35                                  # Korean leg: long-side gross w x 1.35/3 <= 20 % of sleeve
        say(f"[caps] KR leg gross cap binding in {int((W[k].abs() > lk + 1e-12).sum())} of {int(inv.sum())} invested weeks (|w| {lk:.3f})")
        lim = min(lim, lk)
    Wc[k] = W[k].clip(-lim, lim)
    say(f"[caps] {k}: per-name cap binding in {bn} of {int(inv.sum())} invested weeks; applied leg limit |w| {lim:.3f}")
Pc = pd.DataFrame({k: Wc[k] * RET[k].loc[WIN].fillna(0) - 4e-4 * Wc[k].diff().abs().fillna(0) for k in LEGS}); Pc["EW"] = Pc.mean(axis=1)
say(f"[caps] portfolio with all caps {sr(Pc.EW):.2f} (" + c.fmt({k: sr(Pc[k]) for k in LEGS}) + ")")
# ---------------------------------------------------------------- Universal Cables
tks = [t for t in c.LEGS["IN"] if t != "UNIVCABLES.NS"]
Pu, _ = c.port(rets={"IN": c.leg(tks)}); say(f"[universal] without Universal Cables: IN {sr(Pu.IN.loc[WIN]):.2f}, EW {sr(Pu.EW.loc[WIN]):.2f}")
# ---------------------------------------------------------------- momentum correlation and current weights
lastw = W.index[-1]; say(f"[position] {lastw:%Y-%m-%d}: " + ", ".join(f"{k} {W.loc[lastw, k]:.3f}" for k in LEGS))
# ---------------------------------------------------------------- Universal Cables traded one week late (spread over the next week)
_P, _W = c.port(); _w = _W["IN"]
_cols = {t: (cs.fwd(t) - cs.fwd(cs.home(t))).loc["2013-01-01":].clip(-.5, .5).reindex(c.idxW) for t in c.LEGS["IN"]}
_L = pd.DataFrame(_cols); _n = _L.notna().sum(axis=1); _ok = _n >= 2
_wk = pd.DataFrame({t: (_w.shift(1) if t == "UNIVCABLES.NS" else _w) for t in _L}, index=_L.index)
_pin = ((_wk * _L.fillna(0)).sum(axis=1) / _n).where(_ok, 0) - 4e-4 * _w.diff().abs().fillna(0)
_Pl = _P.copy(); _Pl["IN"] = _pin; _Pl["EW"] = _Pl[list(LEGS)].mean(axis=1)
say(f"[universal] Universal Cables traded one week late: IN {sr(_Pl.IN.loc[WIN]):.2f}, EW {sr(_Pl.EW.loc[WIN]):.2f}")
open(ps.D + "trading/cable_search/" + ("cable_note_figures_old_summary.txt" if OLD else "cable_note_figures_summary.txt"), "w").write("\n".join(out) + "\n")
