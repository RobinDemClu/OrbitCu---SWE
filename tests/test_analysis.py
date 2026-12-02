"""Tests of the daily analysis commands (orbitcu era5-update, activity-index, nowcast-china,
trading-signal). No network: ERA5 downloads are replaced by fake fetchers."""

from types import SimpleNamespace as S

import numpy as np
import pandas as pd
import pytest

from orbitcu import analysis as A
from orbitcu.sites import load_sites

SITE = S(id="XX-TEST", lat=10.0, lon=20.0, capacity_kt=100, country="Chile")


# ---------------------------------------------------------------- ERA5 incremental update
def test_covered_until_reads_file_names(tmp_path):
    for name in ["XX-TEST_2025-01-01_2025-06-30.parquet", "XX-TEST_2025-07-01_2025-11-20.parquet",
                 "XX-TEST-2_2025-01-01_2026-01-01.parquet"]:
        (tmp_path / name).touch()
    assert A.covered_until(tmp_path, "XX-TEST") == pd.Timestamp("2025-11-20")
    assert A.covered_until(tmp_path, "YY") is None


def test_era5_update_adds_only_missing_days_and_reports_failures(tmp_path, capsys):
    (tmp_path / "era5_tcc").mkdir()
    (tmp_path / "era5_tcc" / "XX-TEST_2026-01-01_2026-11-20.parquet").touch()
    calls = []

    def tcc(s, a, b):
        calls.append(("cloud", s.id, a, b))

    def wind(s, a, b):
        raise RuntimeError("queue full")

    failed = A.era5_update([SITE], tmp_path, "2026-01-01", pd.Timestamp("2026-12-02"),
                           fetch_tcc=tcc, fetch_wind=wind, workers=1)
    # cloud: from the day after the last file to today - 6 days; wind: no file yet -> from start
    assert calls == [("cloud", "XX-TEST", "2026-11-21", "2026-11-26")]
    assert failed == ["XX-TEST wind"]
    assert "SKIPPED XX-TEST ERA5 wind 2026-01-01..2026-11-26" in capsys.readouterr().out


def test_era5_update_nothing_to_do_when_up_to_date(tmp_path):
    (tmp_path / "era5_tcc").mkdir()
    (tmp_path / "era5_ts").mkdir()
    for sub in ("era5_tcc", "era5_ts"):
        (tmp_path / sub / "XX-TEST_2026-01-01_2026-11-26.parquet").touch()
    calls = []
    A.era5_update([SITE], tmp_path, "2026-01-01", pd.Timestamp("2026-12-02"),
                  fetch_tcc=lambda *a: calls.append(a), fetch_wind=lambda *a: calls.append(a))
    assert calls == []


# ---------------------------------------------------------------- VIIRS day masks
def test_masks_from_firms_keeps_detections_near_the_site(tmp_path):
    d = tmp_path / "XX-TEST"
    d.mkdir()
    pd.DataFrame({"latitude": [10.0, 10.001, 10.5], "longitude": [20.0, 20.0, 20.0],
                  "acq_date": ["2026-11-01", "2026-11-03", "2026-11-05"], "frp": [5.0, 7.0, 100.0]}
                 ).to_parquet(d / "2026-11.parquet")
    pd.DataFrame({"latitude": [], "longitude": [], "acq_date": [], "frp": []}).to_parquet(d / "2026-12.parquet")
    m = A.masks_from_firms(tmp_path, [SITE]).set_index("month")
    assert m.loc["2026-11", "mask"] == "5"          # days 1 and 3 -> bits 0 and 2; day 5 is 55 km away
    assert m.loc["2026-11", "n_det"] == 2 and m.loc["2026-11", "frp_sum"] == 12
    assert m.loc["2026-12", "mask"] == "0"          # observed month without heat


def test_merge_masks_ors_sensors():
    a = pd.DataFrame({"site_id": ["X"], "month": ["2026-11"], "mask": ["5"], "n_det": [2], "frp_sum": [10]})
    b = pd.DataFrame({"site_id": ["X"], "month": ["2026-11"], "mask": ["a"], "n_det": [3], "frp_sum": [4]})
    m = A.merge_masks(a, b, None)
    assert m["mask"].tolist() == ["f"] and m["n_det"].tolist() == [5] and m["frp_sum"].tolist() == [14]


# ---------------------------------------------------------------- trading signal
def _status(sites, weeks, running):
    rows = [{"site_id": s.id, "week_end": w, "status": running(i, s)} for i, w in enumerate(weeks) for s in sites]
    return pd.DataFrame(rows)


def test_candidate_signal_follows_the_americas_share():
    sites = [S(id=f"CL-{k}", capacity_kt=100, country="Chile") for k in range(4)] + \
            [S(id="CN-1", capacity_kt=500, country="China")]
    weeks = pd.date_range("2024-01-07", periods=60, freq="W-SUN")
    # Americas share 50 % for 40 weeks, then 100 %: the signal turns long; China is ignored
    st = _status(sites, weeks, lambda i, s: "running" if s.id in ("CL-0", "CL-1") or i >= 40 or s.country == "China"
                 else "stopped")
    sig = A.candidate_signal(st, sites)
    assert (sig.trade_monday - sig.week_end).dt.days.eq(8).all()
    assert sig.americas_share.iloc[0] == 0.5 and sig.americas_share.iloc[-1] == 1.0
    assert sig.position.iloc[41] > 0 and sig.position.iloc[:35].fillna(0).eq(0).all()


def test_candidate_signal_needs_half_of_the_capacity_known():
    sites = [S(id=f"CL-{k}", capacity_kt=100, country="Chile") for k in range(3)]
    weeks = pd.date_range("2024-01-07", periods=3, freq="W-SUN")
    st = _status(sites, weeks, lambda i, s: "running" if s.id == "CL-0" else "unknown")
    assert A.candidate_signal(st, sites).americas_share.isna().all()


# ---------------------------------------------------------------- China nowcast
@pytest.fixture(scope="module")
def china():
    sites = A.index_sites()
    cn = [s for s in sites if s.country == "China"]
    weeks = pd.date_range("2018-01-07", "2026-11-29", freq="W-SUN")
    rng = np.random.default_rng(0)
    st = pd.DataFrame([{"site_id": s.id, "week_end": w, "status": "running" if rng.random() < 0.9 else "stopped"}
                       for w in weeks for s in cn])
    official = pd.read_csv(A.REF_DIR / "official_stats.csv")
    return sites, st, official


def test_nowcast_live_month_after_the_last_release(china):
    sites, st, official = china
    out = A.nowcast_china(st, official, sites, pd.Timestamp("2026-12-06"))
    assert out["last_release"] == "2026-10"
    live = out["live"]   # November is complete on 30 Nov + 5 days and NBS has not published it
    assert set(live.month) == {"2026-11"} and set(live.model) == {"B3", "S1"}
    assert (live.lo80 < live.nowcast_kt).all() and (live.nowcast_kt < live.hi80).all()
    assert A.nowcast_china(st, official, sites, pd.Timestamp("2026-12-04"))["live"].empty
    assert {"B1", "B2", "B3", "S1"} <= set(out["summary"].model)


def test_nowcast_is_point_in_time(china):
    """Removing figures published after a date must not change the nowcasts made before it."""
    sites, st, official = china
    cut = pd.Timestamp("2024-06-30")
    full = A.nowcast_china(st, official, sites, pd.Timestamp("2026-12-06"))["backtest"]
    early = A.nowcast_china(st, official[pd.to_datetime(official.published_at) <= cut], sites, cut)["backtest"]
    f = full[pd.to_datetime(full.nowcast_day) <= pd.Timestamp("2024-05-01")].set_index(["month", "model"])
    e = early.set_index(["month", "model"]).loc[f.index]
    assert len(f) > 20
    np.testing.assert_allclose(e.nowcast_kt.to_numpy(float), f.nowcast_kt.to_numpy(float))


def test_index_sites_adds_legnica():
    ids = [s.id for s in A.index_sites()]
    assert "PL-LEGNICA" in ids and len(ids) == len(load_sites()) + 1
