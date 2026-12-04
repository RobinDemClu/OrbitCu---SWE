"""Idea 1 (4 Dec 2026, exploratory): check the mechanism with physical data.
Free sources reachable: Cochilco monthly mine production by company and division, 2014 to Sep 2026
(cochilco.cl 'produccion-de-cobre-mina-por-empresa-mensual.xlsx', saved in ideas_2026-12-04/raw/), and METI monthly
Japanese blister and electrolytic copper output 2021-2025 already in the project (activity_index/official_stats.csv).
Japanese customs imports by origin (e-Stat) and cable makers' margins could not be fetched from the project
environment (see the summary).
(a) Do the smelter stops seen by satellite coincide with lower mine output at the owner's divisions?
    Chuquicamata smelter <-> Codelco Norte (Chuquicamata + Radomiro Tomic + Ministro Hales); Caletones <-> El Teniente.
    Ilo (Southern Peru) has no monthly public figure here.
(b) Does published Codelco output, used like the satellite signal, trade the cable makers? (8-week change of the
    monthly output of the two divisions mapped to weeks, available 60 days after the month ends, frozen transform,
    sign, hold, sizing and costs.)
(c) Does the three-plant running share lead Japanese smelter output (METI), as the concentrate story implies?
Output: ideas_2026-12-04/idea1_physical_summary.txt."""
import numpy as np, pandas as pd, ideas_common as c
from scipy.stats import spearmanr, pearsonr
say = c.Log("idea1_physical_summary.txt")
v = pd.read_excel(c.OUT + "raw/cochilco_produccion_cobre_mina_por_empresa_mensual_2026-12-04.xlsx", header=None)
hdr = [str(h).strip() for h in v.iloc[6]]; v = v.iloc[7:].copy(); v.columns = hdr
v = v[v["mes-año"].map(lambda d: hasattr(d, "month"))].copy(); v.index = pd.to_datetime(v["mes-año"]).dt.to_period("M")
v = v.drop(columns="mes-año").apply(pd.to_numeric, errors="coerce"); v = v[v["Total Codelco"].notna() & (v["Total Codelco"] > 0)]
say(f"Cochilco monthly mine output: {v.index[0]} to {v.index[-1]} ({len(v)} months)")
mine = pd.DataFrame({"Norte": v["Chuqui y R.Tomic"] + v["Ministro Hales"], "Teniente": v["El Teniente"], "Codelco": v["Total Codelco"], "Chile": v["TOTAL CHILE"]})
# satellite: monthly share of weeks running per plant (weeks with known status)
st = c.cs.st; st = st[st.site_id.isin(["CL-CHUQUI", "CL-CALETONES", "PE-ILO"])].copy(); st["m"] = st.week_end.dt.to_period("M")
kn = st[st.status != "unknown"]; run = kn.assign(r=(kn.status == "running")).groupby(["site_id", "m"]).r.mean().unstack(0)
say("\n== (a) smelter running (satellite) vs owner's mine output, monthly")
def yoy_dev(s): return s / s.rolling(12, min_periods=9).mean().shift(1) - 1  # month vs trailing 12-month average
for sid, col in [("CL-CHUQUI", "Norte"), ("CL-CALETONES", "Teniente")]:
    d = pd.concat([run[sid].rename("run"), yoy_dev(mine[col]).rename("dev")], axis=1).dropna()
    r1, p1 = spearmanr(d.run, d.dev)
    stop = d.run < 0.5
    say(f"  {sid} vs {col}: {len(d)} months; Spearman(running share, output vs trailing 12m) {r1:+.2f} (p {p1:.3f});"
        f" output deviation in months mostly stopped ({stop.sum()}) {d.dev[stop].mean()*100:+.1f}% vs running {d.dev[~stop].mean()*100:+.1f}%")
    for lag in [1, 2, 3]:
        dd = pd.concat([run[sid].rename("run"), yoy_dev(mine[col]).shift(-lag).rename("dev")], axis=1).dropna()
        say(f"     output {lag} month(s) later: Spearman {spearmanr(dd.run, dd.dev)[0]:+.2f} (p {spearmanr(dd.run, dd.dev)[1]:.3f})")
# combined
x_m = c.x0.groupby(c.x0.index.to_period("M")).mean()
for col in ["Norte", "Teniente", "Codelco", "Chile"]:
    d = pd.concat([x_m.rename("s"), yoy_dev(mine[col]).rename("dev")], axis=1).dropna()
    say(f"  three-plant share vs {col:8s} output: Spearman {spearmanr(d.s, d.dev)[0]:+.2f} (p {spearmanr(d.s, d.dev)[1]:.3f}), n {len(d)}")
say("\n== (b) published Codelco output used as the signal (available 60 days after month end)")
def weekly_from_monthly(s, lag_days=60):
    s = s.copy(); s.index = (s.index.to_timestamp(how="end").normalize() + pd.Timedelta(days=lag_days)); s = s.sort_index()
    # convert to the satellite calendar (Sunday week ends); the frozen trade-date shift adds 8 days more, so remove them here
    wk = c.x0.index; out = s.reindex(wk + pd.Timedelta(days=8), method="ffill")  # value known on the trading Monday
    return pd.Series(out.values, index=wk)
res = {}
for col in ["Norte", "Teniente", "Norte+Teniente", "Codelco"]:
    s = mine["Norte"] + mine["Teniente"] if col == "Norte+Teniente" else mine[col]
    s = s / s.rolling(12, min_periods=9).mean()  # remove level/trend, keep monthly shortfalls
    xw = weekly_from_monthly(s).reindex(c.x0.index)
    P, W = c.port(xw); res[col] = c.stats(P)
    say(f"  {col:15s} {c.fmt(res[col])}  (corr of weekly signal with satellite share {xw.corr(c.x0):+.2f})")
    if col in ("Norte+Teniente", "Codelco"):
        g = np.random.default_rng(5); real = res[col]["EW"]
        PL = np.array([c.sr(c.port(pd.Series(np.roll(xw.values, int(g.integers(52, 400))), index=xw.index))[0].EW.loc[c.WIN]) for _ in range(200)])
        say(f"     time-shift placebo (200): median {np.nanmedian(PL):.2f}, p {np.nanmean(PL >= real):.3f}")
say(f"  frozen satellite signal on the same rule: {c.fmt(c.stats(c.P0))}")
say("\n== (c) three-plant share vs Japanese smelter output (METI, 2021-2025)")
o = pd.read_csv(c.ps.D + "activity_index/official_stats.csv"); o = o[o.source == "METI"]
for met in ["blister_copper_output", "electrolytic_copper_output"]:
    y = o[o.metric == met].set_index(pd.PeriodIndex(o[o.metric == met].period, freq="M")).value.astype(float)
    yd = y / y.rolling(12, min_periods=6).mean().shift(1) - 1
    for lag in [0, 1, 2, 3, 4, 6]:
        d = pd.concat([x_m.rename("s"), yd.shift(-lag).rename("y")], axis=1).dropna()
        if len(d) > 20: say(f"  {met:28s} {lag} month(s) after: Spearman {spearmanr(d.s, d.y)[0]:+.2f} (p {spearmanr(d.s, d.y)[1]:.3f}), n {len(d)}")
say.save()

say("\n== (d) Japanese imports of copper concentrate (HS 2603.00, Japan Customs, monthly 2012-01 to 2026-10)")
import os
imp = pd.read_csv(os.path.join(c.HERE, "..", "data", "trading", "ideas_2026-12-04", "japan_imports_hs2603_monthly.csv"))
imp["m"] = pd.PeriodIndex(imp.month.astype(str).str[:7], freq="M")
q = imp.pivot_table(index="m", columns="country", values="quantity", aggfunc="sum").fillna(0)
cols = {k: [col for col in q if k.lower() in col.lower()] for k in ["Chile", "Peru", "TOTAL"]}
say(f"  countries matched: {cols}")
cp = q[cols["Chile"]].sum(axis=1) + q[cols["Peru"]].sum(axis=1); tot = q[cols["TOTAL"]].sum(axis=1)
say(f"  Chile+Peru share of total imports {cp.sum()/tot.sum():.0%}")
for lbl, y in [("Chile+Peru", cp), ("Chile", q[cols["Chile"]].sum(axis=1)), ("Peru", q[cols["Peru"]].sum(axis=1)), ("Total", tot), ("Chile+Peru share of total", cp / tot)]:
    yd = y / y.rolling(12, min_periods=9).mean().shift(1) - 1
    out = []
    for lag in [0, 1, 2, 3, 4, 6]:
        d = pd.concat([x_m.rename("s"), yd.shift(-lag).rename("y")], axis=1).dropna(); r, p = spearmanr(d.s, d.y); out.append(f"{lag}m {r:+.2f} (p {p:.2f})")
    say(f"  three-plant share vs {lbl:26s} imports k months later: " + ", ".join(out))
# months with a Chuquicamata or Ilo stop: imports from Chile / Peru over the next 1-3 months
for sid, ctry in [("CL-CHUQUI", "Chile"), ("PE-ILO", "Peru"), ("CL-CALETONES", "Chile")]:
    y = q[cols[ctry]].sum(axis=1); yd = y / y.rolling(12, min_periods=9).mean().shift(1) - 1
    nxt = (yd.shift(-1) + yd.shift(-2) + yd.shift(-3)) / 3
    d = pd.concat([run[sid].rename("run"), nxt.rename("y")], axis=1).dropna(); stp = d.run < 0.5
    say(f"  {sid}: months mostly stopped {stp.sum():3d}; {ctry} imports next 3 months {d.y[stp].mean()*100:+.1f}% vs {d.y[~stp].mean()*100:+.1f}% otherwise")
# Codelco mine output -> Japanese imports from Chile
yc = q[cols["Chile"]].sum(axis=1); ycd = yc / yc.rolling(12, min_periods=9).mean().shift(1) - 1
for lag in [0, 1, 2, 3]:
    d = pd.concat([yoy_dev(mine["Codelco"]).rename("x"), ycd.shift(-lag).rename("y")], axis=1).dropna(); r, p = spearmanr(d.x, d.y)
    say(f"  Codelco output vs Chile imports {lag} month(s) later: Spearman {r:+.2f} (p {p:.3f})")
# imports as a trading signal (published ~45 days after month end)
for lbl, y in [("Chile+Peru imports", cp), ("Chile+Peru share of imports", cp / tot)]:
    s = (y / y.rolling(12, min_periods=9).mean()) if "share" not in lbl else y
    xw = weekly_from_monthly(s, 45).reindex(c.x0.index); P, W = c.port(xw)
    g = np.random.default_rng(6); real = c.stats(P)["EW"]
    PL = np.array([c.sr(c.port(pd.Series(np.roll(xw.values, int(g.integers(52, 400))), index=xw.index))[0].EW.loc[c.WIN]) for _ in range(200)])
    say(f"  {lbl} as signal (frozen rule, +45 days): {c.fmt(c.stats(P))}; placebo median {np.nanmedian(PL):.2f}, p {np.nanmean(PL >= real):.3f}")
say.save()
