"""Idea 3 (4 Dec 2026, exploratory): a less binary signal, and less cloud noise at Ilo.
(a) position sized by |z| or by the capacity that changed, instead of sign(z);
(b) dead band: no position while |z| < 0.5;
(c) Ilo (and the other two plants) status cleaned with Sentinel-2/Landsat per-image heat scores
    (data/image_scores/image_scores_all.parquet, 2018+): a VIIRS 'stopped' or 'unknown' week is set to 'running'
    when a clear optical image of the past 28 days shows heat, and an 'unknown' week to 'stopped' when clear images
    of the past 28 days show none. Image availability is taken as acquisition + 2 days (the archive's
    available_at is the 2020 reprocessing date). Sentinel-5P SO2 cannot help here: Ilo's plume is not detected
    (acid plant captures the SO2; see the SO2 section of the report).
All variants keep the frozen change/smoothing/hold/sizing/costs. Output: ideas_2026-12-04/idea3_signal_summary.txt."""
import numpy as np, pandas as pd, ideas_common as c
say = c.Log("idea3_signal_summary.txt")
P0 = c.P0; base = c.stats(P0)
say(f"Base (frozen rule): {c.fmt(base)}   [{len(c.WIN)} weeks {c.START:%Y-%m-%d} .. {c.END:%Y-%m-%d}]")
half = c.WIN[len(c.WIN) // 2]
def halves(P): return f"halves EW {c.sr(P.EW.loc[c.START:half]):.2f}/{c.sr(P.EW.loc[half:c.END]):.2f}"
def decisions(W):
    s = np.sign(W.JP.loc[c.WIN].round(6)); s = s[s != 0]; return int((s != s.shift()).sum())
def chg_raw(x, sm=4):
    ch = x - x.shift(8); return ch.rolling(sm, min_periods=1).mean()
V = {"sign (frozen)": dict(),
     "clip(z/2)": dict(posfn=lambda z: np.clip(z / 2, -1, 1)),
     "clip(z)": dict(posfn=lambda z: np.clip(z, -1, 1)),
     "tanh(z)": dict(posfn=np.tanh),
     "sign, dead band |z|<0.5": dict(posfn=lambda z: np.where(np.abs(z) < 0.5, 0, np.sign(z))),
     "sign, dead band |z|<1": dict(posfn=lambda z: np.where(np.abs(z) < 1, 0, np.sign(z))),
     "lost capacity: clip(ds8/0.24)": dict(z=chg_raw(c.x0), posfn=lambda d: np.clip(d / 0.24, -1, 1)),
     "lost capacity: clip(ds8/0.5)": dict(z=chg_raw(c.x0), posfn=lambda d: np.clip(d / 0.5, -1, 1))}
say("\n== (a)(b) position shape, same signal")
res = {}
for n, kw in V.items():
    P, W = c.port(**kw); s = c.stats(P); res[n] = s["EW"]
    say(f"  {n:32s} {c.fmt(s)}  {halves(P)}  maxDD EW {c.mdd(P.EW.loc[c.WIN])*100:5.1f}%  vol EW {P.EW.loc[c.WIN].std()*np.sqrt(52)*100:.1f}%")
# placebo for the best shape: does it beat chance as well as the sign rule does?
best = max((k for k in res if k != "sign (frozen)"), key=res.get)
kw = V[best]
def fn(x, kw=kw):
    k2 = dict(kw); 
    if "z" in k2: k2["z"] = chg_raw(x)
    return c.sr(c.port(x, **k2)[0].EW.loc[c.WIN])
PL = c.placebo(fn, 200); PL0 = c.placebo(lambda x: c.sr(c.port(x)[0].EW.loc[c.WIN]), 200)
say(f"  joint time-shift placebo (200): best shape '{best}' {res[best]:.2f}, placebo median {np.nanmedian(PL):.2f}, p {np.nanmean(PL >= res[best]):.3f};"
    f" frozen sign {res['sign (frozen)']:.2f}, placebo median {np.nanmedian(PL0):.2f}, p {np.nanmean(PL0 >= res['sign (frozen)']):.3f}")
say(f"  difference best shape - sign: per-week P&L t (NW) {c.nw_t((c.port(**kw)[0].EW - P0.EW).loc[c.WIN]):.2f}")

say("\n== (c) status cleaned with Sentinel-2 / Landsat images (2018+)")
img = pd.read_parquet(c.ps.D + "image_scores/image_scores_all.parquet")
img = img[img.site_id.isin(["CL-CHUQUI", "CL-CALETONES", "PE-ILO"]) & (img.quality == "clear")].copy()
img["avail"] = pd.to_datetime(img.acquired_at).dt.tz_localize(None).dt.normalize() + pd.Timedelta(days=2)
say(f"  clear images: " + ", ".join(f"{k} {v}" for k, v in img.groupby("site_id").size().items()) + f"; first {img.avail.min():%Y-%m-%d}")
st = c.cs.st.copy()
def clean(st, sites, window=28, override_stop=True):
    st = st.copy(); n_ch = 0
    for sid in sites:
        im = img[img.site_id == sid].sort_values("avail")
        m = st.site_id == sid
        for i in st.index[m]:
            we = st.at[i, "week_end"]; w = im[(im.avail <= we) & (im.avail > we - pd.Timedelta(days=window))]
            if not len(w): continue
            hot = bool(w.hot_seen.any()); s0 = st.at[i, "status"]
            if hot and (s0 == "unknown" or (override_stop and s0 == "stopped")): st.at[i, "status"] = "running"; n_ch += 1
            elif not hot and s0 == "unknown": st.at[i, "status"] = "stopped"; n_ch += 1
    return st, n_ch
def share_from(st, ids=("CL-CHUQUI", "CL-CALETONES", "PE-ILO")):
    m = st.site_id.isin(ids); k = st[m & (st.status != "unknown")].assign(run=lambda z: (z.status == "running") * z.cap)
    g = k.groupby("week_end")[["run", "cap"]].sum(); tot = st[m].groupby("week_end").cap.sum()
    return (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index)).reindex(c.x0.index)
s_re = share_from(st); say(f"  rebuilt share, corr with frozen signal {s_re.corr(c.x0):.3f}, EW {c.sr(c.port(s_re)[0].EW.loc[c.WIN]):.2f}")
post = c.WIN[c.WIN >= "2018-06-01"]
for lbl, sites, ov in [("Ilo only, unknown + stopped overridden", ["PE-ILO"], True), ("Ilo only, unknown filled only", ["PE-ILO"], False),
                       ("all three, unknown + stopped overridden", ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"], True),
                       ("all three, unknown filled only", ["CL-CHUQUI", "CL-CALETONES", "PE-ILO"], False)]:
    st2, n = clean(st, sites, override_stop=ov); x2 = share_from(st2); P, W = c.port(x2)
    say(f"  {lbl:42s} weeks changed {n:3d}; all weeks {c.fmt(c.stats(P))}; 2018-06+ EW {c.sr(P.EW.loc[post]):.2f} (frozen {c.sr(P0.EW.loc[post]):.2f}); decisions {decisions(W)} (frozen {decisions(c.W0)})")
    if lbl.startswith("Ilo only, unknown + stopped"): x2.rename("share").to_csv(c.OUT + "idea3_share_ilo_cleaned.csv")
ilo = st[st.site_id == "PE-ILO"]; say(f"  Ilo VIIRS status 2018-06+: " + ", ".join(f"{k} {v}" for k, v in ilo[ilo.week_end >= "2018-06-01"].status.value_counts().items()))
say.save()
