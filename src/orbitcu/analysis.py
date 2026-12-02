"""Daily analysis jobs run after the downloads (``infra/scripts/daily.sh``).

Until December 2026 these steps were study scripts started by hand (``scripts/``). They are
now ``orbitcu`` commands, so the daily Kubernetes job can run them:

* ``orbitcu era5-update``     ERA5 cloud cover and wind per smelter, appended day by day;
* ``orbitcu activity-index``  weekly running / stopped status, world index, dated stops,
                               and the S-NPP-only index used by the trading rule;
* ``orbitcu nowcast-china``   monthly nowcast of Chinese refined copper (NBS), with its
                               out-of-sample record;
* ``orbitcu trading-signal``  weekly position of the frozen candidate rule.

The commands read and write the *results folder* (the project data folder: ``activity_index/``,
``production/``, ``image_scores/``, ``nowcast/``, ``trading/``), the folder that the results
page reads (``orbitcu sitemap --data``). History stays as it was computed; only the new days
are added and the recent weeks recomputed with the same rules, so a daily run is a few seconds.
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from . import activity_index as A
from .production import haversine_km
from .sites import REPO_ROOT, load_sites

REF_DIR = REPO_ROOT / "data" / "reference"


@dataclass
class _Legnica:  # located from heat (not in the registry: the registry counts it with Glogow)
    id: str = "PL-LEGNICA"
    name: str = "Legnica"
    country: str = "Poland"
    lat: float = 51.18
    lon: float = 16.115
    capacity_kt: float = 160.0


def index_sites():
    return load_sites() + [_Legnica()]


# start of operation: before these dates a site is not counted (same as the study scripts)
START_INDEX = {"CD-KAMOA": "2025-12-29", "IN-KUTCH": "2024-03-28"}
START_SNPP = {"CD-KAMOA": "2025-12-29", "IN-KUTCH": "2024-03-28", "ID-MANYAR": "2024-06-01",
              "CN-CHIFENG-YJ": "2019-01-01", "CN-SOUTHEAST": "2018-10-01"}
SNPP_RECOMPUTE_FROM = "2022-01-01"   # earlier S-NPP weeks keep the 2012-2018 ERA5 inputs
SENSOR_DIRS = {"snpp": "VIIRS_SNPP", "noaa20": "VIIRS_NOAA20"}


def _today(s: str | None) -> pd.Timestamp:
    return pd.Timestamp(s) if s else pd.Timestamp(date.today())


# ------------------------------------------------------------------------------ ERA5
_RANGE = re.compile(r"_(\d{4}-\d{2}-\d{2})_(\d{4}-\d{2}-\d{2})\.parquet$")


def covered_until(folder: Path, site_id: str) -> pd.Timestamp | None:
    """Last day already downloaded for a site (files are named ``<site>_<start>_<end>.parquet``)."""
    ends = [pd.Timestamp(m.group(2)) for f in Path(folder).glob(f"{site_id}_*.parquet")
            if (m := _RANGE.search(f.name)) and f.name[: -len(m.group(0))] == site_id]
    return max(ends) if ends else None


def era5_update(sites, out: Path, start: str, today: pd.Timestamp, latency_days: int = 6,
                fetch_tcc=None, fetch_wind=None, workers: int = 4) -> list[str]:
    """Append the missing days of hourly ERA5 cloud cover (``out/era5_tcc``) and wind
    (``out/era5_ts``) for every site, from the day after the last file up to
    ``today - latency_days`` (ERA5 is published about 5 days late). Unlike ``orbitcu era5``,
    nothing is overwritten: each call adds one file per site with only the new days.
    Returns the sites that failed (printed with ``SKIPPED``; the next run retries them)."""
    from .ingest import era5

    fetch_tcc = fetch_tcc or (lambda s, a, b: era5.retrieve_cloud_timeseries(s.lat, s.lon, s.id, a, b, out))
    fetch_wind = fetch_wind or (lambda s, a, b: era5.retrieve_timeseries(s, a, b, out))
    from concurrent.futures import ThreadPoolExecutor

    end = (today - pd.Timedelta(days=latency_days)).normalize()
    failed = []
    for kind, sub, fn in [("cloud", "era5_tcc", fetch_tcc), ("wind", "era5_ts", fetch_wind)]:
        todo = []
        for s in sites:
            last = covered_until(out / sub, s.id)
            first = pd.Timestamp(start) if last is None else last + pd.Timedelta(days=1)
            if first <= end:
                todo.append((s, first))

        def one(job, kind=kind, fn=fn):
            s, first = job
            try:
                fn(s, f"{first:%Y-%m-%d}", f"{end:%Y-%m-%d}")
                return None
            except Exception as e:  # noqa: BLE001 - one site must not stop the others
                print(f"SKIPPED {s.id} ERA5 {kind} {first:%Y-%m-%d}..{end:%Y-%m-%d}: {type(e).__name__}: {e}"[:300],
                      flush=True)
                return f"{s.id} {kind}"
        with ThreadPoolExecutor(max(1, workers)) as ex:
            bad = [r for r in ex.map(one, todo) if r]
        failed += bad
        print(f"ERA5 {kind}: {len(todo) - len(bad)} sites updated up to {end:%Y-%m-%d} -> {out / sub}", flush=True)
    return failed


def main_era5(argv=None):
    p = argparse.ArgumentParser(prog="orbitcu era5-update",
                                description="Append the missing days of ERA5 cloud cover and wind per smelter.")
    p.add_argument("--out", type=Path, default=Path("output"), help="writes <out>/era5_tcc and <out>/era5_ts")
    p.add_argument("--start", default="2025-01-01", help="first day when a site has no file yet")
    p.add_argument("--sites", nargs="*")
    p.add_argument("--workers", type=int, default=4, help="parallel CDS requests (each takes about 40 s)")
    p.add_argument("--today", default=None, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    sites = [s for s in index_sites() if not a.sites or s.id in a.sites]
    era5_update(sites, a.out, a.start, _today(a.today), workers=a.workers)


# ------------------------------------------------------------------------------ VIIRS day masks
def masks_from_firms(firms_dir: Path, sites, radius_km: float = 1.5) -> pd.DataFrame:
    """Compact day masks (site, month, hex mask with bit d-1 = day d, detections, summed FRP)
    from the monthly VIIRS files of ``orbitcu statusmap`` (``<firms_dir>/<site>/<YYYY-MM>.parquet``).
    A month file that exists but is empty means "observed, nothing hot" (mask 0)."""
    rows = []
    for s in sites:
        for f in sorted((Path(firms_dir) / s.id).glob("*.parquet")):
            month = f.stem
            d = pd.read_parquet(f)
            bits, n, frp = 0, 0, 0.0
            if len(d):
                near = d[haversine_km(d["latitude"].values, d["longitude"].values, s.lat, s.lon) <= radius_km]
                for day in pd.to_datetime(near["acq_date"]).dt.day.unique():
                    bits |= 1 << (int(day) - 1)
                n, frp = len(near), float(near["frp"].sum()) if "frp" in near else 0.0
            rows.append({"site_id": s.id, "month": month, "mask": f"{bits:x}", "n_det": n, "frp_sum": round(frp)})
    return pd.DataFrame(rows, columns=["site_id", "month", "mask", "n_det", "frp_sum"])


def merge_masks(*frames: pd.DataFrame) -> pd.DataFrame:
    """OR the masks of the same site and month (several files or sensors)."""
    m = pd.concat([f for f in frames if f is not None and len(f)], ignore_index=True)
    m["bits"] = m["mask"].astype(str).map(lambda x: int(x, 16))
    g = m.groupby(["site_id", "month"], as_index=False).agg(bits=("bits", lambda b: int(np.bitwise_or.reduce(b.to_numpy()))),
                                                           n_det=("n_det", "sum"), frp_sum=("frp_sum", "sum"))
    g["mask"] = g["bits"].map(lambda b: f"{b:x}")
    return g[["site_id", "month", "mask", "n_det", "frp_sum"]]


def _read_masks(path: Path) -> pd.DataFrame | None:
    return pd.read_csv(path, dtype={"mask": str}) if Path(path).exists() else None


def _hot_days(masks: pd.DataFrame, since: pd.Timestamp) -> pd.DataFrame:
    hot = []
    for r in masks.itertuples(index=False):
        p, bits = pd.Period(r.month, "M"), int(str(r.mask), 16)
        if p.end_time < since:
            continue
        hot += [(r.site_id, p.start_time + pd.Timedelta(days=d)) for d in range(p.days_in_month) if bits >> d & 1]
    return pd.DataFrame(hot, columns=["site_id", "day"]).drop_duplicates().assign(hot=True)


# ------------------------------------------------------------------------------ activity index
def _extend_daily(base: pd.DataFrame, masks: pd.DataFrame, sites, tcc_dir: Path | None, end: pd.Timestamp) -> pd.DataFrame:
    """Daily flags: the stored days as they are, plus new days (VIIRS masks + ERA5 clear sky)."""
    base = base.copy()
    base["day"] = pd.to_datetime(base["day"])
    last = base["day"].max()
    if tcc_dir is None or not Path(tcc_dir).exists() or end <= last:
        return base
    new = A.daily_flags(masks, sites, tcc_dir, f"{last + pd.Timedelta(days=1):%Y-%m-%d}", f"{end:%Y-%m-%d}")
    new = new[new["has_cloud"]]           # a day without ERA5 yet is left for the next run
    return pd.concat([base, new], ignore_index=True).sort_values(["site_id", "day"], ignore_index=True)


def _snpp_daily(results: Path, masks_snpp: pd.DataFrame, clear: pd.DataFrame) -> pd.DataFrame:
    """S-NPP-only daily flags from mid-2018 (rule of scripts/activity_index_snpp_2012_2026.py)."""
    clear = clear[clear["day"] >= pd.Timestamp("2018-07-01")][["site_id", "day", "clear", "has_cloud"]]
    hot = _hot_days(masks_snpp, pd.Timestamp("2018-07-01"))
    d = clear.merge(hot, on=["site_id", "day"], how="left")
    d["hot"] = d["hot"].astype("boolean").fillna(False).astype(bool)
    return d[["site_id", "day", "hot", "clear", "has_cloud"]].sort_values(["site_id", "day"], ignore_index=True)


def _drop_before_start(st: pd.DataFrame, start: dict) -> pd.DataFrame:
    keep = pd.Series(True, index=st.index)
    for sid, d0 in start.items():
        keep &= ~((st["site_id"] == sid) & (st["week_end"] < pd.Timestamp(d0)))
    return st[keep]


def activity_index_job(results: Path, firms_dirs: dict, tcc_dir: Path | None, scores_dir: Path | None,
                       today: pd.Timestamp) -> dict:
    """Update ``results/activity_index`` (two-satellite index used by the results page, the
    surprise flags and the nowcast) and ``results/activity_index/snpp_2012_2026`` (S-NPP-only
    index of the frozen trading rule) with the days downloaded since the last run."""
    sites = index_sites()
    ai, prod = results / "activity_index", results / "production"
    live = {k: masks_from_firms(Path(d), sites) for k, d in firms_dirs.items() if d and Path(d).exists()}
    for k, m in live.items():
        m.to_csv(prod / f"{k}_site_masks_live.csv", index=False)
    base = {k: _read_masks(prod / f"{k}_site_masks.csv") for k in SENSOR_DIRS}
    masks_all = merge_masks(*base.values(), *live.values())

    end = (today - pd.Timedelta(days=1)).normalize()
    daily = _extend_daily(pd.read_parquet(ai / "daily_flags.parquet"), masks_all, sites, tcc_dir, end)
    # keep the stored file's layout (string day) so a rerun reads the same thing
    daily.assign(day=daily["day"]).to_parquet(ai / "daily_flags.parquet")

    A.WINDOW_DAYS = 56
    st = A.weekly_status(daily, reference="seasonal", min_ref=0.3)
    scores = _image_scores(results, scores_dir)
    st = A.weekly_surprise(st, scores)
    st.to_csv(ai / "weekly_status.csv", index=False)
    idx = A.capacity_index(st, sites, start_dates=START_INDEX)
    idx.to_csv(ai / "weekly_index.csv", index=False)
    ev = A.detect_events(st)
    ev.to_csv(ai / "events.csv", index=False)
    known = pd.read_csv(REF_DIR / "known_events.csv")
    A.match_known(ev, known).to_csv(ai / "known_vs_satellite.csv", index=False)

    # S-NPP only (trading rule): weeks before SNPP_RECOMPUTE_FROM are kept as stored
    sn = ai / "snpp_2012_2026"
    snpp_masks = merge_masks(_read_masks(prod / "snpp_site_masks_2012_2018.csv"), base["snpp"], live.get("snpp"))
    sd = _snpp_daily(results, snpp_masks, daily)
    s2 = _drop_before_start(A.weekly_status(sd, reference="seasonal", min_ref=0.3), START_SNPP)
    old = pd.read_csv(sn / "weekly_status.csv", parse_dates=["week_end"]) if (sn / "weekly_status.csv").exists() else None
    cut = pd.Timestamp(SNPP_RECOMPUTE_FROM)
    s2 = pd.concat([old[old.week_end < cut] if old is not None else None, s2[s2.week_end >= cut]], ignore_index=True)
    sn.mkdir(parents=True, exist_ok=True)
    s2.to_csv(sn / "weekly_status.csv", index=False)
    i2 = A.capacity_index(s2, sites)
    i2["total_kt"] = i2.week_end.map(lambda d: sum(s.capacity_kt or 0 for s in sites
                                                   if s.id not in START_SNPP or d >= pd.Timestamp(START_SNPP[s.id])))
    i2["coverage"] = i2.known_kt / i2.total_kt
    i2.to_csv(sn / "weekly_index.csv", index=False)
    A.detect_events(s2).to_csv(sn / "events.csv", index=False)

    last = idx.iloc[-1]
    info = {"last_day": f"{daily['day'].max():%Y-%m-%d}", "last_week": f"{last.week_end:%Y-%m-%d}",
            "running_share": round(float(last.running_share), 3), "coverage": round(float(last.coverage), 3),
            "n_stopped": int(last.n_stopped), "events": len(ev)}
    print(f"activity index: days up to {info['last_day']}, last week {info['last_week']}: "
          f"running share {info['running_share']:.1%} (coverage {info['coverage']:.0%}), "
          f"{info['n_stopped']} sites stopped; {len(ev)} dated events", flush=True)
    return info


def _image_scores(results: Path, scores_dir: Path | None) -> pd.DataFrame:
    from . import hotspot
    parts = []
    f = results / "image_scores" / "image_scores_all.parquet"
    if f.exists():
        parts.append(pd.read_parquet(f))
    if scores_dir is not None and Path(scores_dir).exists():
        from .image_scores import load
        new = load(Path(scores_dir))
        if len(new):
            parts.append(new)
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, ignore_index=True)
    return hotspot.dedupe_scores(d) if len(parts) > 1 else d


def main_index(argv=None):
    p = argparse.ArgumentParser(prog="orbitcu activity-index",
                                description="Update the weekly activity index and dated events with the new days.")
    p.add_argument("--results", type=Path, required=True, help="results folder (activity_index/, production/, ...)")
    p.add_argument("--firms-dir", type=Path, default=Path("cache/firms_hist"), help="S-NPP months of orbitcu statusmap")
    p.add_argument("--firms-dir-noaa20", type=Path, default=Path("cache/firms_hist_noaa20"),
                   help="NOAA-20 months of orbitcu statusmap --sensor VIIRS_NOAA20")
    p.add_argument("--tcc-dir", type=Path, default=Path("output/era5_tcc"), help="ERA5 cloud cover of era5-update")
    p.add_argument("--scores-dir", type=Path, default=Path("output/image_scores"), help="new image scores")
    p.add_argument("--today", default=None, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    activity_index_job(a.results, {"snpp": a.firms_dir, "noaa20": a.firms_dir_noaa20}, a.tcc_dir, a.scores_dir,
                       _today(a.today))


# ------------------------------------------------------------------------------ China nowcast
LAG_DAYS = 5
MIN_TRAIN = 20
NOWCAST_MODELS = {"B3": ["x_b1"], "S1": ["x_b1", "share_dev"], "S2": ["x_b1", "share_dev", "share_yoy"],
                  "S3": ["share_dev"]}


def _nbs(official: pd.DataFrame):
    nbs = official[official.source == "NBS"]
    lvl = nbs[nbs.metric == "refined_copper_output_month"].copy()
    lvl["month"] = pd.PeriodIndex(lvl.period, freq="M")
    ytd = nbs[nbs.metric == "refined_copper_output_ytd"].copy()
    ytd["month"] = pd.PeriodIndex(ytd.period, freq="M")
    jf = ytd[ytd.month.dt.month == 2]
    y = lvl.set_index("month").value * 10.0
    pub = pd.to_datetime(lvl.set_index("month").published_at)
    return y, pub, jf.set_index("month").value * 10.0 / 2, pd.to_datetime(jf.set_index("month").published_at)


def china_share(status: pd.DataFrame, sites) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    """Monthly share of the watched Chinese capacity that runs, its deviation from the median of
    the previous 12 months, its change on a year, and the share of capacity with a known status."""
    sid = {s.id: s for s in sites}
    cn = [k for k, v in sid.items() if v.country == "China"]
    s = status[status.site_id.isin(cn) & (status.status != "unknown")].copy()
    s["cap"] = s.site_id.map(lambda x: sid[x].capacity_kt)
    s["run"] = (s.status == "running") * s.cap
    s["month"] = pd.to_datetime(s.week_end).dt.to_period("M")
    g = s.groupby("month").agg(run=("run", "sum"), cap=("cap", "sum"))
    share = 100 * g.run / g.cap
    dev = share - share.shift(1).rolling(12, min_periods=8).median()
    yoy = share - share.shift(12)
    cover = s.groupby(["month", "week_end"]).cap.sum().groupby(level=0).mean() / sum(sid[k].capacity_kt for k in cn)
    return share, dev, yoy, cover


def _benchmarks(y, pub, jf_kt, jf_pub):
    def known(m, day):
        if m.month in (1, 2):
            mm = pd.Period(year=m.year, month=2, freq="M")
            return jf_kt[mm] if mm in jf_pub.index and jf_pub[mm] < day else None
        return y[m] if m in pub.index and pub[m] < day else None

    def last_value(m, day):
        p = m - 1
        while p >= m - 6:
            v = known(p, day)
            if v is not None:
                return v
            p -= 1
        return None

    def seasonal_trend(m, day):
        base = known(m - 12, day)
        if base is None:
            return None
        num = den = 0.0
        k, p = 0, m - 1
        while k < 3 and p >= m - 10:
            a, b = known(p, day), known(p - 12, day)
            if a is not None and b is not None and p.month != 1:
                num += a
                den += b
                k += 1
            p -= 1
        return base * num / den if k == 3 else None
    return last_value, seasonal_trend


def nowcast_china(status: pd.DataFrame, official: pd.DataFrame, sites, today: pd.Timestamp) -> dict:
    """Out-of-sample record (same rules as scripts/nowcast_china.py) and the live nowcast of every
    complete month whose NBS figure is not out yet. The nowcast of month m is made 5 days after
    its end; every model is refitted on the months released before that day."""
    y, pub, jf_kt, jf_pub = _nbs(official)
    share, dev, yoy, cover = china_share(status, sites)
    last_value, seasonal_trend = _benchmarks(y, pub, jf_kt, jf_pub)

    def row(m, day):
        return dict(month=m, nowcast_day=day, release=pub.get(m, pd.NaT), y=y.get(m, np.nan),
                    B1=last_value(m, day), B2=seasonal_trend(m, day), share=share.get(m), share_dev=dev.get(m),
                    share_yoy=yoy.get(m), coverage=cover.get(m))

    F = pd.DataFrame([row(m, m.end_time.normalize() + pd.Timedelta(days=LAG_DAYS)) for m in y.index]).set_index("month")
    F["lead_days"] = (F.release - F.nowcast_day).dt.days
    F = F.dropna(subset=["B1", "B2"])
    F["z"] = np.log(F.y / F.B2)
    F["x_b1"] = np.log(F.B1 / F.B2)
    E = F[F.index >= F.share_dev.first_valid_index()].dropna(subset=["share_dev", "share_yoy"]).copy()

    def fit(tr, cols):
        X = np.column_stack([np.ones(len(tr))] + [tr[c].to_numpy(float) for c in cols])
        beta, *_ = np.linalg.lstsq(X, tr.z.to_numpy(float), rcond=None)
        res = tr.z.to_numpy(float) - X @ beta
        return beta, res.std(ddof=X.shape[1])

    pred = {k: {} for k in ["B1", "B2", *NOWCAST_MODELS]}
    coefs = []
    for m in E.index:
        day = E.nowcast_day[m]
        tr = E[(E.index < m) & (E.release < day)]
        if len(tr) < MIN_TRAIN:
            continue
        pred["B1"][m], pred["B2"][m] = (E.B1[m], None), (E.B2[m], None)
        for name, cols in NOWCAST_MODELS.items():
            beta, sd = fit(tr, cols)
            x = np.r_[1.0, [E[c][m] for c in cols]]
            pred[name][m] = (E.B2[m] * np.exp(x @ beta), sd)
            coefs.append(dict(month=str(m), model=name, **{c: b for c, b in zip(["const", *cols], beta)}))

    def band(past_err, sd):
        if len(past_err) >= 12:
            return np.quantile(past_err, [0.10, 0.90, 0.05, 0.95])
        if sd is None:
            sd = np.std(past_err, ddof=1) if len(past_err) >= 5 else 0.05
        return np.array([-1.2816, 1.2816, -1.6449, 1.6449]) * sd

    out, errors = [], {}
    for name, d in pred.items():
        past_err = []
        for m in sorted(d):
            hat, sd = d[m]
            q = band(past_err, sd)
            out.append(dict(month=str(m), model=name, nowcast_kt=hat, actual_kt=E.y[m],
                            lo80=hat * np.exp(q[0]), hi80=hat * np.exp(q[1]), lo90=hat * np.exp(q[2]), hi90=hat * np.exp(q[3]),
                            prev_kt=E.B1[m], B2=E.B2[m], nowcast_day=E.nowcast_day[m].date(), release=E.release[m].date()))
            past_err.append(np.log(E.y[m] / hat))
        errors[name] = past_err
    R = pd.DataFrame(out)
    R["err_kt"] = R.nowcast_kt - R.actual_kt
    R["ape"] = 100 * R.err_kt.abs() / R.actual_kt
    R["dir_hit"] = np.sign(R.nowcast_kt - R.prev_kt) == np.sign(R.actual_kt - R.prev_kt)
    R["surp_hit"] = np.sign(R.nowcast_kt - R.B2) == np.sign(R.actual_kt - R.B2)
    R["in80"] = (R.actual_kt >= R.lo80) & (R.actual_kt <= R.hi80)
    R["in90"] = (R.actual_kt >= R.lo90) & (R.actual_kt <= R.hi90)

    def dm(e, ref):
        """Diebold-Mariano on absolute errors (negative t: better than the reference), HAC lag 2."""
        from scipy import stats
        d = e.abs().to_numpy() - ref.abs().to_numpy()
        n, dbar = len(d), d.mean()
        gam = [np.mean((d[k:] - dbar) * (d[:n - k] - dbar)) for k in range(3)]
        v = (gam[0] + 2 * sum((1 - k / 3) * gam[k] for k in (1, 2))) / n
        t = dbar / np.sqrt(v)
        return t, 2 * stats.t.sf(abs(t), n - 1)

    ref = R[R.model == "B3"].set_index("month").err_kt
    summ = []
    for name, d in R.groupby("model", sort=False):
        nz = d.prev_kt != d.actual_kt
        t, pv = dm(d.set_index("month").err_kt.reindex(ref.index), ref) if name != "B3" else (np.nan, np.nan)
        summ.append(dict(model=name, n=len(d), first=d.month.iloc[0], last=d.month.iloc[-1],
                         mae_kt=d.err_kt.abs().mean(), mape_pct=d.ape.mean(), rmse_kt=np.sqrt((d.err_kt ** 2).mean()),
                         bias_kt=d.err_kt.mean(), dir_hit=d.dir_hit[nz].mean() if name != "B1" else np.nan,
                         surprise_sign_hit=d.surp_hit.mean() if name != "B2" else np.nan,
                         cover80=d.in80.mean(), cover90=d.in90.mean(), width80_kt=(d.hi80 - d.lo80).mean(),
                         dm_t_vs_B3=t, dm_p_vs_B3=pv))
    S = pd.DataFrame(summ)

    # live: complete months (5 days after their end) with a satellite share and no NBS figure yet
    live = []
    LIVE_COLS = ["month", "model", "nowcast_kt", "lo80", "hi80", "prev_kt", "B2", "share", "share_dev", "coverage",
                 "made_on", "note"]
    last_release = y.index.max()
    m = last_release + 1
    while m.end_time.normalize() + pd.Timedelta(days=LAG_DAYS) <= today:
        r = row(m, today)
        if r["B1"] is None or r["B2"] is None or pd.isna(r["share_dev"]) or pd.isna(r["share_yoy"]):
            live.append(dict(month=str(m), model="S1", nowcast_kt=np.nan,
                             note="missing input: NBS figures older than 6 months or no satellite share"))
            m += 1
            continue
        tr = E[E.release < today]
        x_b1 = np.log(r["B1"] / r["B2"])
        for name in ["B3", "S1"]:
            beta, sd = fit(tr, NOWCAST_MODELS[name])
            vals = {"x_b1": x_b1, "share_dev": r["share_dev"], "share_yoy": r["share_yoy"]}
            hat = r["B2"] * np.exp(np.r_[1.0, [vals[c] for c in NOWCAST_MODELS[name]]] @ beta)
            q = band(errors.get(name, []), sd)
            live.append(dict(month=str(m), model=name, nowcast_kt=hat, lo80=hat * np.exp(q[0]), hi80=hat * np.exp(q[1]),
                             prev_kt=r["B1"], B2=r["B2"], share=r["share"], share_dev=r["share_dev"],
                             coverage=r["coverage"], made_on=f"{today:%Y-%m-%d}", note=""))
        m += 1
    return {"backtest": R, "summary": S, "coefficients": pd.DataFrame(coefs),
            "inputs": F.drop(columns=["z"]), "live": pd.DataFrame(live, columns=LIVE_COLS), "last_release": str(last_release)}


def main_nowcast(argv=None):
    p = argparse.ArgumentParser(prog="orbitcu nowcast-china",
                                description="Nowcast of China's monthly refined copper output (NBS) from the weekly status.")
    p.add_argument("--results", type=Path, required=True, help="reads activity_index/weekly_status.csv, writes nowcast/")
    p.add_argument("--official", type=Path, default=REF_DIR / "official_stats.csv",
                   help="official statistics with release dates (update the NBS rows each month)")
    p.add_argument("--today", default=None, help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    today = _today(a.today)
    st = pd.read_csv(a.results / "activity_index" / "weekly_status.csv", parse_dates=["week_end"])
    r = nowcast_china(st, pd.read_csv(a.official), index_sites(), today)
    out = a.results / "nowcast"
    out.mkdir(parents=True, exist_ok=True)
    r["backtest"].round(3).to_csv(out / "china_nowcast_backtest.csv", index=False)
    r["summary"].round(4).to_csv(out / "china_nowcast_summary.csv", index=False)
    r["coefficients"].round(5).to_csv(out / "china_nowcast_coefficients.csv", index=False)
    r["inputs"].round({c: 4 for c in r["inputs"].select_dtypes("number").columns}).to_csv(out / "china_nowcast_inputs.csv")
    r["live"].round(3).to_csv(out / "china_nowcast_live.csv", index=False)
    s1 = r["summary"].set_index("model")
    print(f"China nowcast: last NBS month {r['last_release']}; out-of-sample error S1 {s1.mape_pct['S1']:.2f} % "
          f"vs B3 {s1.mape_pct['B3']:.2f} % ({int(s1.n['S1'])} months)", flush=True)
    lv = r["live"]
    if lv.empty:
        print("no month waiting for its NBS figure", flush=True)
    for x in lv[lv.model == "S1"].itertuples(index=False):
        if pd.isna(x.nowcast_kt):
            print(f"SKIPPED {x.month}: {x.note}", flush=True)
        else:
            print(f"live nowcast {x.month}: {x.nowcast_kt:.0f} kt (80 % range {x.lo80:.0f}-{x.hi80:.0f})", flush=True)


# ------------------------------------------------------------------------------ trading signal
def candidate_signal(status: pd.DataFrame, sites, rule: dict | None = None) -> pd.DataFrame:
    """Weekly position of the frozen candidate rule (data/trading/frozen_rule_forward.json):
    running share of the Americas smelters (S-NPP-only status, defined when at least half of
    the region's capacity has a known status) -> 8-week change / std of past 8-week changes
    (52 weeks, min 26, lagged one week) -> 4-week mean -> sign -> mean over the last 8 weeks.
    ``position`` > 0: long the cable makers (Furukawa, Sumitomo Electric, Fujikura) against the
    Nikkei 225; traded on ``trade_monday`` (8 days after the satellite week ends). Sizing to 10 %
    volatility is done with the prices at trading time."""
    sid = {s.id: s for s in sites}
    am = ["Chile", "Peru", "DR Congo"]
    st = status.copy()
    st["week_end"] = pd.to_datetime(st.week_end)
    st["cap"] = st.site_id.map(lambda x: sid[x].capacity_kt or 0 if x in sid else 0)
    st["country"] = st.site_id.map(lambda x: sid[x].country if x in sid else "")
    st = st[st.country.isin(am)]
    k = st[st.status != "unknown"].assign(run=lambda z: (z.status == "running") * z.cap)
    g = k.groupby("week_end")[["run", "cap"]].sum()
    tot = st.groupby("week_end").cap.sum()
    weeks = pd.DatetimeIndex(sorted(st.week_end.unique()))
    share = (g.run / g.cap).where(g.cap >= 0.5 * tot.reindex(g.index)).reindex(weeks)
    ch = share - share.shift(8)
    z = (ch / ch.shift(1).rolling(52, min_periods=26).std()).rolling(4, min_periods=1).mean()
    sign = np.sign(z)
    pos = sign.rolling(8, min_periods=1).mean()
    return pd.DataFrame({"week_end": weeks, "trade_monday": weeks + pd.Timedelta(days=8),
                         "americas_share": share.to_numpy(), "change_8w": ch.to_numpy(), "z": z.to_numpy(),
                         "sign": sign.to_numpy(), "position": pos.to_numpy()})


def main_signal(argv=None):
    p = argparse.ArgumentParser(prog="orbitcu trading-signal",
                                description="Weekly position of the frozen candidate trading rule.")
    p.add_argument("--results", type=Path, required=True,
                   help="reads activity_index/snpp_2012_2026/weekly_status.csv, writes trading/candidate_signal_*")
    a = p.parse_args(argv)
    st = pd.read_csv(a.results / "activity_index" / "snpp_2012_2026" / "weekly_status.csv")
    sig = candidate_signal(st, index_sites())
    out = a.results / "trading"
    out.mkdir(parents=True, exist_ok=True)
    sig.round({"americas_share": 4, "change_8w": 4, "z": 4, "sign": 4, "position": 4}).to_csv(
        out / "candidate_signal_weekly.csv", index=False)
    last = sig.iloc[-1]
    flat_why = ""
    if pd.isna(last.position):  # no defined sign in the last 8 weeks: the rule holds nothing
        last = last.copy()
        last["position"] = 0.0
        flat_why = (" (no signal: the Americas share was undefined, less than half of the region's capacity seen, "
                    "or defined for less than 8 weeks)")
    side = "long" if last.position > 0 else ("short" if last.position < 0 else "flat")
    latest = {"week_end": f"{last.week_end:%Y-%m-%d}", "trade_monday": f"{last.trade_monday:%Y-%m-%d}",
              "americas_share": None if pd.isna(last.americas_share) else round(float(last.americas_share), 3),
              "z": None if pd.isna(last.z) else round(float(last.z), 3), "position": round(float(last.position), 3),
              "meaning": (f"{side} the cable makers (5801.T, 5802.T, 5803.T) against the Nikkei 225, "
                          f"{abs(last.position):.0%} of the volatility-targeted size" if side != "flat"
                          else f"no position{flat_why}"),
              "rule": "data/trading/frozen_rule_forward.json"}
    (out / "candidate_signal_latest.json").write_text(json.dumps(latest, indent=1))
    print(f"trading signal for {latest['trade_monday']} (week ending {latest['week_end']}): "
          f"position {latest['position']:+.2f} = {latest['meaning']}", flush=True)
