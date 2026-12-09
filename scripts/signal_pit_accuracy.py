"""Point-in-time audit and accuracy test of the frozen cable-maker rule (Japan, Korea, India legs), 9 Dec 2026.

The rule is NOT changed: signal = running share of Chuquicamata, Caletones and Ilo (S-NPP index), 8-week change
standardised on the past 52 weeks, 4-week mean, sign, held 8 weeks, 10 % vol target per leg, three legs equal weight
(ideas_common.py reproduces it exactly, EW Sharpe 1.36).

Part A, point in time. Each known risk is checked on the code and the data:
  A1 timeline: which satellite week and which prices each traded week uses;
  A2 replay: every weight is recomputed with the data cut at its own decision date (status weeks <= m-8,
     returns ending <= the trade close) and compared with the full-sample weight;
  A3 stricter windows: volatility known one week earlier, decision 1-3 weeks later;
  A4 Yahoo weekly labels: file values against known index closes, and lead/lag correlation stock vs home index;
  A5 status thresholds: cut, min_ref and carry grid recomputed from the stored ratios;
  A6 FIRMS SP/NRT and ERA5T/ERA5: VIIRS detections and ERA5 cloud cover downloaded again on 9 Dec 2026 for the
     three plants (folder REFETCH, see the fetch_* helpers below) and compared with the stored inputs; the
     status, signal and Sharpe are rebuilt with the new inputs;
  A7 capacity weights: equal weights instead of the 2026 capacities.
Part B, accuracy on 2014-2026: weekly hit rate (each leg and the portfolio), per decision period, per leg position,
by year and rolling, against three baselines: a coin (50 %), always long / always short on the same weeks, and 300
time-shift placebos of the satellite signal (same shifts as cable_quant_stats.py, 52-520 weeks).
Part C, bet sizing: the formula, and each term on the last traded week.
Outputs: <data>/trading/signal_accuracy_2026-12-09/ (summary.txt and CSV tables used by the notebook).
Usage: python signal_pit_accuracy.py [REFETCH_DIR]   (REFETCH_DIR holds detections.csv and era5_tcc/*.parquet)"""
import os, sys, io, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "..", "src"))
REFETCH = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("REFETCH_DIR", "")
import ideas_common as ic
from orbitcu import activity_index as A
from orbitcu.production import clear_days, haversine_km
cs, ps, T, idxW, RET = ic.cs, ic.ps, ic.T, ic.idxW, ic.RET
OUT = ps.D + "trading/signal_accuracy_2026-12-09/"; os.makedirs(OUT, exist_ok=True)
LEGS = ["JP", "KR", "IN"]; S3 = ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]
log = ic.Log("unused"); log.save = lambda: open(OUT + "summary.txt", "w").write("\n".join(log.lines) + "\n")
WIN = ic.WIN

# ------------------------------------------------------------------ the frozen rule, step by step (one function)
def share_from_status(st):
    """Running share of the three plants from a weekly status table (same formula as cable_search.share)."""
    s = st[st.site_id.isin(S3)].copy(); s["cap"] = s.site_id.map(dict(zip(cs.st.site_id, cs.st.cap)))
    k = s[s.status != "unknown"].assign(run=lambda q: (q.status == "running") * q.cap)
    g = k.groupby("week_end")[["run", "cap"]].sum(); tot = s.groupby("week_end").cap.sum()
    x = (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index))
    return x.reindex(ic.x0.index)
def rule(x=None, delay=1, vol_lag=1, legs=LEGS, rets=None):
    """Returns a dict with the weekly frame of every step: z, sign, raw position, past vol, weight, return, P&L."""
    x = ic.x0 if x is None else x; rets = rets or {}
    z = ic.zscore(x); zt = T.to_trade_dates(z, delay).reindex(idxW)
    sg = np.sign(zt); raw = sg.rolling(8, min_periods=1).mean()
    out = {"z": zt, "sign": sg, "raw": raw}
    for k in legs:
        r = rets.get(k, RET[k])
        vol = r.shift(vol_lag).rolling(26, min_periods=13).std() * np.sqrt(52)
        w = (raw.fillna(0) * 0.10 / vol).clip(-1, 1).fillna(0).where(r.notna(), 0)
        p = w * r.fillna(0) - 4e-4 * w.diff().abs().fillna(w.abs())
        out.update({f"vol_{k}": vol, f"w_{k}": w, f"r_{k}": r, f"pnl_{k}": p})
    F = pd.DataFrame(out); F["pnl_EW"] = F[[f"pnl_{k}" for k in legs]].mean(axis=1)
    return F
def sr(p): return ic.sr(p)
F0 = rule()
assert np.allclose(F0.loc[WIN, "pnl_EW"], ic.P0.loc[WIN, "EW"]), "rule() must reproduce ideas_common"
log("[check] rule() reproduces the frozen backtest: " + "  ".join(f"{k} {sr(F0.loc[WIN, f'pnl_{k}']):.2f}" for k in LEGS + ["EW"]))

# ================================================================== PART A: point in time
log("\n== A1. Timeline of one decision")
m = pd.Timestamp("2026-11-02"); t = m - pd.Timedelta(days=8)
log(f"satellite week ends Sunday {t:%a %d %b %Y}: VIIRS nights up to that day, ERA5T cloud cover published ~5 days later ({t + pd.Timedelta(days=5):%a %d %b});")
log(f"decision dated Monday {m:%a %d %b %Y} (to_trade_dates: week end + 8 days); position taken at the Friday close {m + pd.Timedelta(days=4):%a %d %b},")
log(f"its return runs to the next Friday close {m + pd.Timedelta(days=11):%a %d %b} (cs.fwd: label m+7 after the +7 day fix).")
ztd = T.to_trade_dates(ic.zscore(ic.x0), 1)
gap = (ztd.index - ic.zscore(ic.x0).index).days.unique()
log(f"every traded week: lag between satellite week end and decision Monday = {sorted(gap)} days; z uses x up to t only:")
log("  chg8 = x_t - x_(t-8); scale = std of chg8 over weeks t-52..t-1 (shift(1), min 26); z = 4-week trailing mean.")
last_stat = cs.st.week_end.max(); log(f"last satellite week in the stored status file: {last_stat:%Y-%m-%d}; weights after {last_stat + pd.Timedelta(days=8):%Y-%m-%d} only age the last 8 signs (no new information).")

log("\n== A2. Replay with data cut at each decision date (vintage-style)")
st_all = cs.st
diffs = []
x_full = ic.x0
for m in WIN:
    t_cut = m - pd.Timedelta(days=8)
    x_cut = x_full.where(x_full.index <= t_cut).loc[:t_cut]           # status weeks known at m
    rets = {k: RET[k].where(RET[k].index <= m - pd.Timedelta(days=7)) for k in LEGS}  # returns ending <= Friday m+4
    zc = ic.zscore(x_cut); zt = T.to_trade_dates(zc, 1).reindex(idxW).loc[:m]
    raw = np.sign(zt).rolling(8, min_periods=1).mean().iloc[-1]
    raw = 0.0 if np.isnan(raw) else raw
    row = {"monday": m}
    for k in LEGS:
        r = rets[k]; vol = (r.shift(1).rolling(26, min_periods=13).std() * np.sqrt(52)).loc[m]
        w = float(np.clip(raw * 0.10 / vol, -1, 1)) if np.isfinite(vol) and pd.notna(RET[k].loc[m]) else 0.0
        row[f"dw_{k}"] = w - F0.loc[m, f"w_{k}"]
    diffs.append(row)
D2 = pd.DataFrame(diffs).set_index("monday")
log(f"{len(D2)} weeks x 3 legs replayed; largest |weight difference| = {D2.abs().max().max():.2e} -> no look-ahead in the signal, the holding or the vol scaling.")
log("Note: the volatility at decision m uses the leg return that ends at the trade close itself (Friday m+4), i.e. the sizing")
log("needs that close; in practice the order is sent a little before the close. A3 removes that week.")

log("\n== A3. Stricter windows (same rule, later information)")
rows = []
for name, kw in [("frozen", {}), ("vol known one week earlier (ends Friday m-3)", {"vol_lag": 2}),
                 ("decision 1 week later", {"delay": 2}), ("decision 2 weeks later", {"delay": 3}),
                 ("vol one week earlier + decision 1 week later", {"vol_lag": 2, "delay": 2})]:
    F = rule(**kw); rows.append({"variant": name, **{k: sr(F.loc[WIN, f"pnl_{k}"]) for k in LEGS + ["EW"]}})
A3 = pd.DataFrame(rows); A3.to_csv(OUT + "a3_stricter_windows.csv", index=False); log(A3.round(2).to_string(index=False))

log("\n== A4. Yahoo weekly labels (+7 days fix)")
LRP = pd.read_csv(ps.OUTP + "yahoo_weekly_logret.csv", parse_dates=["week_monday"]).set_index("week_monday")
known = [("^N225", "2020-03-06", 20749.75, "2020-03-13", 17431.05), ("^N225", "2020-03-13", 17431.05, "2020-03-19", 16552.83),
         ("^N225", "2020-03-19", 16552.83, "2020-03-27", 19389.43), ("^KS11", "2020-03-06", 2040.22, "2020-03-13", 1771.44),
         ("^NSEI", "2020-03-06", 10989.45, "2020-03-13", 9955.20)]
for tk, d0, c0, d1, c1 in known:
    true = np.log(c1 / c0); wk = pd.Timestamp(d1) - pd.Timedelta(days=pd.Timestamp(d1).weekday())
    raw_lab = LRP[tk].sub(true).abs().idxmin()
    log(f"  {tk}: close {d0} {c0:.2f} -> {d1} {c1:.2f}, log return {true:+.4f}; in the raw file at {raw_lab:%Y-%m-%d} ({LRP.loc[raw_lab, tk]:+.4f}),"
        f" true week Monday {wk:%Y-%m-%d} -> raw label is {(wk - raw_lab).days} days early, the +7 fix puts it on its own week")
# all cable-file stocks against their home index: contemporaneous correlation must peak at lag 0 after the fix
LRC = cs.LR
rows = []
for k, tks in ic.LEGS.items():
    for tk in tks:
        a, b = LRC[tk], LRC[cs.home(tk)]
        rows.append({"leg": k, "stock": tk, "home": cs.home(tk), **{f"lag{l:+d}": a.corr(b.shift(l)) for l in (-1, 0, 1)}})
A4 = pd.DataFrame(rows); A4.to_csv(OUT + "a4_label_lag_corr.csv", index=False)
log("  correlation of each stock's weekly return with its home index shifted by -1/0/+1 week (after the fix):")
log("  " + A4.round(2).to_string(index=False).replace("\n", "\n  "))
log(f"  peak at lag 0 for {int((A4[['lag-1', 'lag+0', 'lag+1']].idxmax(axis=1) == 'lag+0').sum())} of {len(A4)} stocks -> stocks and indices are on the same calendar.")
# what the strategy would earn if the fix were wrong in the dangerous direction (return of the decision week itself)
LR_bad = cs.LR.copy(); LR_bad.index = LR_bad.index + pd.Timedelta(days=7)
def leg_bad(tks):
    f = lambda tk: (np.exp(LR_bad[tk]) - 1).shift(-1).reindex(idxW)
    L = pd.concat([(f(t) - cs.hedge(t, f)).loc["2013-01-01":].clip(-.5, .5).reindex(idxW) for t in tks], axis=1)
    return L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
LR_early = cs.LR.copy(); LR_early.index = LR_early.index - pd.Timedelta(days=7)
def leg_early(tks):
    f = lambda tk: (np.exp(LR_early[tk]) - 1).shift(-1).reindex(idxW)
    L = pd.concat([(f(t) - cs.hedge(t, f)).loc["2013-01-01":].clip(-.5, .5).reindex(idxW) for t in tks], axis=1)
    return L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
Fb = rule(rets={k: leg_bad(v) for k, v in ic.LEGS.items()}); Fe = rule(rets={k: leg_early(v) for k, v in ic.LEGS.items()})
log(f"  EW Sharpe if returns were taken one week LATER than the trade (pure delay): {sr(Fb.loc[WIN, 'pnl_EW']):.2f};"
    f" one week EARLIER (look-ahead, the week before the trade): {sr(Fe.loc[WIN, 'pnl_EW']):.2f}; frozen {sr(F0.loc[WIN, 'pnl_EW']):.2f}")

# two stocks of the cable file were one week late after the +7 fix; cable_search.py realigns them since 9 Dec 2026.
# Rebuild the stored (late) version to show the defect and keep the quant-note figures reproducible.
LATE = ["229640.KS", "POLYCAB.NS"]
LR_st = cs.LR.copy()
for tk in LATE: LR_st[tk] = cs.LR[tk].shift(1)            # as stored before the realignment: one week late
for tk in LATE:
    peer = "KEI.NS" if tk.endswith(".NS") else "000500.KS"
    log(f"  {tk} as stored: corr with {cs.home(tk)} at lag 0 {LR_st[tk].corr(LRC[cs.home(tk)]):.2f}, with the index one week earlier {LR_st[tk].corr(LRC[cs.home(tk)].shift(1)):.2f};"
        f" with {peer} (same file) lag 0 {LR_st[tk].corr(LRC[peer]):.2f}, lag 1 {LR_st[tk].corr(LRC[peer].shift(1)):.2f}")
def leg_st(tks):
    f = lambda tk: (np.exp(LR_st[tk]) - 1).shift(-1).reindex(idxW)
    L = pd.concat([(f(t) - cs.hedge(t, f)).loc["2013-01-01":].clip(-.5, .5).reindex(idxW) for t in tks], axis=1)
    return L.mean(axis=1).where(L.notna().sum(axis=1) >= 2)
RET_ST = {k: leg_st(v) for k, v in ic.LEGS.items()}
F_st = rule(rets=RET_ST)
F_fix, RET_FIX = F0, {}
log(f"  -> these two columns were downloaded with the correct label, so the +7 fix put them one week late: in the backtest they earned the week"
    f" BEFORE the trade (Friday m-3 to Friday m+4) against the index of the right week. Realigned (cable_search.py since 9 Dec 2026): "
    + "  ".join(f"{k} {sr(F0.loc[WIN, f'pnl_{k}']):.2f}" for k in LEGS + ["EW"])
    + "  (as stored before: " + "  ".join(f"{k} {sr(F_st.loc[WIN, f'pnl_{k}']):.2f}" for k in LEGS + ["EW"]) + ")")
for tk in LATE:
    k = "KR" if tk.endswith(".KS") else "IN"; tks = [t for t in ic.LEGS[k] if t != tk]
    log(f"  {k} leg without {tk}: {sr(rule(rets={k: ic.leg(tks)}, legs=[k]).loc[WIN, f'pnl_{k}']):.2f}")

log("\n== A5. Status thresholds (stored ratio r = activity / seasonal reference)")
S = ps.st[ps.st.site_id.isin(S3)].copy()
def status_with(cut=0.6, min_ref=0.3, carry=4, S=S):
    out = []
    for sid, d in S.groupby("site_id"):
        d = d.sort_values("week_end"); vis = d.ref >= min_ref
        raw = np.where(~vis | d.r.isna(), "unknown", np.where(d.r < cut, "stopped", "running"))
        st = pd.Series(raw, index=d.index).where(raw != "unknown").ffill(limit=carry).fillna("unknown")
        out.append(d.assign(status=st.values))
    return pd.concat(out)
x_re = share_from_status(status_with())
log(f"  recomputed share with frozen values equals the stored one: max diff {np.nanmax(np.abs(x_re - ic.x0)):.1e}")
rows = []
for cut in [0.5, 0.55, 0.6, 0.65, 0.7]:
    for mr in [0.2, 0.25, 0.3, 0.35, 0.4]:
        for carry in [2, 4, 6]:
            F = rule(share_from_status(status_with(cut, mr, carry)))
            rows.append({"cut": cut, "min_ref": mr, "carry": carry, **{k: sr(F.loc[WIN, f"pnl_{k}"]) for k in LEGS + ["EW"]}})
A5 = pd.DataFrame(rows); A5.to_csv(OUT + "a5_threshold_grid.csv", index=False)
log(f"  75 combinations: EW Sharpe median {A5.EW.median():.2f}, min {A5.EW.min():.2f}, max {A5.EW.max():.2f}, > 0 in {(A5.EW > 0).mean():.0%}, > 0.5 in {(A5.EW > 0.5).mean():.0%};"
    f" frozen (0.6, 0.3, 4) = {A5.query('cut == 0.6 and min_ref == 0.3 and carry == 4').EW.iloc[0]:.2f}, rank {int((A5.EW > A5.query('cut == 0.6 and min_ref == 0.3 and carry == 4').EW.iloc[0]).sum()) + 1} of 75")
log("  by cut (median over min_ref and carry): " + "  ".join(f"{c}: {v:.2f}" for c, v in A5.groupby('cut').EW.median().items()))
log("  The cut (0.6) and min_ref (0.3) come from the copper output estimate (production.py: fixed physical rule, not fitted),")
log("  set before any trading test; the seasonal reference uses only the three previous years, so the status itself is point in time.")

# ------------------------------------------------------------------ A6. FIRMS SP/NRT and ERA5T/ERA5 against a new download
SITES = {s.id: s for s in ps.load_sites() if s.id in S3}
def masks_from_detections(det):
    rows = []
    for sid, s in SITES.items():
        d = det[det.site_id == sid]; d = d[haversine_km(d.latitude.values, d.longitude.values, s.lat, s.lon) <= 1.5]
        days = pd.to_datetime(d.acq_date).dt.normalize().unique()
        rows += [(sid, pd.Timestamp(x), True) for x in days]
    return pd.DataFrame(rows, columns=["site_id", "day", "hot"])
def stored_hot():
    m = pd.read_csv(ps.D + "production/snpp_site_masks.csv", dtype={"mask": str}); m = m[m.site_id.isin(S3)]
    rows = []
    for r in m.itertuples(index=False):
        p, b = pd.Period(r.month, "M"), int(str(r.mask), 16)
        rows += [(r.site_id, p.start_time + pd.Timedelta(days=d), True) for d in range(p.days_in_month) if b >> d & 1]
    return pd.DataFrame(rows, columns=["site_id", "day", "hot"]).drop_duplicates()
def stored_clear():
    f = pd.read_parquet(ps.D + "activity_index/daily_flags.parquet"); f = f[f.site_id.isin(S3)].copy(); f["day"] = pd.to_datetime(f.day)
    return f[["site_id", "day", "clear", "has_cloud"]]
def rebuild_status(hot, clear, start="2018-07-01"):
    """Weekly status of the three plants with new daily inputs from `start`; weeks whose 56-day window starts before
    `start` keep the stored activity (the seasonal reference then mixes both, as in the live pipeline)."""
    out = []
    for sid in S3:
        c = clear[(clear.site_id == sid) & (clear.day >= start)].set_index("day").sort_index()
        h = set(hot[hot.site_id == sid].day)
        hc = (c.clear & c.index.isin(h)).astype(float); cl = c.clear.astype(float)
        n_cl = cl.rolling("56D").sum(); a_new = hc.rolling("56D").sum() / n_cl.where(n_cl >= 5)
        old = S[S.site_id == sid].set_index("week_end").sort_index()
        first = pd.Timestamp(start) + pd.Timedelta(days=55)
        a = old.activity.copy(); w = a.index[(a.index >= first) & (a.index <= c.index.max())]
        a.loc[w] = a_new.reindex(w).values
        ref = A._seasonal_ref(a); r = a / ref.where(ref > 0); vis = ref >= 0.3
        raw = pd.Series(np.where(~vis | r.isna(), "unknown", np.where(r < 0.6, "stopped", "running")), index=a.index)
        stt = raw.where(raw != "unknown").ffill(limit=4).fillna("unknown")
        out.append(pd.DataFrame({"site_id": sid, "week_end": a.index, "activity": a.values, "status": stt.values}))
    return pd.concat(out, ignore_index=True)
H0, C0 = stored_hot(), stored_clear()
st_check = rebuild_status(H0, C0)
x_chk = share_from_status(st_check)
log("\n== A6. FIRMS archive (SP) / near real time (NRT) and ERA5 final / ERA5T, new download of 9 Dec 2026")
log(f"  rebuild with the stored inputs reproduces the stored share: max diff {np.nanmax(np.abs(x_chk - ic.x0)):.1e}")
H1 = C1 = None
if REFETCH and os.path.exists(os.path.join(REFETCH, "detections.csv")):
    det = pd.read_csv(os.path.join(REFETCH, "detections.csv"))
    lo_new, hi_new = det.acq_date.min(), "2026-10-31"           # last stored day is 31 Oct 2026
    log(f"  FIRMS: new download {det.acq_date.min()} to {det.acq_date.max()} ({', '.join(f'{k} {v}' for k, v in det.source.value_counts().items())} detections in the boxes);"
        " the FIRMS archive (SP) now ends on 31 Aug 2026, NRT covers 1 Sep to 2 Nov 2026")
    Hn = masks_from_detections(det)
    rows = []
    for sid in S3:
        for per, lo, hi in [("SP (archive) now, 2025-09 to 2026-08", lo_new, "2026-08-31"), ("NRT now, 2026-09 to 2026-10", "2026-09-01", hi_new)]:
            a = {d for d in H0[H0.site_id == sid].day if lo <= str(d.date()) <= hi}; b = {d for d in Hn[Hn.site_id == sid].day if lo <= str(d.date()) <= hi}
            rows.append({"site": sid, "period": per, "hot_days_stored": len(a), "hot_days_new": len(b), "only_stored": len(a - b), "only_new": len(b - a)})
    A6a = pd.DataFrame(rows); A6a.to_csv(OUT + "a6_firms_hot_days.csv", index=False)
    log("  hot days within 1.5 km, stored masks vs new download:")
    log("  " + A6a.to_string(index=False).replace("\n", "\n  "))
    dd = sorted({(sid, d) for sid in S3 for d in ({x for x in H0[H0.site_id == sid].day if lo_new <= str(x.date()) <= hi_new} ^ {x for x in Hn[Hn.site_id == sid].day if str(x.date()) <= hi_new})})
    if dd: log("  differing site-days by month: " + ", ".join(f"{k} {v}" for k, v in pd.Series(1, index=pd.DatetimeIndex([d for _, d in dd]).to_period("M")).groupby(level=0).sum().items()))
    H1 = pd.concat([H0[H0.day < lo_new], Hn[Hn.day <= hi_new]], ignore_index=True)
tf = sorted(__import__("glob").glob(os.path.join(REFETCH, "era5_tcc", "*.parquet"))) if REFETCH else []
if tf:
    C1 = []
    for f in tf:
        t = pd.read_parquet(f); sid = t.site_id.iloc[0]; c = clear_days(t, SITES[sid].lon)
        C1.append(pd.DataFrame({"site_id": sid, "day": c.index, "clear": c.values, "has_cloud": True}))
    C1 = pd.concat(C1, ignore_index=True)
    j = C0[C0.day >= "2018-07-01"].merge(C1, on=["site_id", "day"], suffixes=("_stored", "_new"))
    j["month"] = j.day.dt.to_period("M"); j["diff"] = j.clear_stored != j.clear_new
    A6b = j.groupby("site_id").agg(days=("diff", "size"), differ=("diff", "sum")).reset_index()
    A6b["differ_last_6_months"] = A6b.site_id.map(j[j.day >= "2026-05-01"].groupby("site_id")["diff"].sum())
    A6b.to_csv(OUT + "a6_era5_clear_days.csv", index=False)
    log(f"  ERA5 cloud cover: new download (CDS time series, {C1.day.min():%Y-%m-%d} to {C1.day.max():%Y-%m-%d}: final ERA5 up to about 2-3 months ago, ERA5T after)")
    log("  clear-sky days at a VIIRS overpass, stored flags (built in Nov 2026, last months then ERA5T) vs new download:")
    log("  " + A6b.to_string(index=False).replace("\n", "\n  "))
    dm = j[j["diff"]].groupby("month").size()
    log("  differing days by month: " + (", ".join(f"{k} {v}" for k, v in dm.items()) if len(dm) else "none"))
    C1 = pd.concat([C0[C0.day < "2018-07-01"], C1[C1.day <= "2026-10-31"]], ignore_index=True)
if H1 is not None or C1 is not None:
    rows = []
    for name, h, c in [("stored inputs", H0, C0), ("new FIRMS, stored ERA5", H1, C0), ("stored FIRMS, new ERA5", H0, C1), ("new FIRMS and new ERA5", H1, C1)]:
        if h is None or c is None: continue
        stn = rebuild_status(h, c); x = share_from_status(stn); F = rule(x)
        chg = stn.merge(S[["site_id", "week_end", "status"]], on=["site_id", "week_end"], suffixes=("", "_stored")).query("week_end >= '2018-08-26'")
        rows.append({"inputs": name, "site_weeks_status_changed": int((chg.status != chg.status_stored).sum()), "site_weeks": len(chg),
                     "max_abs_weight_change": float(max((F.loc[WIN, f"w_{k}"] - F0.loc[WIN, f"w_{k}"]).abs().max() for k in LEGS)),
                     **{k: sr(F.loc[WIN, f"pnl_{k}"]) for k in LEGS + ["EW"]}})
    A6c = pd.DataFrame(rows); A6c.to_csv(OUT + "a6_rebuilt_signal.csv", index=False)
    log("  status, weights and Sharpe rebuilt with the new inputs (stored price files):")
    log("  " + A6c.round(3).to_string(index=False).replace("\n", "\n  "))
else:
    log("  (no REFETCH_DIR given: comparison skipped)")
# noise stress: flip a share of the daily hot and clear flags (upper bound of any vintage difference)
rng = np.random.default_rng(5); rows = []
for q in [0.01, 0.02, 0.05]:
    for i in range(40):
        c = C0.copy(); fl = rng.random(len(c)) < q; c.loc[fl, "clear"] = ~c.loc[fl, "clear"]
        h = H0[rng.random(len(H0)) >= q]  # drop a share q of hot days
        add = C0[C0.day >= "2018-07-01"].sample(frac=q / 4, random_state=int(rng.integers(1e9)))[["site_id", "day"]].assign(hot=True)
        F = rule(share_from_status(rebuild_status(pd.concat([h, add]), c)))
        rows.append({"flip_rate": q, "draw": i, "EW": sr(F.loc[WIN, "pnl_EW"])})
A6d = pd.DataFrame(rows); A6d.to_csv(OUT + "a6_noise_stress.csv", index=False)
log("  stress: random flips of daily flags from 2018-07 (clear flags flipped at rate q, hot days dropped at rate q, false hot days added at q/4), 40 draws:")
log("  " + "  ".join(f"q={q:.0%}: EW median {g.EW.median():.2f} (5-95 % {g.EW.quantile(.05):.2f}-{g.EW.quantile(.95):.2f})" for q, g in A6d.groupby("flip_rate")))

log("\n== A7. Capacity weights")
caps = dict(zip(cs.st.site_id, cs.st.cap)); log("  2026 capacities used (kt/yr): " + ", ".join(f"{s} {caps[s]:.0f}" for s in S3))
s_eq = S.assign(status=S.status); orig = cs.st.cap.copy()
def share_eq(st):
    s = st[st.site_id.isin(S3)]; k = s[s.status != "unknown"]
    g = k.groupby("week_end").status.apply(lambda v: (v == "running").mean()); n = k.groupby("week_end").size()
    return g.where(n >= 2).reindex(ic.x0.index)
Feq = rule(share_eq(S)); log(f"  equal weights (one third per plant, defined when >= 2 plants known): EW Sharpe {sr(Feq.loc[WIN, 'pnl_EW']):.2f} (frozen {sr(F0.loc[WIN, 'pnl_EW']):.2f})")

def accuracy(F0, rets, tag, label):
    # ================================================================== PART B: accuracy
    log(f"\n== B. Accuracy 2014-2026, {label} (gross of costs; a week counts when the leg holds a position)")
    def hits(F, legs=LEGS):
        H = pd.DataFrame(index=F.index)
        for k in legs:
            w, r = F[f"w_{k}"], F[f"r_{k}"]; live = (w.abs() > 1e-9) & r.notna() & (r != 0)
            H[f"hit_{k}"] = np.where(live, (np.sign(w) * r > 0).astype(float), np.nan)
            H[f"up_{k}"] = np.where(live, (r > 0).astype(float), np.nan)
        g = sum(F[f"w_{k}"] * F[f"r_{k}"].fillna(0) for k in legs) / len(legs); live = sum((F[f"w_{k}"].abs() > 1e-9).astype(int) for k in legs) > 0
        H["hit_EW"] = np.where(live & (g != 0), (g > 0).astype(float), np.nan)
        return H
    H0w = hits(F0).loc[WIN]
    rows = []
    for k in LEGS + ["EW"]:
        h = H0w[f"hit_{k}"].dropna()
        row = {"leg": k, "weeks": len(h), "hit_rate": h.mean()}
        if k != "EW":
            u = H0w[f"up_{k}"].dropna(); w = F0.loc[WIN, f"w_{k}"]; r = F0.loc[WIN, f"r_{k}"]; live = w.abs() > 1e-9
            row.update({"always_long": u.mean(), "always_short": 1 - u.mean(), "share_long_weeks": (w[live] > 0).mean(),
                        "avg_win_bp": 1e4 * (w * r)[live & (np.sign(w) * r > 0)].mean(), "avg_loss_bp": 1e4 * (w * r)[live & (np.sign(w) * r < 0)].mean()})
        rows.append(row)
    B1 = pd.DataFrame(rows)
    # placebo: same rule on the satellite signal shifted in time by 52-520 weeks (jointly for all legs)
    g = np.random.default_rng(29); SH = [int(g.integers(52, 520)) for _ in range(300)]
    PL = []; PL_roll = {52: [], 104: []}; PL_dec = []
    def decisions(F):
        """Decision periods: runs of the same sign of z (zero / undefined weeks carried), shared by all legs; each period
        is scored on the EW P&L from its first traded week until the next decision."""
        s = F["sign"].replace(0, np.nan).ffill()
        s = s.where(F.index >= WIN[0]).loc[WIN]
        pid = (s != s.shift()).cumsum().where(s.notna())
        rows = []
        for p, idx in s.groupby(pid).groups.items():
            sl = F.loc[idx]
            rows.append({"start": idx[0], "end": idx[-1], "weeks": len(idx), "direction": "long" if s.loc[idx[0]] > 0 else "short",
                         **{f"pnl_{k}": sl[f"pnl_{k}"].sum() for k in LEGS + ["EW"]}})
        return pd.DataFrame(rows)
    for sh in SH:
        xs = pd.Series(np.roll(ic.x0.values, sh), index=ic.x0.index); F = rule(xs, rets=rets); H = hits(F).loc[WIN]
        PL.append({"shift": sh, **{k: H[f"hit_{k}"].mean() for k in LEGS + ["EW"]}, "sharpe_EW": sr(F.loc[WIN, "pnl_EW"])})
        for L in PL_roll: PL_roll[L].append(H["hit_EW"].rolling(L, min_periods=L // 2).mean().values)
        d = decisions(F); PL_dec.append({"shift": sh, "n": len(d), "share_gaining": (d.pnl_EW > 0).mean(), **{f"share_{k}": (d[f"pnl_{k}"] > 0).mean() for k in LEGS}})
    PL = pd.DataFrame(PL); PL.to_csv(OUT + tag + "b_placebo_hit_rates.csv", index=False)
    PLd = pd.DataFrame(PL_dec); PLd.to_csv(OUT + tag + "b_placebo_decisions.csv", index=False)
    B1["placebo_median"] = [PL[k].median() for k in LEGS + ["EW"]]
    B1["placebo_95pct"] = [PL[k].quantile(.95) for k in LEGS + ["EW"]]
    B1["placebo_p"] = [float((PL[k] >= h).mean()) for k, h in zip(LEGS + ["EW"], B1.hit_rate)]
    B1.to_csv(OUT + tag + "b1_weekly_hit_rates.csv", index=False)
    log("B1. Weekly hit rate (share of held weeks whose sign is right), with baselines:")
    log(B1.round(3).to_string(index=False))
    from scipy.stats import binomtest
    for k in LEGS + ["EW"]:
        h = H0w[f"hit_{k}"].dropna(); log(f"  {k}: {int(h.sum())}/{len(h)} weeks right; binomial p vs 50 % = {binomtest(int(h.sum()), len(h), 0.5, alternative='greater').pvalue:.3f} (weeks are not independent: the placebo p is the honest one)")
    log(f"  placebo EW Sharpe: median {PL.sharpe_EW.median():.2f}, share >= frozen {float((PL.sharpe_EW >= sr(F0.loc[WIN, 'pnl_EW'])).mean()):.3f}")

    DEC = decisions(F0); DEC.to_csv(OUT + tag + "b2_decision_periods.csv", index=False)
    log(f"\nB2. Per decision period ({len(DEC)} periods; a period = run of the same sign of z, first one starts {DEC.start.iloc[0]:%Y-%m-%d}):")
    log(f"  EW gaining in {int((DEC.pnl_EW > 0).sum())} of {len(DEC)} ({(DEC.pnl_EW > 0).mean():.0%}); placebo median {PLd.share_gaining.median():.0%}, 95th pct {PLd.share_gaining.quantile(.95):.0%}, p = {float((PLd.share_gaining >= (DEC.pnl_EW > 0).mean()).mean()):.3f}")
    for k in LEGS:
        log(f"  {k}: gaining in {int((DEC[f'pnl_{k}'] > 0).sum())} of {len(DEC)} ({(DEC[f'pnl_{k}'] > 0).mean():.0%}); placebo median {PLd[f'share_{k}'].median():.0%}, p = {float((PLd[f'share_{k}'] >= (DEC[f'pnl_{k}'] > 0).mean()).mean()):.3f}")
    log("  long periods: EW gaining {}/{}; short periods: {}/{}".format(int((DEC.query("direction == 'long'").pnl_EW > 0).sum()), int((DEC.direction == "long").sum()),
                                                                         int((DEC.query("direction == 'short'").pnl_EW > 0).sum()), int((DEC.direction == "short").sum())))
    log("  " + DEC.assign(**{c: DEC[c] * 100 for c in DEC.columns if c.startswith("pnl_")}).round(2).to_string(index=False).replace("\n", "\n  "))
    log("  (pnl in % of the leg's capital, summed over the period)")

    # per leg positions (each leg's own runs of non-zero weight sign, as in cable_quant_stats.positions)
    rows = []
    for k in LEGS:
        s = np.sign(F0.loc[WIN, f"w_{k}"].round(6)); pid = (s != s.shift()).cumsum()
        for _, idx in s.groupby(pid).groups.items():
            if s.loc[idx[0]] == 0: continue
            rows.append({"leg": k, "start": idx[0], "weeks": len(idx), "side": int(s.loc[idx[0]]), "pnl": F0.loc[idx, f"pnl_{k}"].sum()})
    POS = pd.DataFrame(rows); POS.to_csv(OUT + tag + "b3_leg_positions.csv", index=False)
    log("\nB3. Per leg position (run of the same weight sign): " + "  ".join(f"{k} {int((g.pnl > 0).sum())}/{len(g)} ({(g.pnl > 0).mean():.0%})" for k, g in POS.groupby("leg", sort=False)))

    # by year and rolling
    Y = H0w.groupby(H0w.index.year)[[f"hit_{k}" for k in LEGS + ["EW"]]].agg(["mean", "count"])
    YS = pd.DataFrame({f"{k}": H0w.groupby(H0w.index.year)[f"hit_{k}"].mean() for k in LEGS + ["EW"]})
    YS["EW_weeks"] = H0w.groupby(H0w.index.year)["hit_EW"].count(); YS["EW_sharpe"] = F0.loc[WIN].groupby(WIN.year).pnl_EW.apply(sr)
    YS.to_csv(OUT + tag + "b4_yearly_hit_rates.csv"); log("\nB4. Hit rate by year:\n" + YS.round(2).to_string())
    ROLL = pd.DataFrame(index=WIN)
    for L in (52, 104):
        ROLL[f"EW_{L}w"] = H0w.hit_EW.rolling(L, min_periods=L // 2).mean()
        for k in LEGS: ROLL[f"{k}_{L}w"] = H0w[f"hit_{k}"].rolling(L, min_periods=L // 2).mean()
        P = np.vstack(PL_roll[L]); ROLL[f"placebo_p05_{L}w"] = np.nanpercentile(P, 5, axis=0); ROLL[f"placebo_p50_{L}w"] = np.nanpercentile(P, 50, axis=0); ROLL[f"placebo_p95_{L}w"] = np.nanpercentile(P, 95, axis=0)
    ROLL["EW_expanding"] = H0w.hit_EW.expanding(26).mean()
    ROLL.to_csv(OUT + tag + "b5_rolling_hit_ratio.csv")
    log(f"\nB5. Rolling 52-week EW hit ratio: min {ROLL.EW_52w.min():.2f} ({ROLL.EW_52w.idxmin():%Y-%m}), max {ROLL.EW_52w.max():.2f} ({ROLL.EW_52w.idxmax():%Y-%m}), latest {ROLL.EW_52w.dropna().iloc[-1]:.2f};"
        f" above the placebo 95th percentile {(ROLL.EW_52w > ROLL.placebo_p95_52w).mean():.0%} of weeks, below the 5th {(ROLL.EW_52w < ROLL.placebo_p05_52w).mean():.0%}")

    # directional accuracy by horizon: sign of z at the decision vs the leg's cumulative return over the next h weeks
    rows = []
    PLS = [np.sign(T.to_trade_dates(ic.zscore(pd.Series(np.roll(ic.x0.values, sh), index=ic.x0.index)), 1).reindex(idxW)) for sh in SH[:200]]
    for h in [1, 2, 4, 8, 13, 26]:
        for k in LEGS:
            r = F0[f"r_{k}"]; fwd_h = r[::-1].rolling(h, min_periods=h).sum()[::-1]  # weeks m..m+h-1
            s = F0["sign"]; ok = s.notna() & (s != 0) & fwd_h.notna() & (F0.index >= WIN[0]); acc = (np.sign(fwd_h[ok]) == s[ok]).mean()
            pl = []
            for ss in PLS:
                ok2 = ss.notna() & (ss != 0) & fwd_h.notna() & (F0.index >= WIN[0]); pl.append((np.sign(fwd_h[ok2]) == ss[ok2]).mean())
            rows.append({"horizon_weeks": h, "leg": k, "accuracy": acc, "placebo_median": np.median(pl), "placebo_p": float(np.mean(np.array(pl) >= acc)), "n": int(ok.sum())})
    B6 = pd.DataFrame(rows); B6.to_csv(OUT + tag + "b6_accuracy_by_horizon.csv", index=False)
    log("\nB6. Sign of z at each decision Monday vs sign of the leg return over the next h weeks (every week, overlapping):")
    log(B6.pivot(index="horizon_weeks", columns="leg", values="accuracy").round(3).add_suffix(" acc").join(B6.pivot(index="horizon_weeks", columns="leg", values="placebo_p").round(3).add_suffix(" p")).to_string())

    # ================================================================== PART C: bet sizing on the last traded week
    log(f"\n== C. Bet sizing on the last traded week, {label}")
    lastw = F0.loc[WIN].index[-1]; c = F0.loc[lastw]; signs = F0["sign"].loc[:lastw].tail(8)
    log(f"week {lastw:%Y-%m-%d}: last 8 signs of z = {signs.fillna(0).astype(int).tolist()} -> raw = {c['raw']:+.3f}")
    SZ = []
    for k in LEGS:
        SZ.append({"leg": k, "raw": c["raw"], "vol_26w": c[f"vol_{k}"], "target_over_vol": 0.10 / c[f"vol_{k}"], "weight": c[f"w_{k}"], "n_stocks": len(ic.LEGS[k]),
                   "per_stock_of_leg": c[f"w_{k}"] / len(ic.LEGS[k]), "per_stock_of_portfolio": c[f"w_{k}"] / len(ic.LEGS[k]) / 3, "index_hedge_of_portfolio": -c[f"w_{k}"] / 3})
    SZ = pd.DataFrame(SZ); SZ.to_csv(OUT + tag + "c_sizing_last_week.csv", index=False); log(SZ.round(4).to_string(index=False))
    vol_ew = F0.loc[WIN, "pnl_EW"].std() * np.sqrt(52); vol_legs = {k: F0.loc[WIN, f"pnl_{k}"].std() * np.sqrt(52) for k in LEGS}
    capped = {k: float((F0.loc[WIN, f"w_{k}"].abs() >= 0.999).mean()) for k in LEGS}
    log("realised vol 2014-2026: " + "  ".join(f"{k} {v:.1%}" for k, v in vol_legs.items()) + f"  EW {vol_ew:.1%}; weeks at the |w| = 1 cap: " + "  ".join(f"{k} {v:.0%}" for k, v in capped.items()))
    WW = F0.loc[WIN, [f"w_{k}" for k in LEGS]]; WW.columns = LEGS
    log("weight distribution (non-zero weeks): " + "  ".join(f"{k} median |w| {WW[k][WW[k] != 0].abs().median():.2f}, max {WW[k].abs().max():.2f}" for k in LEGS))
    F0.loc[WIN].to_csv(OUT + tag + "weekly_frame.csv")

for F_, R_, tag, label in [(F_fix, RET_FIX, "", "Korean and Indian stocks realigned (reference from now on)"), (F_st, RET_ST, "stored_", "price files as stored before 9 Dec 2026 (two stocks one week late)")]:
    accuracy(F_, R_, tag, label)
log.save(); print("saved", OUT)
