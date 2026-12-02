"""Interactive smelter map built from the project's computed results.

One self-contained HTML page (base map, fonts, d3 and topojson-client embedded; no network at view time)
that shows, for each registry smelter:

* its current position (and the previous one when the team moved it);
* the weekly activity status from VIIRS night heat and the dated stop / restart
  events (``activity_index``);
* the fast VIIRS-only stop alerts;
* quarterly copper output estimated from heat against the published figures
  (``production``);
* the surprise alerts (VIIRS flag, else the share of hot Sentinel-2/Landsat images);
* the monthly image heat score (share of clear images with a confirmed hot spot);
* the annual SO2 emission estimate where the plume is visible (version-corrected);

plus two world panels: the capacity-weighted running share and the China index
against the official NBS refined copper statistic.

Nothing is recomputed here: the page reads the result files, so after any
recomputation (new positions, new months) rebuild it with::

    orbitcu sitemap --data <project data dir> --out figures/carte_statut_fonderies.html

``--data`` is the folder that holds ``activity_index/``, ``production/``,
``image_scores/``, ``so2/`` and ``trading/`` (the project's shared data folder).
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .sites import REGISTRY_DIR, SITES_CSV

TEMPLATES = Path(__file__).resolve().parent / "templates"
VENDOR = {"https://cdn.jsdelivr.net/npm/d3@7.9.0/dist/d3.min.js": "d3.min.js",
          "https://cdn.jsdelivr.net/npm/topojson-client@3.1.0/dist/topojson-client.min.js": "topojson-client.min.js"}
FONT_FAMILIES = {"saira-condensed": "Saira Condensed", "ibm-plex-sans": "IBM Plex Sans", "ibm-plex-mono": "IBM Plex Mono"}

# Published figures and surprise cases are kept per reporting entity; a few
# entities cover several registry sites.
ENTITY_SITE = {"PL-KGHM": "PL-GLOGOW"}
ENTITY_NOTE = {"PL-GLOGOW": "KGHM publishes Glogow + Legnica together (electrolytic copper); "
                            "the estimate shown adds the two smelters."}
NOVIS_MAX_KNOWN = 0.10
# Sites whose SO2 plume is seen every year (see the SO2 section of the report).
SO2_SITES = ["RU-NORILSK-CU", "IR-SARCHESHMEH", "CN-JINCHANG"]
METRIC_LABEL = {
    "cathode_cu": "cathode copper", "anode_cu": "anode copper", "concentrate": "concentrate smelted",
    "cu_metal_ex_transbaikal": "copper metal (excl. Transbaikal)", "cu_sales": "copper sales",
    "cathode_cu_group_proxy": "group cathode (proxy)", "cu_country_proxy": "country total (proxy)",
}


def _metric(x) -> str:
    if pd.isna(x.metric):  # KGHM monthly sheet: electrolytic (cathode) copper
        return METRIC_LABEL["cathode_cu"] if x.site_id == "PL-KGHM" else "not stated"
    return METRIC_LABEL.get(x.metric, str(x.metric))


def _r(x, nd=3):
    if x is None or (isinstance(x, float) and not np.isfinite(x)) or pd.isna(x):
        return None
    return round(float(x), nd)


def _read(path: Path, **kw) -> pd.DataFrame:
    return pd.read_csv(path, **kw) if path.exists() else pd.DataFrame()


def surprise_alerts(prod: Path) -> pd.DataFrame:
    """Recommended surprise detector: the VIIRS flag when VIIRS flags, else the
    hot-image share flag (both thresholds fixed in advance, point in time)."""
    a = _read(prod / "images" / "surprise_r.csv")
    b = _read(prod / "images" / "surprise_r_img.csv")
    if a.empty:
        return a
    if not b.empty:
        a = a.merge(b[["entity", "period_start", "flag", "r_img"]], on=["entity", "period_start"],
                    how="left", suffixes=("", "_img"))
        a["flag_img"] = a["flag_img"].fillna(0)
        a["source"] = np.where(a["flag"] != 0, "VIIRS", np.where(a["flag_img"] != 0, "images", ""))
        a["flag"] = np.where(a["flag"] != 0, a["flag"], a["flag_img"])
    else:
        a["source"] = np.where(a["flag"] != 0, "VIIRS", "")
        a["r_img"] = np.nan
    return a


def build_data(data_dir: Path, sites_csv: Path = SITES_CSV) -> dict:
    ai, prod, img, so2 = (data_dir / d for d in ("activity_index", "production", "image_scores", "so2"))
    sites = pd.read_csv(sites_csv)
    moves = _read(REGISTRY_DIR / "position_changes.csv")
    moves = {r.site_id: r for r in moves.itertuples()} if not moves.empty else {}

    # weekly status: one shared week axis, per site a status string + ratio list
    ws = _read(ai / "weekly_status.csv")
    if not ws.empty:  # the first year has no seasonal reference: start at the first week with a known running site
        first = ws.loc[ws["status"] == "running", "week_end"].min()
        ws = ws[ws["week_end"] >= first]
    weeks = sorted(ws["week_end"].unique()) if not ws.empty else []
    wpos = {w: i for i, w in enumerate(weeks)}
    code = {"running": "r", "stopped": "s", "unknown": "u"}
    ev = _read(ai / "events.csv")
    fa = _read(data_dir / "trading" / "fast_alerts.csv")
    est = _read(prod / "estimates_quarterly.csv")
    rep = _read(prod / "reported_quarterly.csv")
    sur = surprise_alerts(prod)
    im = _read(img / "image_scores_monthly.csv")
    cov = _read(img / "site_coverage.csv")
    imall = pd.read_parquet(img / "image_scores_all.parquet") if (img / "image_scores_all.parquet").exists() else pd.DataFrame()
    if not imall.empty:
        imall = imall[imall["quality"].isin(["clear", "partial"])].copy()
        imall["day"] = pd.to_datetime(imall["acquired_at"], utc=True, format="mixed").dt.tz_localize(None).dt.normalize()
    so2a = _read(so2 / "version_correction" / "so2_annual_corrected.csv")
    if so2a.empty:
        so2a = _read(so2 / "results_2022_2026" / "so2_emissions_annual.csv")

    def for_site(df, sid, col="site_id"):
        if df.empty:
            return df
        keys = [sid] + [e for e, s in ENTITY_SITE.items() if s == sid]
        return df[df[col].isin(keys)]

    out = []
    for s in sites.itertuples(index=False):
        sid = s.id
        st = ["u"] * len(weeks)
        rr = [None] * len(weeks)
        sp = ["x"] * len(weeks)  # weekly surprise: d down, u up, n none, x unknown; upper case = decided by images
        has_sp = "surprise" in ws.columns
        for w in for_site(ws, sid).itertuples(index=False):
            i = wpos[w.week_end]
            st[i] = code.get(w.status, "u")
            rr[i] = _r(w.r, 2)
            if has_sp:
                c = {"down": "d", "up": "u", "none": "n"}.get(w.surprise, "x")
                sp[i] = c.upper() if c in "dun" and getattr(w, "surprise_source", "") == "images" else c
        events = [{"event": e.event, "start": e.est_start, "seen": e.seen_date, "end": e.end_week,
                   "weeks": int(e.weeks), "min_r": _r(e.min_r, 2)}
                  for e in for_site(ev, sid).itertuples(index=False)]
        alerts = [{"gap_start": a.gap_start, "alert": a.alert_date,
                   "restart": None if pd.isna(a.restart) else a.restart,
                   "gap_days": None if pd.isna(a.gap_days) else int(a.gap_days)}
                  for a in for_site(fa, sid).itertuples(index=False)]
        # production: estimate (KGHM: Glogow + Legnica), reported figures
        e = est[est["site_id"].isin(["PL-GLOGOW", "PL-LEGNICA"] if sid == "PL-GLOGOW" else [sid])] if not est.empty else est
        estq = []
        if not e.empty:
            g = e.groupby("quarter").agg(est_kt=("est_kt", "sum"), normal_kt=("normal_kt", "sum"),
                                         r=("r", "mean"), basis=("rate_basis", "first"),
                                         visible=("visible", "all")).reset_index()
            estq = [{"q": q.quarter, "est": _r(q.est_kt, 1), "normal": _r(q.normal_kt, 1), "r": _r(q.r, 2),
                     "basis": q.basis, "visible": bool(q.visible)} for q in g.itertuples(index=False)]
        reported = [{"start": x.period_start, "end": x.period_end, "kt": _r(x.cu_kt, 1),
                     "metric": _metric(x), "published": str(x.published_at)[:10],
                     "source": None if pd.isna(x.source) else x.source} for x in for_site(rep, sid).itertuples(index=False)]
        surprises = []
        for x in for_site(sur, sid, "entity").itertuples(index=False):
            if x.flag == 0 and x.surprise == 0:
                continue
            surprises.append({"start": x.period_start, "end": x.period_end, "kt": _r(x.cu_kt, 1),
                              "naive": _r(x.naive_kt, 1), "surprise": int(x.surprise), "flag": int(x.flag),
                              "source": x.source, "lead": None if pd.isna(x.lead_days) else int(x.lead_days),
                              "decision": str(x.decision_time)[:10], "published": str(x.published_at)[:10]})
        images = [{"m": x.month, "share": _r(x.hot_share, 2), "n": int(x.n_usable)}
                  for x in for_site(im, sid).itertuples(index=False) if x.n_usable > 0]
        c = for_site(cov, sid)
        so2_rows = []
        if sid in SO2_SITES and not so2a.empty:
            so2_rows = [{"y": str(x.period), "e": _r(x.E_kt_yr, 1), "se": _r(x.E_se_kt_yr, 1)}
                        for x in so2a[so2a["site_id"] == sid].itertuples(index=False)]
        mv = moves.get(sid)
        shots = _image_shots(imall, sid) if not imall.empty else None
        out.append({
            "id": sid, "name": s.smelter, "country": s.country, "operator": s.operator,
            "capacity_kt": None if pd.isna(s.capacity_kt_cu) else float(s.capacity_kt_cu),
            "grade": s.operator_check, "confidence": s.geoloc_confidence,
            "lat": float(s.lat), "lon": float(s.lon),
            "moved": None if mv is None else {"on": mv.changed_on, "lat": float(mv.old_lat), "lon": float(mv.old_lon)},
            "status": "".join(st), "r": rr, "surprise": "".join(sp),
            # VIIRS gives a status in fewer than 10 % of the weeks: the plant is not visible from space
            # (enclosed furnaces, slag handled indoors, or too recent); shown as its own category, not as "unknown"
            "novis": bool(weeks) and sum(c != "u" for c in st) < NOVIS_MAX_KNOWN * len(weeks), "events": events, "alerts": alerts,
            "est": estq, "reported": reported, "surprises": surprises, "entity_note": ENTITY_NOTE.get(sid),
            "images": images,
            "img_cov": None if c.empty else {"n": int(c.iloc[0]["n"]), "clear": _r(c.iloc[0]["clear"], 3),
                                              "per_month": _r(c.iloc[0]["usable_per_month"], 1)},
            "so2": so2_rows, "shots": shots,
        })

    wi = _read(ai / "weekly_index.csv")
    if not wi.empty and weeks:
        wi = wi[wi["week_end"].isin(set(weeks))]
    world = [{"w": x.week_end, "share": _r(x.running_share, 3), "cov": _r(x.coverage, 3),
              "run": _r(x.running_kt, 0), "known": _r(x.known_kt, 0), "total": _r(x.total_kt, 0)}
             for x in wi.itertuples(index=False)] if not wi.empty else []
    cn = _read(ai / "china_index_vs_nbs.csv")
    china = [{"m": x.month, "sat": _r(x.sat_running_share, 1), "nbs": _r(x.nbs_dev_pct, 1)}
             for x in cn.itertuples(index=False)] if not cn.empty else []
    if not sur.empty:
        fl = sur[sur["flag"] != 0]
        hit = (np.sign(fl["flag"]) == np.sign(fl["surprise"])) & (fl["surprise"] != 0)
        sur_score = {"flags": int(len(fl)), "hits": int(hit.sum()), "surprises": int((sur["surprise"] != 0).sum()),
                     "lead": None if not hit.any() else int(fl.loc[hit, "lead_days"].median())}
    else:
        sur_score = None
    _add_profile(out, data_dir)
    return {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "weeks": weeks,
            "sites": out, "world": world, "china": china, "surprise_score": sur_score,
            "production": _production_totals(prod, sites), "markets": _markets(data_dir),
            "strategies": _strategies(data_dir), "nowcast": _nowcast(data_dir),
            "regions": _regions(ws, sites, weeks)}


# Listed companies linked to each smelter (operator or main shareholder), Yahoo tickers.
SITE_TICKERS = {
    "CN-GUIXI": ["600362.SS"], "KR-ONSAN": ["006260.KS"], "CD-KAMOA": ["IVN.TO", "2899.HK"],
    "IN-KUTCH": ["ADANIENT.NS"], "IN-DAHEJ": ["HINDALCO.NS"], "CN-JINGUAN": ["000630.SZ"],
    "PL-GLOGOW": ["KGH.WA"], "DE-HAMBURG": ["NDA.DE"], "BG-PIRDOP": ["NDA.DE"], "JP-TOYO": ["5713.T"],
    "JP-SAGANOSEKI": ["5016.T"], "CN-CHIFENG-YJ": ["000878.SZ"], "CN-SOUTHEAST": ["000878.SZ"],
    "PE-ILO": ["SCCO"], "CN-HEDING": ["600362.SS"], "CN-JINLONG": ["000630.SZ"], "ID-GRESIK": ["FCX", "5711.T"],
    "CN-DAYE": ["0661.HK"], "CN-CHIFENG-JT": ["000630.SZ"], "JP-ONAHAMA": ["5711.T"], "ID-MANYAR": ["FCX"],
}
TICKER_NAMES = {
    "600362.SS": "Jiangxi Copper", "006260.KS": "LS Corp", "IVN.TO": "Ivanhoe Mines", "2899.HK": "Zijin Mining",
    "ADANIENT.NS": "Adani Enterprises", "HINDALCO.NS": "Hindalco", "000630.SZ": "Tongling Nonferrous",
    "KGH.WA": "KGHM", "NDA.DE": "Aurubis", "5713.T": "Sumitomo Metal Mining", "5016.T": "JX Advanced Metals",
    "000878.SZ": "Yunnan Copper", "SCCO": "Southern Copper", "FCX": "Freeport-McMoRan", "5711.T": "Mitsubishi Materials",
    "0661.HK": "China Daye Non-Ferrous", "GLEN.L": "Glencore",
}
TICKER_CCY = {"600362.SS": "CNY", "006260.KS": "KRW", "IVN.TO": "CAD", "2899.HK": "HKD", "ADANIENT.NS": "INR",
              "HINDALCO.NS": "INR", "000630.SZ": "CNY", "KGH.WA": "PLN", "NDA.DE": "EUR", "5713.T": "JPY",
              "5016.T": "JPY", "000878.SZ": "CNY", "SCCO": "USD", "FCX": "USD", "5711.T": "JPY", "0661.HK": "HKD",
              "GLEN.L": "GBp"}
FABRICATORS = {"Prysmian": "Prysmian (cables)", "Nexans": "Nexans (cables)", "Mueller": "Mueller Industries (tubes)",
               "Furukawa": "Furukawa Electric", "SumitomoElec": "Sumitomo Electric", "Fujikura": "Fujikura",
               "Hailiang": "Hailiang (tubes)"}


# Regions used by the trading tests (scripts/trading_fabricator_search.py), kept identical here.
REGIONS = {"China": ["China"], "Asia excl. China": ["Japan", "South Korea", "India", "Indonesia", "Iran"],
           "Europe & Russia": ["Poland", "Germany", "Bulgaria", "Russia"], "Americas & Africa": ["Chile", "Peru", "DR Congo"]}
IMG_EPOCH = pd.Timestamp("2018-01-01")


def _image_shots(imall: pd.DataFrame, sid: str) -> dict | None:
    """Every usable Sentinel-2 / Landsat image of a site (one per day and sensor): day offset, sensor,
    hot flag, SWIR excess (heat score), hot area. Compact arrays for the page."""
    g = imall[imall["site_id"] == sid].sort_values("day")
    if g.empty:
        return None
    g = g.groupby(["day", "sensor"], as_index=False).agg(hot=("hot_seen", "max"), x=("swir_excess", "max"),
                                                          a=("hot_area_m2", "max"), q=("quality", "first"))
    return {"d": [int((d - IMG_EPOCH).days) for d in g["day"]], "s": [1 if v == "landsat" else 0 for v in g["sensor"]],
            "h": [int(bool(v)) for v in g["hot"]], "x": [_r(v, 1) for v in g["x"]],
            "a": [_r((v or 0) / 1e4, 2) for v in g["a"].fillna(0)], "c": [1 if v == "clear" else 0 for v in g["q"]]}


def _regions(ws: pd.DataFrame, sites: pd.DataFrame, weeks: list) -> dict:
    """Weekly capacity-weighted running share per region (running capacity over capacity with a known status)."""
    if ws.empty:
        return {}
    cap = sites.set_index("id")["capacity_kt_cu"].fillna(0)
    ctry = sites.set_index("id")["country"]
    d = ws[["site_id", "week_end", "status"]].copy()
    d["cap"] = d["site_id"].map(cap).fillna(0)
    d["region"] = d["site_id"].map(ctry).map({c: r for r, cs in REGIONS.items() for c in cs})
    out = {}
    for r in REGIONS:
        g = d[d["region"] == r]
        total = cap[ctry.isin(REGIONS[r])].sum()
        run = g[g.status == "running"].groupby("week_end")["cap"].sum().reindex(weeks).fillna(0)
        known = g[g.status != "unknown"].groupby("week_end")["cap"].sum().reindex(weeks).fillna(0)
        share = (run / known).where(known >= 0.25 * total)  # below a quarter of the capacity the share means little
        out[r] = {"sites": sorted(sites.loc[sites.country.isin(REGIONS[r]), "id"].tolist()), "total": _r(total, 0),
                  "share": [_r(v, 3) for v in share], "cov": [_r(v, 3) for v in known / total],
                  "run": [_r(v, 0) for v in run]}
    return out


def _thumb(path: Path) -> str | None:
    return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii") if path.exists() else None


def _add_profile(out: list[dict], data_dir: Path) -> None:
    """Identity-card facts: operator evidence from the registry, linked tickers,
    satellite thumbnails, yearly output estimates, latest SO2."""
    reg = _read(REGISTRY_DIR / "smelter_registry.csv")
    reg = {r["id"]: r for r in reg.to_dict("records")} if not reg.empty else {}
    sites = _read(SITES_CSV)
    geo = {r["id"]: r for r in sites.to_dict("records")} if not sites.empty else {}
    th_dir = REGISTRY_DIR / "thumbnails"
    th = _read(th_dir / "thumbnails.csv")
    th = {r["site_id"]: r for r in th.to_dict("records")} if not th.empty else {}
    yr = _read(data_dir / "production" / "estimates_by_site_year.csv")
    yr = {r["site_id"]: r for r in yr.to_dict("records")} if not yr.empty else {}
    total_cap = sum(x["capacity_kt"] or 0 for x in out)

    def clean(v):
        return None if v is None or (isinstance(v, float) and np.isnan(v)) else v

    for x in out:
        r, g = reg.get(x["id"], {}), geo.get(x["id"], {})
        x["profile"] = {
            "rank": int(g["rank"]) if g.get("rank") is not None and not pd.isna(g.get("rank")) else None,
            "reg_share": None if not x["capacity_kt"] else round(x["capacity_kt"] / total_cap * 100, 1),
            "capacity_basis": clean(r.get("capacity_basis")), "capacity_source": clean(r.get("capacity_source")),
            "evidence": clean(r.get("operator_activity_evidence")), "evidence_source": clean(r.get("operator_activity_source")),
            "evidence_date": clean(r.get("operator_activity_date")),
            "capacity_evidence": clean(r.get("operator_capacity_evidence")),
            "geo_method": clean(g.get("geoloc_method")), "geo_note": clean(g.get("geoloc_note")),
            "tickers": [{"t": t, "name": TICKER_NAMES.get(t, t), "ccy": TICKER_CCY.get(t)} for t in SITE_TICKERS.get(x["id"], [])],
        }
        t = th.get(x["id"])
        x["thumb"] = None if t is None else {"rgb": _thumb(th_dir / f"{x['id']}_rgb.jpg"), "swir": _thumb(th_dir / f"{x['id']}_swir.jpg"),
                                             "date": t["acquired"], "hot": bool(t["hot_seen"]), "half_km": float(t["half_km"])}
        y = yr.get(x["id"])
        x["est_year"] = None if y is None else {k: _r(v, 0) for k, v in y.items() if k[:4].isdigit()}
        x["so2_last"] = x["so2"][-1] if x["so2"] else None


def _production_totals(prod: Path, sites: pd.DataFrame) -> dict:
    est = _read(prod / "estimates_quarterly.csv")
    if est.empty:
        return {}
    q = est.groupby(["quarter", "country"])["est_kt"].sum().unstack(fill_value=0).sort_index()
    order = q.sum().sort_values(ascending=False).index.tolist()
    return {"quarters": q.index.tolist(), "countries": order,
            "values": {c: [round(float(v), 0) for v in q[c]] for c in order}}


def _markets(data_dir: Path) -> dict:
    t = data_dir / "trading"
    out = {}
    hg, lme = _read(t / "comex_hg_weekly.csv"), _read(t / "lme_cu_3m_weekly.csv")
    if not hg.empty and not lme.empty:
        m = hg.merge(lme, on="week_monday", how="outer").sort_values("week_monday")
        sp = _read(t / "lme_cu_spread_stocks_weekly.csv")
        if not sp.empty:
            m = m.merge(sp, on="week_monday", how="left")
        az = _read(t / "lme_al_zn_3m_weekly.csv")
        if not az.empty:
            m = m.merge(az, on="week_monday", how="left")
        out["weekly"] = {"w": m["week_monday"].tolist(),
                         **{c: [_r(v, 4) for v in m[c]] for c in m.columns if c != "week_monday"}}
    sh = _read(t / "operator_shares_monthly.csv")
    if not sh.empty:
        out["shares"] = {"w": sh["week_monday"].tolist(),
                         "series": [{"t": c, "name": TICKER_NAMES.get(c, c), "ccy": TICKER_CCY.get(c),
                                     "sites": [k for k, v in SITE_TICKERS.items() if c in v],
                                     "v": [_r(v, 5) for v in sh[c]]} for c in sh.columns if c != "week_monday"]}
    fb = _read(t / "fabricators_weekly_log.csv")
    if not fb.empty:
        out["fabricators"] = {"w": fb["week_monday"].tolist(),
                              "series": [{"t": k, "name": n, "v": [_r(100 * np.exp(v), 2) for v in fb[f"{k}_stock"]]}
                                         for k, n in FABRICATORS.items() if f"{k}_stock" in fb]}
    return out


def _pnl_stats(p: pd.Series, w: pd.Series | None = None, hold: int = 8) -> dict:
    """Weekly P&L series -> headline numbers (no costs added here: the series already include them)."""
    p = p.fillna(0.0)
    act = p[p.ne(0).cummax()]  # from the first traded week
    mu, sd = act.mean() * 52, act.std() * np.sqrt(52)
    eq = (1 + act).cumprod()
    out = {"start": str(act.index[0].date()) if len(act) else None, "sharpe": _r(mu / sd if sd else np.nan, 2),
           "ret": _r(mu * 100, 1), "vol": _r(sd * 100, 1), "maxdd": _r(((eq / eq.cummax()) - 1).min() * 100, 1),
           "weeks": int(len(act))}
    if w is not None:
        on = w.fillna(0).ne(0)
        out["in_market"] = _r(on[act.index].mean() * 100, 0)
    return out


def _curve(p: pd.Series) -> dict:
    p = p.fillna(0.0)
    act = p[p.ne(0).cummax()]
    eq = (1 + act).cumprod() * 100
    return {"w": [str(d.date()) for d in eq.index], "v": [_r(v, 2) for v in eq]}


def _strategies(data_dir: Path) -> list[dict]:
    """The trading strategies of the report, best first, with their P&L curves and plain-language logic."""
    t = data_dir / "trading"
    out = []
    c = _read(t / "search_candidate_pnl.csv")
    if not c.empty:
        c = c.rename(columns={c.columns[0]: "w"}); c["w"] = pd.to_datetime(c["w"]); c = c.set_index("w")
        out.append({
            "id": "americas-japan", "status": "candidate", "status_label": "Strong candidate · ready for live trading",
            "name": "Chile & Peru smelters → Japanese cable makers",
            "one_line": "When the Chilean and Peruvian smelters run more than eight weeks earlier, buy the three Japanese cable makers against the Nikkei 225 for eight weeks; sell them when those smelters run less.",
            "logic": ["Codelco's smelters (Chuquicamata, Caletones) and Southern Copper's Ilo smelt concentrate from their own mines, so a stop there usually marks a mine shortfall.",
                      "Chile and Peru supply about 43 % of Japan's copper concentrate imports, and Japanese copper groups own stakes in Chilean mines.",
                      "A Chilean shortfall therefore tightens the Japanese copper chain a few months later (lower treatment charges, tighter local metal), while the world copper price, set mainly by China, barely moves.",
                      "Consistent with this slow physical channel, the gain comes 9 to 17 weeks after the change, not in the first weeks (event study, +4.4 %, t = 2.0). The channel itself is a hypothesis, not tested."],
            "rules": [["Signal", "Share of Chile/Peru smelter capacity running (Chuquicamata, Caletones, Ilo), S-NPP VIIRS weekly status"],
                      ["Trigger", "8-week change of that share, scaled by its past variability, 4-week average; only its sign is used"],
                      ["Position", "Long (share up) or short (share down) for 8 weeks, entered the Monday 8 days after the satellite week"],
                      ["Instrument", "Equal basket of Furukawa Electric, Sumitomo Electric, Fujikura, each minus the Nikkei 225 (market-neutral)"],
                      ["Sizing and costs", "10 % annual volatility target, weight at most 1; 4 bp per unit of turnover"]],
            "checks": [["Placebo (1,000 time shifts)", "0 of 1,000 as good"], ["Search placebo (18,432 strategies)", "beats 99 %"],
                       ["Walk-forward 2016-2026", "Sharpe 0.60 (placebo p 0.02)"], ["Positions gaining", "23 of 28"],
                       ["Never-searched Japanese copper stocks", "all 5 positive (SWCC +0.55)"], ["Without Chuquicamata", "Sharpe 0.47"],
                       ["Copper price itself", "no effect (COMEX -0.20, LME -0.28)"], ["Deflated Sharpe probability", "0.38 (needs > 0.95)"]],
            "verdict": "The only family that survived every multiple-testing control, with a clear supply-chain logic (Chile and Peru supply about 43 % of Japan's concentrate; the gain comes 9 to 17 weeks after the smelter signal). The rule is fixed in the repository (27 Nov 2026; Kamoa removed from the signal on 2 Dec 2026, before any live week) and ready for live trading, with small positions at first and no further tuning.",
            "stats": _pnl_stats(c["pnl"], c["weight"]), "halves": [["2013-2019", 1.57], ["2020-2026", 1.14]],
            "curve": _curve(c["pnl"]), "weight": [_r(v, 3) for v in c["weight"].reindex(pd.to_datetime(_curve(c["pnl"])["w"])).fillna(0)],
            "bench_label": "Always long the basket vs Nikkei: Sharpe 0.55 over the same years",
        })
    h = _read(t / "holdout_2013_2018_pnl.csv")
    if not h.empty:
        h = h.rename(columns={h.columns[0]: "w"}); h["w"] = pd.to_datetime(h["w"]); h = h.set_index("w")
        out.append({
            "id": "china-calendar", "status": "rejected", "status_label": "Rejected · failed its out-of-sample test",
            "name": "Chinese smelter surprise → Shanghai calendar spread",
            "one_line": "When Chinese smelters run below their normal level, buy the next-month Shanghai copper contract against the third month (bet on near-term scarcity) for 16 weeks.",
            "logic": ["Fewer running Chinese smelters means less refined copper in China in the coming weeks.",
                      "Near-term scarcity should lift the nearest Shanghai contract relative to later ones (backwardation), a market priced mainly by Chinese supply and demand.",
                      "In practice the 2019-2026 effect was small and fragile, and on 2014-2018 data rebuilt from archives it did not appear at all."],
            "rules": [["Signal", "World (and China) smelter running share minus its 52-week normal, VIIRS weekly status"],
                      ["Position", "Long next-month minus third-month SHFE copper when the share falls, short when it rises; held 16 weeks"],
                      ["Instrument", "Tradable SHFE contracts (96 contracts), Monday-to-Monday"],
                      ["Sizing and costs", "10 % volatility target; 4 bp per turnover"]],
            "checks": [["2019-2026 (selection period)", "Sharpe 0.41 on the constant-maturity spread, 0.10 on tradable contracts"],
                       ["Grid of 1,440 variants", "34 % positive, median -0.23"], ["Holdout 2014-2018 (rule frozen first)", "Sharpe -0.38"],
                       ["Holdout placebo", "73 % of time shifts do as well"]],
            "verdict": "The criterion fixed in advance (holdout Sharpe above 0) was not met, so the 2023-2026 result is treated as overfitting.",
            "stats": _pnl_stats(h["pnl"], h["weight"]), "halves": [["2019-2022", 0.31], ["2023-2026", 0.50], ["Holdout 2014-2018", -0.38]],
            "curve": _curve(h["pnl"]), "curve_label": "Holdout 2014-2018 (out of sample)",
            "bench_label": "Always long the spread over the holdout: Sharpe -0.16",
        })
    r = _read(t / "weekly_returns.csv")
    if not r.empty:
        r["week_monday"] = pd.to_datetime(r["week_monday"]); r = r.set_index("week_monday")
        out.append({
            "id": "world-comex", "status": "noedge", "status_label": "No edge · worse than buy-and-hold",
            "name": "World smelter surprise → COMEX copper",
            "one_line": "When the world's smelters run below their 26-week normal, buy COMEX copper; when they run above it, sell.",
            "logic": ["Smelter stops cut refined copper supply, which should push the copper price up.",
                      "But smelter output is a small, slow part of the price story: mine supply, Chinese demand and macro flows dominate, and smelter stops are often already known from company news.",
                      "The satellite signal also partly measures demand (it moves with Chinese output), which blurs the supply effect."],
            "rules": [["Signal", "Capacity-weighted running share of the 29 smelters (or China only) minus its 26-week normal"],
                      ["Position", "Long copper when the share is below normal, short when above; traded one week after the satellite week (ERA5 delay)"],
                      ["Instrument", "COMEX front-month copper (LME 3-month as a check)"],
                      ["Sizing and costs", "10 % volatility target; 2 bp per turnover"]],
            "checks": [["Train 2019-2022", "all four settings negative"], ["Test 2023-2026, world", "Sharpe -0.02"],
                       ["Test 2023-2026, China only", "0.82, but -0.81 in training"], ["Placebo", "p = 0.48"],
                       ["1,152 related strategies", "train-test rank correlation -0.10"]],
            "verdict": "No edge on copper prices: the strategy does worse than simply holding copper at the same risk.",
            "stats": _pnl_stats(r["world_HG"], r.get("weight_world_HG")), "halves": [["2019-2022", -0.58], ["2023-2026", -0.02]],
            "curve": _curve(r["world_HG"]), "curve_label": "Strategy (world share, COMEX)",
            "bench": _curve(r["bh_vt_HG"].where(r["world_HG"].ne(0).cummax(), 0)),
            "bench_label": "Buy-and-hold COMEX at 10 % volatility",
            "extra": _curve(r["china_HG"]), "extra_label": "China-only signal",
        })
    return out


SEARCHES = [
    ["Weekly supply surprise, COMEX/LME", "2019-2026", 4, "-0.24", "train all negative", "No edge"],
    ["Satellite and market signals on copper", "2019-2026", 1152, "1.07", "23 % of placebos beat it", "No edge"],
    ["Copper fabricator shares vs home index", "2019-2026", 4608, "1.26", "15 % of placebos beat it", "No edge"],
    ["Copper vs aluminium / zinc", "2019-2026", 1440, "0.92", "77 % of placebos beat it", "No edge"],
    ["SHFE vs LME import ratio", "2018-2026", 1344, "0.70", "73 % of placebos beat it", "No edge"],
    ["Shanghai calendar spread", "2019-2026", 672, "0.94", "best not significant", "Rejected on holdout"],
    ["All signals, 16 instruments", "2013-2026", 18432, "1.19", "1 % of placebos beat it", "Candidate (frozen)"],
]


def _nowcast(data_dir: Path) -> dict:
    n = data_dir / "nowcast"
    bt, sm = _read(n / "china_nowcast_backtest.csv"), _read(n / "china_nowcast_summary.csv")
    if bt.empty:
        return {}
    piv = {m: g.set_index("month") for m, g in bt.groupby("model")}
    s1, b3 = piv["S1"], piv["B3"]
    months = s1.index.tolist()
    inp = _read(n / "china_nowcast_inputs.csv").set_index("month") if (n / "china_nowcast_inputs.csv").exists() else pd.DataFrame()
    return {
        "months": months, "actual": [_r(v, 0) for v in s1["actual_kt"]], "s1": [_r(v, 0) for v in s1["nowcast_kt"]],
        "lo80": [_r(v, 0) for v in s1["lo80"]], "hi80": [_r(v, 0) for v in s1["hi80"]],
        "b3": [_r(v, 0) for v in b3["nowcast_kt"].reindex(months)], "b1": [_r(v, 0) for v in piv["B1"]["nowcast_kt"].reindex(months)],
        "day": s1["nowcast_day"].tolist(), "release": s1["release"].tolist(),
        "share": [_r(v, 1) for v in inp["share"].reindex(months)] if not inp.empty else [],
        "share_dev": [_r(v, 1) for v in inp["share_dev"].reindex(months)] if not inp.empty else [],
        "summary": [{"model": x.model, "mae": _r(x.mae_kt, 1), "mape": _r(x.mape_pct, 2), "dir": _r(x.dir_hit, 2),
                     "cover80": _r(x.cover80, 2), "dm_p": _r(x.dm_p_vs_B3, 3)} for x in sm.itertuples(index=False)],
        "searches": SEARCHES,
    }


def render(data: dict, out: Path, template: Path = TEMPLATES / "site_map.html") -> Path:
    html = template.read_text(encoding="utf-8")
    world = (TEMPLATES / "countries-50m.json").read_text(encoding="utf-8")
    html = html.replace("/*__DATA__*/null", json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False))
    html = html.replace("/*__WORLD__*/null", world)
    # embed the fonts (SIL OFL, from Fontsource) instead of loading Google Fonts
    fonts = TEMPLATES / "vendor" / "fonts"
    faces = []
    for f in sorted(fonts.glob("*.woff2")):
        family, weight = FONT_FAMILIES[f.name.split("-latin-")[0]], f.name.split("-latin-")[1].split("-")[0]
        b64 = base64.b64encode(f.read_bytes()).decode("ascii")
        faces.append(f'@font-face{{font-family:"{family}";font-style:normal;font-weight:{weight};font-display:swap;'
                     f'src:url(data:font/woff2;base64,{b64}) format("woff2")}}')
    if faces:
        html = re.sub(r'<link rel="preconnect" href="https://fonts.googleapis.com">\s*<link rel="stylesheet" href="https://fonts.googleapis.com[^"]*">',
                      lambda _: "<style>" + "".join(faces) + "</style>", html)
    # inline the two libraries so the page opens without network
    for url, name in VENDOR.items():
        lib = TEMPLATES / "vendor" / name
        if lib.exists():
            html = html.replace(f'<script src="{url}"></script>', "<script>" + lib.read_text(encoding="utf-8") + "</script>")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    return out


def main(argv=None):
    p = argparse.ArgumentParser(prog="orbitcu sitemap",
                                description="Build the interactive smelter map from the computed results (HTML).")
    p.add_argument("--data", type=Path, required=True,
                   help="folder with activity_index/, production/, image_scores/, so2/, trading/")
    p.add_argument("--out", type=Path, default=Path("output/carte_statut_fonderies.html"))
    p.add_argument("--json", type=Path, default=None, help="also write the data as JSON")
    p.add_argument("--open", action="store_true", help="open the page in the web browser")
    a = p.parse_args(argv)
    data = build_data(a.data)
    if a.json:
        a.json.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    out = render(data, a.out).resolve()
    print(f"Smelter map ({len(data['sites'])} sites, {len(data['weeks'])} weeks) -> {out}")
    if a.open:
        import webbrowser
        webbrowser.open(out.as_uri())


if __name__ == "__main__":
    main()
