"""Recent VIIRS S-NPP detections (FIRMS area API) for the kept new smelters, after the last yearly archive.
Usage: python cable_new_sites_api.py SITES_CSV OUT_PARQUET START END   (needs FIRMS_MAP_KEY)"""
import os, sys, io, time, requests, numpy as np, pandas as pd
sites, out, start, end = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
KEY = os.environ["FIRMS_MAP_KEY"]; S = pd.read_csv(sites); S = S[S.kept]
def get(url):
    for k in range(20):
        try:
            r = requests.get(url, timeout=60)
            if r.status_code == 200 and not r.text.startswith("Invalid") and "Exceeding" not in r.text: return r.text
        except Exception: pass
        time.sleep(5 * (k + 1))
    raise RuntimeError(url.replace(KEY, "KEY"))
from concurrent.futures import ThreadPoolExecutor
def site(s):
    parts = []
    d = 0.03; dl = d / np.cos(np.radians(s.lat)); bb = f"{s.lon-dl:.4f},{s.lat-d:.4f},{s.lon+dl:.4f},{s.lat+d:.4f}"
    for t in pd.date_range(start, end, freq="5D"):
        for src in ["VIIRS_SNPP_SP", "VIIRS_SNPP_NRT"]:
            txt = get(f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{KEY}/{src}/{bb}/5/{t:%Y-%m-%d}"); time.sleep(0.15)
            if txt.count("\n") > 1: parts.append(pd.read_csv(io.StringIO(txt)).assign(site_id=s.id, source=src))
    print(s.id, sum(len(p) for p in parts), flush=True); return parts
with ThreadPoolExecutor(8) as ex: parts = [p for ps_ in ex.map(site, list(S.itertuples())) for p in ps_]
D = pd.concat(parts, ignore_index=True)[["site_id", "latitude", "longitude", "acq_date", "acq_time", "frp", "source"]]
D.drop_duplicates(["site_id", "latitude", "longitude", "acq_date", "acq_time"]).to_parquet(out); print("done", len(D))
