"""Does a faster stop detection improve the cable-maker strategy? (exploratory, 2 Dec 2026, not in the report)

Today the signal is the weekly status of Chuquicamata, Caletones and Ilo (56-day window, ERA5 clear days),
traded on the Monday 8 days after the satellite week ends (ERA5 arrives ~5 days late). Faster variants, all with
the frozen transform / position / instrument / sizing / costs, only the input share and its timing change:

  F0   frozen: ERA5 status, traded 8 days after the week end (the reference)
  F0n  frozen status traded the next morning (1 day): upper bound, needs a near-real-time cloud source
  H    hybrid, realistic next-morning: last ERA5 status (previous week) + fast VIIRS stop alerts up to Sunday
       (a site with an open alert counts as stopped; alerts = gap without detection longer than the 99th
       percentile of the site's gaps in the past 3 years, >= 5 days, as trading_build_fast_alerts.py, S-NPP only)
  C56/C28/C14  cloud-free status from VIIRS alone (hot days / all days, same seasonal reference, cut 0.6,
       min reference 0.3, carry 4 weeks) on a 56 / 28 / 14-day window, traded the next morning
  C56a / C28a  the same plus the fast alerts

Daily detections: VIIRS S-NPP only (homogeneous 2012-2026, as the frozen index). Clear days 2012-2018 are not
stored in the cloud, so every cloud-free variant uses VIIRS alone. Each variant is one trial (8 in total).
Controls: halves, 300 time-shift placebos of each signal (52-400 weeks), the best-of-8 against the placebo
maximum, and a walk-forward choice (each January from 2016 the variant with the best past Sharpe is traded).
Sharpe ratios count all weeks from the first traded week (flat weeks included).
Usage: CABLE_WORK=/mnt/project-files/data/trading/cable_search python scripts/fast_signal_test.py"""
import os, sys, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "src"))
src = open(os.path.join(HERE, "cable_quant_stats.py")).read().split('say(f"[sample]')[0]
__file__ = os.path.join(HERE, "cable_quant_stats.py")
exec(compile(src, "cable_quant_stats_defs", "exec"))
from orbitcu import activity_index as A
D = os.environ.get("ORBITCU_DATA", "/mnt/project-files/data/").rstrip("/") + "/"
OUT = D + "trading/cable_search/fast_signal/"; os.makedirs(OUT, exist_ok=True)
lines = []
def say(s=""): print(s, flush=True); lines.append(s)
SITES = {"CL-CHUQUI": None, "CL-CALETONES": None, "PE-ILO": None}
st0 = cs.st; CAP = st0[st0.site_id.isin(SITES)].groupby("site_id").cap.first().to_dict()

# ------------------------------------------------------------ daily S-NPP detections 2012-2026
m = pd.concat([pd.read_csv(D + "production/snpp_site_masks_2012_2018.csv", dtype={"mask": str}),
               pd.read_csv(D + "production/snpp_site_masks.csv", dtype={"mask": str})])
m = m[m.site_id.isin(SITES)]
rows = []
for r in m.itertuples(index=False):
    p, bits = pd.Period(r.month, "M"), int(str(r.mask), 16)
    rows += [(r.site_id, p.start_time + pd.Timedelta(days=d), bits >> d & 1) for d in range(p.days_in_month)]
day = pd.DataFrame(rows, columns=["site_id", "day", "hot"]).groupby(["site_id", "day"]).hot.max()
HOT = {s: day.loc[s].asfreq("D", fill_value=0) for s in SITES}
HOT = {s: h.loc["2012-01-19":"2026-10-31"] for s, h in HOT.items()}  # S-NPP data start; last mask month
for s, h in HOT.items(): say(f"[data] {s}: {h.index[0]:%Y-%m-%d} to {h.index[-1]:%Y-%m-%d}, hot on {h.mean():.0%} of days")

# ------------------------------------------------------------ fast alerts (S-NPP only, no cloud data)
def alerts(g):
    share = g.shift(1).rolling(365, min_periods=300).mean()
    run = g.eq(0).groupby(g.ne(0).cumsum()).cumsum()
    ends = run[(run.shift(-1) == 0) & (run > 0)]
    on = pd.Series(False, index=g.index); out = []; in_alert = False; start = None
    for d in g.index[400:]:
        if in_alert:
            if g[d] == 1: in_alert = False; out[-1]["restart"] = d
            else: on[d] = True
            continue
        past = ends[(ends.index < d - pd.Timedelta(days=1)) & (ends.index >= d - pd.Timedelta(days=3 * 365))]
        if len(past) < 20 or share.get(d, 0) < 0.4: continue
        thr = max(5, int(np.ceil(np.percentile(past, 99))))
        if run[d] == thr: in_alert = True; on[d] = True; out.append(dict(alert_date=d, threshold_days=thr))
    return on, pd.DataFrame(out)
AL = {}; ALTAB = []
for s, h in HOT.items():
    on, tab = alerts(h); AL[s] = on; ALTAB.append(tab.assign(site_id=s))
ALTAB = pd.concat(ALTAB); ALTAB.to_csv(OUT + "snpp_alerts_3_plants.csv", index=False)
say(f"[alerts] {len(ALTAB)} fast alerts 2013-2026: " + ", ".join(f"{s} {len(ALTAB[ALTAB.site_id == s])}" for s in SITES)
    + f"; median threshold {ALTAB.threshold_days.median():.0f} days")

WEEKS = pd.DatetimeIndex(sorted(st0.week_end.unique()))
def alert_weekly(s): return AL[s].reindex(pd.date_range(AL[s].index[0], WEEKS[-1]), fill_value=False).reindex(WEEKS).fillna(False)

# ------------------------------------------------------------ cloud-free weekly status
def cloudfree_status(window):
    out = {}
    for s, h in HOT.items():
        a = h.rolling(f"{window}D").mean()
        wk = pd.date_range(h.index[0] + pd.Timedelta(days=window - 1), h.index[-1], freq="W-SUN")
        a = a.reindex(wk)
        # same seasonal reference as the frozen index (same calendar weeks +-2 of the 3 previous years)
        ref = A._seasonal_ref(a); r = a / ref.where(ref > 0)
        stt = pd.Series(np.where((ref < 0.3) | r.isna(), np.nan, np.where(r < 0.6, 0.0, 1.0)), index=wk)
        out[s] = stt.ffill(limit=4).reindex(WEEKS)
    return pd.DataFrame(out)
def frozen_status():
    q = st0[st0.site_id.isin(SITES)].pivot(index="week_end", columns="site_id", values="status").reindex(WEEKS)
    return q.replace({"running": 1.0, "stopped": 0.0, "unknown": np.nan}).astype(float)
def share_of(stat):
    cap = pd.Series(CAP); known = stat.notna()
    run = (stat.fillna(0) * cap).sum(axis=1); kc = (known * cap).sum(axis=1)
    return (run / kc).where(kc >= 0.5 * cap.sum())
def with_alerts(stat):
    q = stat.copy()
    for s in SITES: q.loc[alert_weekly(s).values, s] = 0.0
    return q

F = frozen_status()
x_f0 = share_of(F)
assert (x_f0.dropna() - x0.reindex(x_f0.index).dropna()).abs().max() < 1e-9, "frozen share not reproduced"
# hybrid: at Sunday s, ERA5 status of s-7 (known by then) updated by alerts open on s; traded the next morning
Fprev = F.shift(1); x_h = share_of(with_alerts(Fprev))
VAR = {"F0 frozen (8 days)": (x_f0, 1), "F0n frozen next morning (needs NRT clouds)": (x_f0, 0),
       "H last ERA5 status + fast alerts, next morning": (x_h, 0)}
for w in (56, 28, 14):
    C = cloudfree_status(w); VAR[f"C{w} cloud-free {w}-day window, next morning"] = (share_of(C), 0)
    if w in (56, 28): VAR[f"C{w}a cloud-free {w}-day + alerts, next morning"] = (share_of(with_alerts(C)), 0)
    if w == 56: VAR["C56L cloud-free 56-day, 8 days (same timing as frozen)"] = (share_of(C), 1)

# ------------------------------------------------------------ backtests
idx = P.index  # sample of the frozen portfolio (first traded week to last), same for every variant
def res(x, delay):
    Q, Wv, _ = port(x, delay=delay); Q = Q.loc[idx]; return Q
R = {}
say(f"\n[sample] {len(idx)} weeks {idx[0]:%Y-%m-%d} to {idx[-1]:%Y-%m-%d}; Sharpe over all weeks; JP = Furukawa/Sumitomo El./Fujikura vs Nikkei, EW = Japan+Korea+India")
say(f"{'variant':62s} {'EW':>5s} {'JP':>5s} {'KR':>5s} {'IN':>5s} | EW 14-19 20-26 | corr sig. w/ F0 | %/yr EW")
for n, (x, dl) in VAR.items():
    Q = res(x, dl); R[n] = Q
    c = np.corrcoef(*[np.nan_to_num(v) for v in (port(x, delay=dl)[1].JP.loc[idx].values, W.JP.values)])[0, 1]
    say(f"{n:62s} {sr(Q.EW):5.2f} {sr(Q.JP):5.2f} {sr(Q.KR):5.2f} {sr(Q.IN):5.2f} | {sr(Q.EW[:'2019']):5.2f} {sr(Q.EW['2020':]):5.2f} | {c:5.2f} | {Q.EW.mean()*5200:5.1f}")

# share agreement / detection speed: weeks in which each variant first shows a fall of the 3-plant share
say("\n[signal] weeks with a share below 1 (some capacity seen stopped): " + ", ".join(f"{n.split()[0]} {(x < 0.999).sum()}" for n, (x, dl) in VAR.items()))
def lead(x, ref):
    """For each fall of the frozen share (week it drops), how many weeks earlier the variant fell too (within 8 weeks)."""
    out = []
    drops = ref.index[(ref.diff() < -0.05)]
    for t in drops:
        win = x.loc[t - pd.Timedelta(weeks=8):t + pd.Timedelta(weeks=8)]; d = win.index[(win.diff() < -0.05)]
        if len(d): out.append((d - t).days.min() // 7 if (d <= t).any() else (d - t).days.min() // 7)
    return np.array(out), len(drops)
for n, (x, dl) in VAR.items():
    if n.startswith("F0"): continue
    l, nd = lead(x, x_f0)
    if len(l): say(f"[speed] {n.split()[0]}: of {nd} falls of the frozen share, {len(l)} also seen within 8 weeks, median {np.median(l):+.0f} weeks vs frozen (negative = earlier)")

# ------------------------------------------------------------ placebos: time-shifted signals
rng = np.random.default_rng(7); SH = rng.integers(52, 401, 300)
def shift_sig(x, k):
    v = x.values.copy(); return pd.Series(np.roll(v, k), index=x.index)
plac = {}
say("\n[placebo] 300 time shifts (52-400 weeks) of each signal; p = share of shifts with EW Sharpe >= real")
for n, (x, dl) in VAR.items():
    ps_ = np.array([sr(res(shift_sig(x, int(k)), dl).EW) for k in SH]); plac[n] = ps_
    say(f"   {n.split()[0]:6s} real {sr(R[n].EW):.2f}, placebo 95th pct {np.nanpercentile(ps_, 95):.2f}, p {np.mean(ps_ >= sr(R[n].EW)):.3f}")
names = list(VAR); mx = np.nanmax(np.vstack([plac[n] for n in names]), axis=0)
best = max(names, key=lambda n: sr(R[n].EW))
say(f"[placebo] best of the {len(names)} variants {best.split()[0]} {sr(R[best].EW):.2f}; best-of-{len(names)} placebo p {np.mean(mx >= sr(R[best].EW)):.3f}")
# difference to the frozen rule: is the gain of the best realistic variant larger than chance differences?
for n in names:
    if n.startswith("F0 "): continue
    d = R[n].EW - R["F0 frozen (8 days)"].EW
    t = d.mean() / d.std() * np.sqrt(len(d)); nwt = nw_t(d.values)
    say(f"[vs F0] {n.split()[0]:6s} EW Sharpe {sr(R[n].EW) - sr(R['F0 frozen (8 days)'].EW):+.2f}; weekly P&L difference {d.mean()*5200:+.2f} %/yr, Newey-West t {nwt:+.2f}")

# ------------------------------------------------------------ walk-forward choice of the realistic variants
real_names = [n for n in names if not n.startswith("F0n")]
wf = []
for y in range(2016, 2027):
    past = {n: sr(R[n].EW[:f"{y-1}-12-31"]) for n in real_names}; ch = max(past, key=past.get)
    wf.append(R[ch].EW[f"{y}"]); say(f"[walk-forward] {y}: {ch.split()[0]} (past Sharpe {past[ch]:.2f})")
wf = pd.concat(wf); say(f"[walk-forward] 2016-2026 EW Sharpe {sr(wf):.2f} vs frozen {sr(R['F0 frozen (8 days)'].EW['2016':]):.2f}")

pd.DataFrame({n.split()[0]: R[n].EW for n in names}).to_csv(OUT + "fast_variants_weekly_ew.csv")
pd.DataFrame({n.split()[0]: VAR[n][0] for n in names}).to_csv(OUT + "fast_variants_share.csv")
open(OUT + "fast_signal_summary.txt", "w").write("\n".join(lines) + "\n")
