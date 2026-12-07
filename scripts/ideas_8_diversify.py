"""Idea 8 (7 Dec 2026, exploratory): diversify the smelter signal with other integrated smelters (captive mines)
outside Chile and Peru, chosen beforehand in data/trading/ideas_8_universe.json (committed before any test).
Tests T1-T5 of that file on the JP/KR/IN cable portfolio with the frozen construction (chg8, smooth 4, sign,
hold 8, 10 % vol target, 4 bp) and a joint time-shift placebo. The frozen rule, report and quant note are untouched.
Output: data/trading/ideas_8_2026-12-07/ (summary, weekly P&L, per-plant table)."""
import os, json, numpy as np, pandas as pd, ideas_common as c
OUT = c.ps.D + "trading/ideas_8_2026-12-07/"; os.makedirs(OUT, exist_ok=True)
c.OUT = OUT; say = c.Log("idea8_diversify_summary.txt")
U = json.load(open(os.path.join(c.HERE, "..", "data", "trading", "ideas_8_universe.json")))
BASE = ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]; PRIM = list(U["primary_set"]); BORD = list(U["borderline_set_robustness_only"])
st = c.cs.st.copy()
st = st[~((st.site_id == "AU-MOUNTISA") & (st.week_end > "2025-06-30"))]  # own mines closed July 2025 (pre-registered)
k = st[st.status != "unknown"].assign(run=lambda z: (z.status == "running") * z.cap)
def share(ids):
    g = k[k.site_id.isin(ids)].groupby("week_end")[["run", "cap"]].sum(); tot = st[st.site_id.isin(ids)].groupby("week_end").cap.sum()
    return (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index)).reindex(c.x0.index)
xb = share(BASE); say(f"check: rebuilt base share = frozen signal: max abs diff {np.nanmax(np.abs(xb - c.x0)):.2e}")
def npos(W): s = np.sign(np.round(W.JP.loc[c.WIN].values, 6)); return int(((s != 0) & (s != np.roll(s, 1))).sum())
half = c.WIN[len(c.WIN) // 2]
def line(n, P, W, ref=None):
    s = c.stats(P); t = f"  {n:44s} {c.fmt(s)}  halves EW {c.sr(P.EW.loc[c.START:half]):.2f}/{c.sr(P.EW.loc[half:c.END]):.2f}  positions {npos(W):3d}"
    t += f"  maxDD EW {c.mdd(P.EW.loc[c.WIN])*100:5.1f}%"
    if ref is not None: t += f"  diff vs base t(NW) {c.nw_t((P.EW - ref.EW).loc[c.WIN]):5.2f}"
    say(t); return s["EW"]
def blend_z(xa, xe):
    za, ze = np.sign(c.zscore(xa)), np.sign(c.zscore(xe))
    return pd.concat([za, ze], axis=1).mean(axis=1)  # one side undefined -> the other alone; both undefined -> NaN
def run_blend(xa, xe): return c.port(z=blend_z(xa, xe), posfn=lambda v: v)
G = np.random.default_rng(29); SHIFTS = G.integers(52, 520, 300)
def roll(x, sh): return pd.Series(np.roll(x.values, int(sh)), index=x.index)
def placebo(fn, real, name):
    pl = np.array([fn(sh) for sh in SHIFTS]); p = np.nanmean(pl >= real)
    say(f"     placebo ({len(pl)} joint time shifts) {name}: real {real:.2f}, median {np.nanmedian(pl):.2f}, 95th pct {np.nanpercentile(pl, 95):.2f}, p {p:.3f}")
    return p
P0, W0 = c.P0, c.W0
say(f"Base window {c.START:%Y-%m-%d} .. {c.END:%Y-%m-%d} ({len(c.WIN)} weeks)")
say("\n== sets")
for nm, ids in [("base", BASE), ("primary extension", PRIM), ("borderline", BORD)]:
    s = st[st.site_id.isin(ids)].groupby("site_id").agg(cap=("cap", "first"), known=("status", lambda x: (x != "unknown").mean()), stopped=("status", lambda x: (x == "stopped").mean()))
    say(f"  {nm}: {s.cap.sum():.0f} kt; " + ", ".join(f"{i} {r.cap:.0f} kt (known {r.known:.0%}, stopped {r.stopped:.0%})" for i, r in s.iterrows()))
xe = share(PRIM); xeb = share(PRIM + BORD); xp = share(BASE + PRIM); xpb = share(BASE + PRIM + BORD)
for nm, x in [("extension", xe), ("extension + borderline", xeb), ("pooled base + extension", xp)]:
    say(f"  signal {nm}: {x.notna().sum()} weeks defined; corr level with base {x.corr(xb):.2f}; corr of z-score with base z {c.zscore(x).corr(c.zscore(xb)):.2f}; same sign {np.mean(np.sign(c.zscore(x)) == np.sign(c.zscore(xb))):.0%}")
R = {}
say("\n== results (EW = equal-weight JP/KR/IN portfolio)")
R["base"] = line("base (frozen rule, 3 plants)", P0, W0)
P1, W1 = c.port(xe); R["T1"] = line("T1 extension alone (7 plants)", P1, W1, P0)
p1 = placebo(lambda sh: c.sr(c.port(roll(xe, sh))[0].EW.loc[c.WIN]), R["T1"], "T1")
P2, W2 = c.port(xp); R["T2"] = line("T2 pooled share (3 + 7 plants)", P2, W2, P0)
p2 = placebo(lambda sh: c.sr(c.port(roll(xp, sh))[0].EW.loc[c.WIN]), R["T2"], "T2")
P3, W3 = run_blend(xb, xe); R["T3"] = line("T3 blend 1/2 base + 1/2 extension", P3, W3, P0)
p3 = placebo(lambda sh: c.sr(run_blend(roll(xb, sh), roll(xe, sh))[0].EW.loc[c.WIN]), R["T3"], "T3")
pb = placebo(lambda sh: c.sr(c.port(roll(xb, sh))[0].EW.loc[c.WIN]), R["base"], "base (same draws)")
say("\n== T4 robustness: primary + borderline (11 plants)")
P4a, W4a = c.port(xeb); R["T4 ext"] = line("T4a extension + borderline alone", P4a, W4a, P0)
placebo(lambda sh: c.sr(c.port(roll(xeb, sh))[0].EW.loc[c.WIN]), R["T4 ext"], "T4a")
P4b, W4b = run_blend(xb, xeb); R["T4 blend"] = line("T4b blend base + (ext + borderline)", P4b, W4b, P0)
placebo(lambda sh: c.sr(run_blend(roll(xb, sh), roll(xeb, sh))[0].EW.loc[c.WIN]), R["T4 blend"], "T4b")
P4c, W4c = c.port(xpb); line("T4c pooled share 3 + 11 plants", P4c, W4c, P0)
say("\n== extension by region (information only)")
for nm, ids in [("KGHM Poland (Glogow+Legnica)", ["PL-GLOGOW", "PL-LEGNICA"]), ("Russia+Iran (Norilsk, Sarcheshmeh)", ["RU-NORILSK-CU", "IR-SARCHESHMEH"]),
                ("Olympic Dam + Miami + Kansanshi", ["AU-OLYMPICDAM", "US-MIAMI", "ZM-KANSANSHI"]), ("extension without KGHM", [i for i in PRIM if not i.startswith("PL-")])]:
    P, W = c.port(share(ids)); line(nm, P, W)
say("\n== T5 each plant alone (information only, not used for selection)")
rows = []
for sid in BASE + PRIM + BORD:
    x = share([sid]); P, W = c.port(x); s = c.stats(P)
    rows.append(dict(site=sid, group="base" if sid in BASE else "primary" if sid in PRIM else "borderline", **{k: round(v, 2) for k, v in s.items()}, positions=npos(W)))
T5 = pd.DataFrame(rows); T5.to_csv(OUT + "idea8_per_plant.csv", index=False); say(T5.to_string(index=False))
say(f"  primary plants with EW > 0: {(T5[T5.group=='primary'].EW > 0).sum()} of {len(PRIM)}; borderline: {(T5[T5.group=='borderline'].EW > 0).sum()} of {len(BORD)}")
say("\n== decisions: are the new positions independent of the base ones?")
sb, se = np.sign(W0.JP.loc[c.WIN].round(6)), np.sign(W1.JP.loc[c.WIN].round(6))
m = (sb != 0) & (se != 0); say(f"  weeks both in a position: {m.mean():.0%}; same direction when both in: {(sb[m] == se[m]).mean():.0%}; base in, extension flat: {((sb != 0) & (se == 0)).mean():.0%}; extension in, base flat: {((sb == 0) & (se != 0)).mean():.0%}")
say(f"  P&L correlation T1 vs base (EW, weekly): {P1.EW.loc[c.WIN].corr(P0.EW.loc[c.WIN]):.2f}")
fl = c.WIN[(np.sign(W0.JP.loc[c.WIN].round(6)) == 0).values]
say(f"  weeks with no base position ({len(fl)} of {len(c.WIN)}, incl. 2017-2018): T1 EW Sharpe on those weeks {c.sr(P1.EW.loc[fl]):.2f}, mean {P1.EW.loc[fl].mean()*52*100:.1f} %/yr")
say("\n== verdict against the pre-registered criteria")
say(f"  T1 extension alone: EW {R['T1']:.2f}, p {p1:.3f} -> {'PASS' if R['T1'] > 0.3 and p1 < 0.10 else 'FAIL'} (needs > 0.3 and p < 0.10)")
for t, P, W, p in [("T2", P2, W2, p2), ("T3", P3, W3, p3)]:
    tt = c.nw_t((P.EW - P0.EW).loc[c.WIN]); ok = p < 0.05 and npos(W) > npos(W0) and tt > -1
    say(f"  {t}: EW {R[t]:.2f}, p {p:.3f}, positions {npos(W)} vs {npos(W0)}, diff t {tt:.2f} -> {'PASS' if ok else 'FAIL'}")
pd.DataFrame({"base": P0.EW, "T1_extension": P1.EW, "T2_pooled": P2.EW, "T3_blend": P3.EW}).loc[c.WIN].to_csv(OUT + "idea8_weekly_pnl_ew.csv")
pd.DataFrame({"base": xb, "extension": xe, "pooled": xp, "extension_borderline": xeb}).to_csv(OUT + "idea8_signals.csv")
say.save()
