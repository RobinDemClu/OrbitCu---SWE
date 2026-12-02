"""Refined positions of the new smelters: centre of the most persistent VIIRS hot cell (2012-2018 archives),
and the sites kept (a persistent hot spot exists). Writes OUT/new_sites.csv. Usage: python cable_new_sites_positions.py RAW_DIR OUT_DIR"""
import sys, os, glob, pandas as pd
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cable_new_sites_extract import NEW
raw, out = sys.argv[1], sys.argv[2]
d = pd.concat([pd.read_parquet(f) for f in sorted(glob.glob(os.path.join(raw, "new_sites_201[2-8].parquet")))])
rows = []
for sid, cc, lat0, lon0, cap, op in NEW:
    g = d[d.site_id == sid].copy()
    g["cy"] = (g.latitude / 0.004).round() * 0.004; g["cx"] = (g.longitude / 0.004).round() * 0.004
    c = g.groupby(["cy", "cx"]).acq_date.nunique().sort_values(ascending=False)
    if not len(c): rows.append((sid, cc, lat0, lon0, cap, op, 0, False)); continue
    (cy, cx), n = c.index[0], int(c.iloc[0])
    near = g[((g.latitude - cy).abs() < 0.015) & ((g.longitude - cx).abs() < 0.015)]
    rows.append((sid, cc, round(near.latitude.mean(), 4), round(near.longitude.mean(), 4), cap, op, n, n >= 100))
R = pd.DataFrame(rows, columns=["id", "country", "lat", "lon", "capacity_kt", "operator", "hot_cell_days_2012_2018", "kept"])
R.to_csv(os.path.join(out, "new_sites.csv"), index=False); print(R.to_string(index=False))
