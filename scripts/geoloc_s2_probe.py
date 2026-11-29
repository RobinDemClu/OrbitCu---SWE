"""Search for the furnace hall around each low-confidence smelter on Sentinel-2.
Box 10 x 10 km around the current position, the 30 clearest scenes 2024-07..2026-11,
strict hot-pixel rule of hotspot.py (TAI > 3 and B12 - B11 > 0.40), pixels hot on at least
3 scenes grouped into clusters (8-connected, 1-pixel gaps closed). Reports each cluster:
centre, hot scenes, size, distance from the current position."""
import sys, json, numpy as np, pandas as pd
sys.path.insert(0, "/home/user/OrbitCu---SWE/src")
from io import BytesIO
from concurrent.futures import ThreadPoolExecutor
import rasterio
from pyproj import Transformer
from scipy import ndimage
from orbitcu.ingest import optical
from orbitcu.sites import Site, load_sites
from orbitcu import hotspot
from orbitcu.geolocate import haversine_km

def probe(s, half_km=5.0, start="2024-07-01", end="2026-11-28", n_scenes=30):
    site = Site(s.id, s.id, "", s.lat, s.lon, thermal_half_km=half_km)
    sc = optical.search_scenes(site, optical.SENTINEL2, start, end, max_cloud=20)
    if sc.empty: return {"id": s.id, "n_clear": 0}
    sc = sc[sc["proj_code"] == sc["proj_code"].mode()[0]].sort_values("scene_cloud_pct").head(n_scenes * 2)
    hits, n, dates = None, 0, []
    for row in sc.itertuples(index=False):
        if n >= n_scenes: break
        try:
            with rasterio.open(BytesIO(optical.fetch_clip(site, optical.SENTINEL2, row.item_id, row.proj_code))) as src:
                arr = src.read(); tr, crs = src.transform, src.crs
        except Exception:
            continue
        b = hotspot.to_reflectance("sentinel2", arr, row.processing_baseline)
        m = hotspot.masks("sentinel2", b["qa"])
        if (m["cloud"] | m["shadow"]).mean() > 0.10 or m["nodata"].mean() > 0.05: continue
        nir, s1, s2 = (np.nan_to_num(b[k]) for k in ("nir", "swir1", "swir2"))
        tai = (s2 - s1) / np.maximum(nir, 1.0)
        hot = (tai > hotspot.HOT_TAI_MIN) & (s2 - s1 > hotspot.HOT_DIFF_MIN) & ~m["nodata"]
        hits = hot.astype(int) if hits is None else hits + hot
        n += 1; dates.append(str(row.acquired_at)[:10])
    out = {"id": s.id, "n_clear": n, "first": min(dates) if dates else None, "last": max(dates) if dates else None, "clusters": []}
    if not n: return out
    pers = hits >= 3
    lab, k = ndimage.label(ndimage.binary_closing(pers, iterations=1), structure=np.ones((3, 3)))
    to = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    for i in range(1, k + 1):
        rr, cc = np.where((lab == i) & pers)
        if len(rr) == 0: continue
        w = hits[rr, cc]
        xs, ys = rasterio.transform.xy(tr, rr, cc)
        lo, la = to.transform(np.average(xs, weights=w), np.average(ys, weights=w))
        out["clusters"].append({"lat": round(float(la), 5), "lon": round(float(lo), 5), "n_px": int(len(rr)),
                                "max_hot_scenes": int(w.max()), "share": round(float(w.max()) / n, 2),
                                "km_from_current": round(float(haversine_km(s.lat, s.lon, la, lo)), 2)})
    out["clusters"].sort(key=lambda c: (-c["max_hot_scenes"], -c["n_px"]))
    out["clusters"] = out["clusters"][:6]
    return out

if __name__ == "__main__":
    ids = sys.argv[1].split(",")
    sites = load_sites(ids=ids)
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(probe, sites))
    json.dump(res, open(sys.argv[2], "w"), indent=1)
    for r in res:
        print(r["id"], r["n_clear"], r.get("first"), r.get("last"))
        for c in r.get("clusters", []): print("   ", c)
