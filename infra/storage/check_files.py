"""Check and inventory an OrbitCu data folder before it is uploaded.

    python infra/storage/check_files.py /work \
        --exclude-out /work/logs/storage/exclude.txt \
        --inventory-out /work/logs/storage/inventory.csv

What it does (read-only on the data):

1. Opens every Parquet footer, and checks the header bytes of GeoTIFF and
   NetCDF files. A file cut off by a killed write fails this check
   (docs/INFRASTRUCTURE_AUDIT.md, risk R4).
2. Writes the damaged files to an rclone exclude list. `storage_sync.sh upload`
   then skips them, so a damaged local file never replaces a good copy in
   durable storage. Files ending in `.tmp` (unfinished writes) are always
   skipped by the upload and are reported here as "unfinished".
3. Writes an inventory (CSV): one row per file, with the storage tier
   (RAW / PROCESSED / FINAL / LOG), the source, smelter id and period read
   from the existing file names, the size, the modification time and the
   check result. The observation and availability dates stay *inside* the
   files (acquired_at / available_at); this tool never modifies a file.

Exit code: 0, or 1 with --strict when a damaged file is found.
Needs pyarrow (installed in the OrbitCu image); `--deep` also opens GeoTIFFs
with rasterio.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SITE = r"(?P<site>[A-Z]{2}-[A-Z0-9-]+)"
MONTH = r"(?P<period>\d{4}-\d{2})"

# (pattern on the path relative to the data folder, tier, source). First match wins.
# These are the layouts written by the existing CLI (docs/STORAGE.md section 1).
LAYOUT = [
    (rf"cache/firms_hist/{SITE}/{MONTH}\.parquet", "RAW", "viirs_firms"),
    (rf"cache/firms_hist/{SITE}\.parquet", "RAW", "viirs_firms"),
    (rf"output/s5p_batch/{MONTH}\.parquet", "RAW", "sentinel5p"),
    (rf"output/era5_ts/{SITE}_(?P<period>.+)\.parquet", "RAW", "era5"),
    (rf"output/image_scores/{SITE}_(?P<source>sentinel2|landsat)_(?P<period>\d{{4}})\.parquet", "PROCESSED", None),
    (r"output/image_scores/[^/]+\.csv", "PROCESSED", "image_scores"),
    (rf"output/{SITE}/(?P<source>sentinel2|landsat)/[^/]+\.tif", "RAW", None),
    (rf"output/{SITE}/(?P<source>sentinel2|landsat)_manifest\.parquet", "RAW", None),
    (rf"output/{SITE}/firms\.parquet", "RAW", "viirs_firms"),
    (rf"output/{SITE}/s5p_(?:so2|orbits)\.parquet", "RAW", "sentinel5p"),
    (rf"output/{SITE}/era5/{MONTH}\.nc", "RAW", "era5"),
    (rf"output/{SITE}/era5\.parquet", "RAW", "era5"),
    (r"output/(?:status_map|site_map|carte_statut_fonderies)\.(?:html|json)", "FINAL", "map"),
    (r"output/so2_copper/.+", "FINAL", "so2_copper"),
    (r"logs/.+", "LOG", "logs"),
]
LAYOUT = [(re.compile(p), tier, src) for p, tier, src in LAYOUT]

TIFF_MAGIC = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")
NETCDF_MAGIC = (b"CDF\x01", b"CDF\x02", b"\x89HDF\r\n\x1a\n")
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", ".orbitcu.lock"}  # lock of daily.sh/backfill.sh
FIELDS = ["path", "tier", "source", "site_id", "period", "bytes", "mtime_utc", "status", "problem"]


def classify(rel: str) -> tuple[str, str, str, str]:
    """(tier, source, site_id, period) of a path relative to the data folder."""
    for rx, tier, src in LAYOUT:
        m = rx.fullmatch(rel)
        if m:
            g = m.groupdict()
            return tier, src or g.get("source") or "", g.get("site") or "", g.get("period") or ""
    return "UNCLASSIFIED", "", "", ""


def check(path: Path, deep: bool = False) -> str | None:
    """None when the file looks complete, otherwise a short problem description."""
    suffix = path.suffix.lower()
    if suffix not in {".parquet", ".tif", ".tiff", ".nc", ".json"}:
        return None
    size = path.stat().st_size
    if size == 0:
        return "empty file"
    try:
        if suffix == ".parquet":
            import pyarrow.parquet as pq

            pq.read_metadata(path)
        elif suffix in {".tif", ".tiff"}:
            with path.open("rb") as fh:
                if fh.read(4) not in TIFF_MAGIC:
                    return "not a TIFF header"
            if deep:
                import rasterio

                with rasterio.open(path) as src:
                    src.read(1, window=((0, 1), (0, 1)))
        elif suffix == ".nc":
            with path.open("rb") as fh:
                head = fh.read(8)
            if not any(head.startswith(m) for m in NETCDF_MAGIC):
                return "not a NetCDF/HDF5 header"
        elif suffix == ".json":
            json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - any read error means "do not upload"
        return f"{type(exc).__name__}: {exc}"[:200]
    return None


def rclone_pattern(rel: str) -> str:
    """Anchored rclone filter pattern matching exactly this one path."""
    return "/" + re.sub(r"([\\*?\[\]{}])", r"\\\1", rel)


def scan(root: Path, deep: bool = False):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.is_symlink() or not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            st = path.stat()
            tier, source, site, period = classify(rel)
            if name.endswith(".tmp"):
                status, problem = "unfinished", "temporary file of an unfinished write (never uploaded)"
            else:
                problem = check(path, deep)
                status = "damaged" if problem else "ok"
            yield {
                "path": rel, "tier": tier, "source": source, "site_id": site, "period": period,
                "bytes": st.st_size,
                "mtime_utc": datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "status": status, "problem": problem or "",
            }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", type=Path, help="data folder, e.g. /work")
    p.add_argument("--exclude-out", type=Path, help="rclone exclude list of damaged files")
    p.add_argument("--inventory-out", type=Path, help="inventory CSV")
    p.add_argument("--deep", action="store_true", help="also open GeoTIFFs with rasterio")
    p.add_argument("--strict", action="store_true", help="exit 1 if a damaged file is found")
    a = p.parse_args(argv)
    if not a.root.is_dir():
        print(f"ERROR: {a.root} is not a folder", file=sys.stderr)
        return 2

    rows = list(scan(a.root, a.deep))
    damaged = [r for r in rows if r["status"] == "damaged"]
    unfinished = [r for r in rows if r["status"] == "unfinished"]

    if a.exclude_out:
        a.exclude_out.parent.mkdir(parents=True, exist_ok=True)
        tmp = a.exclude_out.with_name(a.exclude_out.name + ".part")
        tmp.write_text("".join(rclone_pattern(r["path"]) + "\n" for r in damaged), encoding="utf-8")
        tmp.replace(a.exclude_out)
    if a.inventory_out:
        a.inventory_out.parent.mkdir(parents=True, exist_ok=True)
        tmp = a.inventory_out.with_name(a.inventory_out.name + ".part")
        with tmp.open("w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(rows)
        tmp.replace(a.inventory_out)

    by_tier = Counter(r["tier"] for r in rows)
    size = sum(r["bytes"] for r in rows)
    print(f"{len(rows)} files, {size / 1e6:.1f} MB in {a.root}: "
          + ", ".join(f"{t} {n}" for t, n in sorted(by_tier.items())))
    for r in unfinished:
        print(f"UNFINISHED {r['path']} (not uploaded)")
    for r in damaged:
        print(f"DAMAGED    {r['path']}: {r['problem']} (excluded from upload)")
    if not damaged:
        print("No damaged file.")
    return 1 if (a.strict and damaged) else 0


if __name__ == "__main__":
    sys.exit(main())
