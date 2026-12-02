"""ERA5 total cloud cover point series (CDS timeseries) for the new smelters of the cable-maker search, 2011-12 to 2026-11.
Usage: python cable_new_sites_era5.py OUT_DIR   (needs CDSAPI_KEY)"""
import cdsapi, os, sys, zipfile, time, pandas as pd
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cable_new_sites_extract import NEW
OUT = sys.argv[1]
def one(x):
    sid, _, lat, lon, *_ = x; out = os.path.join(OUT, f"{sid}_2012_2026.parquet")
    if os.path.exists(out): return sid, "skip"
    err = ""
    for k in range(30):
        try:
            c = cdsapi.Client(url="https://cds.climate.copernicus.eu/api", key=os.environ["CDSAPI_KEY"], quiet=True, progress=False)
            z = os.path.join(OUT, f"{sid}.zip")
            c.retrieve("reanalysis-era5-single-levels-timeseries", {"variable": ["total_cloud_cover"], "location": {"longitude": lon, "latitude": lat},
                       "date": ["2011-12-01/2026-11-30"], "data_format": "csv"}, z)
            zf = zipfile.ZipFile(z); n = [m for m in zf.namelist() if m.endswith(".csv")][0]
            d = pd.read_csv(zf.open(n)); d[["valid_time", "tcc"]].to_parquet(out); os.remove(z); return sid, len(d)
        except Exception as e:
            err = str(e)[:200]; time.sleep(60)
    return sid, "FAIL " + err
with ThreadPoolExecutor(2) as ex:
    for r in ex.map(one, NEW): print(r, flush=True)
