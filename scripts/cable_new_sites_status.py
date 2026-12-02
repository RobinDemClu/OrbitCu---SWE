"""Weekly running status 2012-2026 of the new smelters (same rules as activity_index_snpp_2012_2026.py:
S-NPP only, 1.5 km radius, ERA5 clear days, 56-day window, seasonal reference, min reference 0.3).
Usage: python cable_new_sites_status.py WORK_DIR   (WORK_DIR holds new_sites.csv, raw/, tcc/)
Writes WORK_DIR/new_site_masks.csv, new_weekly_status.csv, new_yearly_activity.csv."""
import os, sys, glob, numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, os.path.join(HERE, "..", "src"))
from orbitcu import activity_index as A
from orbitcu.geolocate import haversine_km
W = sys.argv[1]
S = pd.read_csv(os.path.join(W, "new_sites.csv")); S = S[S.kept]
class Site:
    def __init__(s, r): s.id, s.lat, s.lon, s.capacity_kt, s.country = r.id, r.lat, r.lon, r.capacity_kt, r.country
sites = [Site(r) for r in S.itertuples()]
START = {"ZM-KANSANSHI": "2015-03-01"}  # smelter commissioned early 2015
api = os.path.join(W, "raw", "new_sites_api_2026.parquet")
raw = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(os.path.join(W, "raw", "new_sites_20??.parquet")))] +
                ([pd.read_parquet(api)] if os.path.exists(api) else []), ignore_index=True)
END = "2026-10" if os.path.exists(api) else "2025-12"
print("detections up to", raw.acq_date.max())
rows = []
for s in sites:
    g = raw[raw.site_id == s.id]; g = g[haversine_km(g.latitude.values, g.longitude.values, s.lat, s.lon) <= 1.5].copy()
    g["day"] = pd.to_datetime(g.acq_date); g["month"] = g.day.dt.to_period("M")
    for m in pd.period_range("2012-01", END, freq="M"):
        q = g[g.month == m]; bits = 0
        for dd in q.day.dt.day.unique(): bits |= 1 << (int(dd) - 1)
        rows.append(dict(site_id=s.id, month=str(m), mask=format(bits, "x"), n_det=len(q), frp_sum=round(float(q.frp.sum()))))
masks = pd.DataFrame(rows); masks.to_csv(os.path.join(W, "new_site_masks.csv"), index=False)
daily = A.daily_flags(masks, sites, os.path.join(W, "tcc"), "2012-01-01", pd.Period(END, "M").end_time.strftime("%Y-%m-%d"), nodata_before="2012-01-19")
A.WINDOW_DAYS = 56
st = A.weekly_status(daily, reference="seasonal", min_ref=0.3)
st = st[~st.apply(lambda q: q.site_id in START and q.week_end < pd.Timestamp(START[q.site_id]), axis=1)]
st.to_csv(os.path.join(W, "new_weekly_status.csv"), index=False)
act = daily.assign(y=daily.day.dt.year).groupby(["site_id", "y"]).apply(lambda g: (g.hot & g.clear).sum() / max(g.clear.sum(), 1)).unstack().round(2)
act.to_csv(os.path.join(W, "new_yearly_activity.csv")); print(act.to_string())
print(st.groupby("site_id").status.value_counts().unstack().to_string())
