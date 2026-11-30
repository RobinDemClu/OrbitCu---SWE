"""Tests of infra/storage/check_files.py (pre-upload check and inventory).

Offline, uses only pandas/pyarrow. The module lives outside the package, so it
is loaded from its file.
"""
import csv
import importlib.util
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_files", ROOT / "infra" / "storage" / "check_files.py")
cf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cf)


@pytest.mark.parametrize("rel, expected", [
    ("cache/firms_hist/PL-GLOGOW/2026-10.parquet", ("RAW", "viirs_firms", "PL-GLOGOW", "2026-10")),
    ("cache/firms_hist/CN-CHIFENG-YJ/2026-01.parquet", ("RAW", "viirs_firms", "CN-CHIFENG-YJ", "2026-01")),
    ("output/s5p_batch/2026-09.parquet", ("RAW", "sentinel5p", "", "2026-09")),
    ("output/PL-GLOGOW/sentinel2/S2B_MSIL2A_20261003T100029_R122_T33UXT.tif", ("RAW", "sentinel2", "PL-GLOGOW", "")),
    ("output/PL-GLOGOW/landsat_manifest.parquet", ("RAW", "landsat", "PL-GLOGOW", "")),
    ("output/DE-HAMBURG/era5/2026-07.nc", ("RAW", "era5", "DE-HAMBURG", "2026-07")),
    ("output/era5_ts/DE-HAMBURG_2022-01-01_2026-10-31.parquet", ("RAW", "era5", "DE-HAMBURG", "2022-01-01_2026-10-31")),
    ("output/image_scores/BG-PIRDOP_landsat_2024.parquet", ("PROCESSED", "landsat", "BG-PIRDOP", "2024")),
    ("output/image_scores/image_scores_all.csv", ("PROCESSED", "image_scores", "", "")),
    ("output/status_map.html", ("FINAL", "map", "", "")),
    ("output/so2_copper/monthly.csv", ("FINAL", "so2_copper", "", "")),
    ("logs/daily-20261129T063000Z.log", ("LOG", "logs", "", "")),
    ("notes/readme.txt", ("UNCLASSIFIED", "", "", "")),
])
def test_classify_existing_layouts(rel, expected):
    assert cf.classify(rel) == expected


def _write_tree(root: Path) -> None:
    df = pd.DataFrame({"site_id": ["PL-GLOGOW"], "acquired_at": [pd.Timestamp("2026-10-01T01:00Z")],
                       "available_at": [pd.Timestamp("2026-10-01T04:00Z")]})
    good = root / "cache/firms_hist/PL-GLOGOW/2026-10.parquet"
    good.parent.mkdir(parents=True)
    df.to_parquet(good)
    empty_month = root / "cache/firms_hist/PL-GLOGOW/2026-09.parquet"
    pd.DataFrame().to_parquet(empty_month)          # an empty month is a valid file
    cut = root / "cache/firms_hist/PL-GLOGOW/2026-08.parquet"
    cut.write_bytes(good.read_bytes()[:-20])        # truncated write
    tif = root / "output/PL-GLOGOW/sentinel2/S2B_x.tif"
    tif.parent.mkdir(parents=True)
    tif.write_bytes(b"II*\x00" + b"\x00" * 64)
    (root / "output/PL-GLOGOW/sentinel2/S2B_bad.tif").write_bytes(b"<html>error page</html>")
    (root / "output/s5p_batch").mkdir(parents=True)
    (root / "output/s5p_batch/2026-11.parquet.tmp").write_bytes(b"partial")
    (root / "output/status_map.html").write_text("<html></html>")


def test_damaged_files_are_excluded_and_inventoried(tmp_path):
    data, logs = tmp_path / "work", tmp_path / "logs"
    data.mkdir()
    _write_tree(data)
    rc = cf.main([str(data), "--exclude-out", str(logs / "exclude.txt"),
                  "--inventory-out", str(logs / "inventory.csv")])
    assert rc == 0
    excluded = (logs / "exclude.txt").read_text().splitlines()
    assert sorted(excluded) == ["/cache/firms_hist/PL-GLOGOW/2026-08.parquet",
                                "/output/PL-GLOGOW/sentinel2/S2B_bad.tif"]
    rows = {r["path"]: r for r in csv.DictReader((logs / "inventory.csv").open())}
    assert len(rows) == 7
    assert rows["cache/firms_hist/PL-GLOGOW/2026-10.parquet"]["status"] == "ok"
    assert rows["cache/firms_hist/PL-GLOGOW/2026-09.parquet"]["status"] == "ok"
    assert rows["cache/firms_hist/PL-GLOGOW/2026-08.parquet"]["status"] == "damaged"
    assert rows["output/s5p_batch/2026-11.parquet.tmp"]["status"] == "unfinished"
    assert rows["output/status_map.html"]["tier"] == "FINAL"
    assert int(rows["cache/firms_hist/PL-GLOGOW/2026-10.parquet"]["bytes"]) > 0


def test_strict_mode_and_read_only(tmp_path):
    _write_tree(tmp_path)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert cf.main([str(tmp_path), "--strict"]) == 1
    after = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert before == after                      # the check never modifies data


def test_no_damage_gives_empty_exclude_list(tmp_path):
    (tmp_path / "output").mkdir()
    pd.DataFrame({"a": [1]}).to_parquet(tmp_path / "output" / "x.parquet")
    out = tmp_path / "exclude.txt"
    assert cf.main([str(tmp_path), "--exclude-out", str(out), "--strict"]) == 0
    assert out.read_text() == ""


def test_rclone_pattern_escapes_glob_characters():
    assert cf.rclone_pattern("output/a[1]/b*c?.tif") == r"/output/a\[1\]/b\*c\?.tif"


def test_run_lock_is_not_inventoried(tmp_path):
    (tmp_path / ".orbitcu.lock").mkdir()
    (tmp_path / ".orbitcu.lock" / "owner").write_text("run_id=x\n")
    inv = tmp_path / "inv.csv"
    assert cf.main([str(tmp_path), "--inventory-out", str(inv)]) == 0
    assert ".orbitcu.lock" not in inv.read_text()
