"""New smelters for the cable-maker search: VIIRS S-NPP detections within 10 km of an approximate
position, from the FIRMS yearly country archives (viirs-snpp_YYYY_all_countries.zip).
Usage: python cable_new_sites_extract.py ARCHIVE_DIR OUT_DIR YEAR [YEAR ...]"""
import sys, os, zipfile, numpy as np, pandas as pd
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
from orbitcu.geolocate import haversine_km
# id, archive country, approximate lat, lon, capacity kt Cu (blister/anode), operator
NEW = [("CL-POTRERILLOS", "Chile", -26.43, -69.48, 160, "Codelco"),
       ("CL-PAIPOTE", "Chile", -27.39, -70.27, 90, "ENAMI"),
       ("CL-ALTONORTE", "Chile", -23.77, -70.33, 290, "Glencore"),
       ("CL-VENTANAS", "Chile", -32.745, -71.48, 120, "Codelco"),
       ("CL-CHAGRES", "Chile", -32.80, -70.95, 140, "Anglo American"),
       ("IN-TUTICORIN", "India", 8.79, 78.10, 400, "Vedanta"),
       ("ES-HUELVA", "Spain", 37.24, -6.94, 300, "Atlantic Copper"),
       ("SE-RONNSKAR", "Sweden", 64.68, 21.26, 230, "Boliden"),
       ("FI-HARJAVALTA", "Finland", 61.32, 22.14, 140, "Boliden"),
       ("ZM-MUFULIRA", "Zambia", -12.54, 28.24, 200, "Mopani"),
       ("ZM-KANSANSHI", "Zambia", -12.10, 26.42, 300, "First Quantum"),
       ("ZM-CHAMBISHI", "Zambia", -12.65, 28.07, 250, "CNMC"),
       ("AU-MOUNTISA", "Australia", -20.72, 139.48, 300, "Glencore"),
       ("AU-OLYMPICDAM", "Australia", -30.44, 136.88, 220, "BHP"),
       ("PH-PASAR", "Philippines", 10.93, 124.43, 215, "PASAR"),
       ("MX-LACARIDAD", "Mexico", 30.37, -109.68, 350, "Grupo Mexico"),
       ("US-MIAMI", "United_States", 33.41, -110.86, 200, "Freeport"),
       ("US-KENNECOTT", "United_States", 40.72, -112.20, 300, "Rio Tinto"),
       ("BR-CAMACARI", "Brazil", -12.67, -38.30, 280, "Paranapanema"),
       ("NA-TSUMEB", "Namibia", -19.24, 17.71, 70, "Dundee")]
if __name__ == "__main__":
    adir, out, years = sys.argv[1], sys.argv[2], [int(y) for y in sys.argv[3:]]
    os.makedirs(out, exist_ok=True)
    for y in years:
        z = zipfile.ZipFile(os.path.join(adir, f"viirs-snpp_{y}_all_countries.zip")); names = set(z.namelist())
        rows = []
        for c in sorted({n[1] for n in NEW}):
            name = f"viirs-snpp/{y}/viirs-snpp_{y}_{c}.csv"
            if name not in names: print("missing", name); continue
            for ch in pd.read_csv(z.open(name), usecols=["latitude", "longitude", "acq_date", "acq_time", "frp", "confidence"], chunksize=500000):
                for sid, cc, lat, lon, *_ in NEW:
                    if cc != c: continue
                    q = ch[(ch.latitude.sub(lat).abs() < 0.1) & (ch.longitude.sub(lon).abs() < 0.12)]
                    q = q[haversine_km(q.latitude.values, q.longitude.values, lat, lon) <= 10.0]
                    if len(q): rows.append(q.assign(site_id=sid))
        d = pd.concat(rows, ignore_index=True) if rows else pd.DataFrame()
        d.to_parquet(os.path.join(out, f"new_sites_{y}.parquet")); print(y, len(d), flush=True)
