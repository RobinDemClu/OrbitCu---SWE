# OrbitCu — Docker

> **Status: implemented (Phase 3).** The image is defined by
> [`Dockerfile`](../Dockerfile), [`.dockerignore`](../.dockerignore) and
> [`docker/requirements.lock`](../docker/requirements.lock). It was built and
> tested on 29 November 2026 (§6). Publishing to GHCR is automated by
> `docker-publish.yml` (Phase 5, [CI_CD.md](CI_CD.md) §4), but **no image is
> published yet**: the first is pushed when the workflow reaches `main`. Until
> then, build locally. Kubernetes usage is
> Phase 7 ([KUBERNETES.md](KUBERNETES.md)).

## 1. What is in the image

| In the image | Not in the image |
|---|---|
| Python 3.12 (`python:3.12-slim-bookworm`), `libexpat1`, `tini` | Satellite data, caches, results (`output/`, `cache/`, `*.tif`, `*.nc`, `*.parquet`) |
| Pinned dependencies from `docker/requirements.lock` | API keys, `.env`, `rclone.conf`, kubeconfig |
| `src/orbitcu` (editable install), `pyproject.toml`, `README.md` | `tests/`, `docs/`, `scripts/`, `data/trading/`, `.git` |
| `data/registry/` (registry CSVs and site thumbnails, 1.7 MB) and `data/reference/` | pytest and other dev tools |
| `infra/storage/` (storage adapter: `check_files.py` runs with the image's pyarrow; `storage_sync.sh` is copied out for the rclone container), without its test script | `infra/kubernetes/` |

The image runs as the non-root user `orbitcu` (UID/GID 10001), starts in
`/work`, and uses `tini` as PID 1 in front of `orbitcu`. Any argument you
give after the image name is an `orbitcu` command:

```
docker run IMAGE statusmap --months 3     ≡     orbitcu statusmap --months 3
```

## 2. Design choices

| Choice | Reason |
|---|---|
| `python:3.12-slim-bookworm`, overridable with `--build-arg PYTHON_IMAGE=...` | Meets `requires-python = ">=3.10"`. Every dependency ships binary wheels (rasterio, h5py, netCDF4, scipy, pyproj), so no compiler is needed. The argument also lets a team member use a registry mirror. |
| `apt-get install libexpat1` | The rasterio wheel links to `libexpat.so.1`, which the slim image does not ship. Without it, `image-scores`, `so2-copper`, `optical` and every rasterio import fail with `ImportError: libexpat.so.1` (seen in Phase 2). |
| `apt-get install tini`, `ENTRYPOINT ["/usr/bin/tini","--","orbitcu"]` | Python as PID 1 ignores SIGTERM: `docker stop` would wait for the grace period and then SIGKILL (exit 137). With tini, the CLI stops at once (exit 143, tested in §6). The same applies to pod deletion in Kubernetes. |
| Two install layers: `pip install -r docker/requirements.lock`, then `pip install -e .` | **Reproducible:** every build gets the same versions (75 lines, Python 3.12/Linux). **Fast:** code changes do not reinstall the 770 MB of dependencies. The second step installed only `orbitcu-0.1.0`, which shows the lock is complete. `pip check` fails the build on any conflict. |
| **Editable** install in `/app` | Required. `sites.REPO_ROOT = Path(__file__).parents[2]` must point at a folder that contains `data/registry/` and `data/reference/`. A plain `pip install .` would break every command ([INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md) §3). |
| Extras `era5,s5p,emissions`, without `dev` | All 9 CLI commands work. pytest is not shipped; tests run in CI and can be run against the image (§5.4). |
| `WORKDIR /work` | The CLI writes relative paths (`output/`, `cache/`). Mounting a volume on `/work` keeps every default path persistent, with no code change. |
| Non-root UID 10001, `HOME=/home/orbitcu` | Least privilege; matches `runAsUser: 10001` in the planned Kubernetes manifests. |
| No `ARG` or `ENV` for keys | Keys are given only at run time (`--env-file`). Build arguments and `ENV` lines are stored in the image history. |
| OCI labels (`org.opencontainers.image.source`, ...) | GHCR links the package to the repository, so it inherits the repository's access settings. `docker-publish.yml` adds version, revision and creation labels. |

## 3. Build

From the repository root:

```bash
docker build -t orbitcu:dev .
```

The first build downloads about 770 MB of wheels; later builds after code
changes take seconds. The image is about **1.2 GB**: almost all of it is the
GDAL, HDF5 and netCDF libraries bundled inside the scientific wheels.

Build options:

| Option | Effect |
|---|---|
| `--build-arg LOCK=none` | Ignore the lock file and resolve the newest versions allowed by `pyproject.toml` (used to update the lock, §7) |
| `--build-arg PYTHON_IMAGE=<image>` | Another base image, for example a mirror such as `mirror.gcr.io/library/python:3.12-slim-bookworm` when Docker Hub rate-limits you (HTTP 429). It must stay Debian-based, because the Dockerfile uses `apt-get`. |

## 4. Configure keys

Copy the template and fill in your own keys. `.env` is git-ignored, and so
is every `.env.*` except `.env.example`:

```bash
cp .env.example .env
```

In `.env`, write `KEY=value` lines **without quotes**: `docker --env-file`
passes the value literally, quotes included. Only `firms` and `statusmap`
(`FIRMS_MAP_KEY`) and `era5` (`CDSAPI_KEY`) need keys. Sentinel-2, Landsat
and Sentinel-5P are anonymous. See [SECURITY.md](SECURITY.md).

## 5. Run

### 5.1 Help

```bash
docker run --rm orbitcu:dev
```

```bash
docker run --rm orbitcu:dev statusmap --help
```

### 5.2 Persistent working folder

Everything the CLI writes goes under `/work` in the container. Mount a host
folder there, or the data disappears with the container.

Linux and macOS:

```bash
mkdir -p work
```

```bash
docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
```

Windows PowerShell (Docker Desktop):

```powershell
docker run --rm --env-file .env -v "${PWD}/work:/work" orbitcu:dev statusmap --months 3
```

The results are then in `work/output/` and the downloads in `work/cache/`
on your machine. `work/` is git-ignored.

**Linux permissions:** the container runs as UID 10001. If you get
`Permission denied` on `/work`, either give the folder to that UID or run the
container as yourself:

```bash
sudo chown 10001:10001 work
```

```bash
docker run --rm --user "$(id -u):$(id -g)" -e HOME=/tmp --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
```

Docker Desktop on Windows and macOS handles this automatically.

### 5.3 Examples (all existing commands)

```bash
docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev firms --sites PL-GLOGOW --start 2026-10-01 --end 2026-10-07
```

```bash
docker run --rm -v "$PWD/work:/work" orbitcu:dev optical --sensor sentinel2 --sites PL-GLOGOW --start 2026-10-01 --end 2026-10-31
```

```bash
docker run --rm -v "$PWD/work:/work" orbitcu:dev s5p-batch --start 2026-10 --end 2026-10 --workers 4
```

```bash
docker run --rm -v "$PWD/work:/work" orbitcu:dev statusmap --no-download
```

`sitemap` reads result folders (`activity_index/`, `production/`, ...). Mount
them read-only, for example the repository's `data/` folder:

```bash
docker run --rm -v "$PWD/work:/work" -v "$PWD/data:/data:ro" orbitcu:dev sitemap --data /data --out output/site_map.html
```

Do not use `--open` (`statusmap`, `sitemap`) in a container: there is no web
browser inside it. Open the HTML file from `work/output/` on your machine
instead.

### 5.4 Run the test suite against the image's pinned versions (optional)

pytest is not in the image. This command installs it in a throwaway
container only (`--rm`):

```bash
docker run --rm -u 0 -v "$PWD/tests:/app/tests:ro" --entrypoint sh orbitcu:dev -c "pip install -q pytest && cd /app && python -m pytest -q -p no:cacheprovider"
```

### 5.5 Exit codes and stopping

| Exit code | Meaning |
|---|---|
| 0 | Command finished. **Some commands also return 0 after a partial failure**: `s5p-batch` prints `SKIPPED <month>`, `statusmap` lists site-months that could not be downloaded, `image-scores` prints `RETRY LATER`. Read the log. This was confirmed in the container: `s5p-batch` without network printed `SKIPPED 2026-10` and exited 0 ([INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md) R3). The Phase 8 daily script turns these messages into a failure. |
| 1 | Unhandled error, for example `RuntimeError: FIRMS_MAP_KEY is not set` |
| 2 | Invalid command-line arguments (argparse) |
| 143 | Stopped by SIGTERM (`docker stop`, Ctrl+C in another terminal, pod deletion) |
| 137 | Killed (SIGKILL), for example out of memory |

`docker stop` is safe for `s5p-batch` (atomic month files) and for optical
clips. A stop during a direct Parquet write (`statusmap` month files,
`image-scores` year files) can, rarely, leave a truncated file
([INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md) R4). If a later run
fails to read it, delete that one file and run again.

## 6. Test results (29 November 2026)

Environment: authoring sandbox, Docker Engine 29.9.3, `linux/amd64`. The
checkout was `developpement` at `0f33648`, merged into the Phase 3 branch.

| Check | Result |
|---|---|
| Build | OK in 77 s (cold cache); `pip check`: *No broken requirements found* |
| Lock complete | The editable install step installed only `orbitcu-0.1.0` |
| Image size | 1.2 GB (dependency layer 770 MB) |
| `orbitcu --help` (default `CMD`) | OK |
| `-h` of all 9 commands: `firms`, `optical`, `s5p`, `s5p-batch`, `era5`, `statusmap`, `sitemap`, `image-scores`, `so2-copper` | All OK |
| Imports: rasterio 1.5.2, numpy 2.5.5, pandas 3.1.1, h5py, netCDF4, scipy, cdsapi, xarray, h5netcdf, fsspec, pystac-client, planetary-computer | OK |
| User | `uid=10001(orbitcu) gid=10001(orbitcu)` |
| Registry (editable install) | `REPO_ROOT = /app`, `load_sites()` = 29 sites |
| PID 1 | `/usr/bin/tini -- orbitcu firms ...` |
| SIGTERM on a running CLI command (`firms`, retrying without network) | `docker stop` returned in under 1 s, exit code **143** |
| Missing key (`firms` without `FIRMS_MAP_KEY`) | Exit code 1 |
| Partial failure (`s5p-batch` with `--network none`) | Prints `SKIPPED 2026-10 ...`, exit code 0 (expected, see §5.5) |
| Mounted `/work`: `statusmap --no-download` | Writes `/work/output/status_map.html`, owned by 10001 |
| Read-only root filesystem (`--read-only --tmpfs /tmp`) with `statusmap --no-download` and `sitemap --data /data` | Both OK (`Smelter map (29 sites, ...)`) |
| Test suite in the image (pinned versions, Python 3.12) | **55 passed.** 1,345 warnings, all repeats of known deprecations (`shapely.ops.transform`, and `Pandas4Warning` with pandas 3.1.1). Locally: 55 passed, 6 warnings, with pandas 3.0.5 on Python 3.13. |
| `.dockerignore` | A context containing fake `.env`, `.env.local`, `rclone.conf`, `output/*.tif`, `cache/*.parquet`, `work/*.nc` and `logs/*.log` sent **none** of them; only `src/`, `data/registry`, `data/reference`, `docker/` and 5 small files were sent |
| Secrets in the image | No `.env` or `rclone.conf`; no key in the layer history; the only `*KEY*` variable is the base image's public `GPG_KEY` (Python release signing key) |
| Data in the image | No `*.tif`, `*.nc` or `*.parquet`; `/work` is empty |
| Real downloads from NASA FIRMS, Planetary Computer and CDS | **Not tested** (no provider keys and no outbound access to those hosts in the sandbox) |

### Deviations used for the sandbox build

The sandbox's network blocks Docker Hub (HTTP 429) and `deb.debian.org`
(HTTP 403), so the tested build used a generated copy of the Dockerfile with
exactly three differences:

1. The base image came from `mirror.gcr.io/library/python:3.12-slim-bookworm`
   (the same official image), through `--build-arg PYTHON_IMAGE`.
2. The sandbox proxy's CA certificate was added, so that pip could reach PyPI.
3. The `apt-get install libexpat1 tini` line was replaced by copies of
   `libexpat.so.1` (from the official `python:3.12-bookworm` image) and of
   Docker's bundled static `tini` 0.19.0 (the same version as Debian
   bookworm's `tini` package) to `/usr/bin/tini`.

Everything else (lock install, editable install, `pip check`, user,
entrypoint, `WORKDIR`) ran exactly as written. **To confirm on a normal
machine:** that `apt-get install libexpat1 tini` succeeds. It will also be
checked on every pull request by the `docker` job of
[`ci.yml`](../.github/workflows/ci.yml) (Phase 4), which runs the same checks
as §6 through [`docker_smoke_test.sh`](../.github/scripts/docker_smoke_test.sh).

## 7. Updating dependencies

The lock file pins the versions inside the image only; local installs still
follow `pyproject.toml`. To update it (for example once a semester, or when
`pyproject.toml` changes):

```bash
docker build --build-arg LOCK=none -t orbitcu:unpinned .
```

```bash
docker run --rm --entrypoint pip orbitcu:unpinned freeze --exclude-editable > docker/requirements.new
```

Copy the comment header from the old `docker/requirements.lock` onto the
new file, replace the old one with it, rebuild `orbitcu:dev` and run the
tests against the image (§5.4). Review the version changes in the pull
request diff.

If a new dependency is added to `pyproject.toml` but not to the lock, the
build still works: `pip install -e .` installs the missing package unpinned.
Update the lock to pin it again.

## 8. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `toomanyrequests` / HTTP 429 when pulling `python:3.12-slim-bookworm` | Docker Hub anonymous rate limit | `docker login`, wait, or `--build-arg PYTHON_IMAGE=mirror.gcr.io/library/python:3.12-slim-bookworm` |
| `apt-get update` fails during the build | No access to `deb.debian.org` (proxy or firewall) | Allow that host or configure the Docker build proxy |
| `ImportError: libexpat.so.1` | Image built from an older Dockerfile, or a different base image | Rebuild with the current Dockerfile |
| `FileNotFoundError: .../data/registry/smelter_sites.csv` | Package installed without `-e`, or `/app/data` replaced by a mount | Do not mount over `/app`; mount data on `/work` or `/data` |
| `PermissionError` under `/work` (Linux) | Host folder not writable by UID 10001 | See §5.2 |
| Results missing after the run | No volume on `/work` | Add `-v "$PWD/work:/work"` |
| `RuntimeError: FIRMS_MAP_KEY is not set` | No `--env-file .env`, or an empty value | Fill in `.env` (no quotes) |
| `--open` does nothing | No browser in the container | Open the HTML file from `work/output/` |
