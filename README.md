# OrbitCu

**Watching the world's largest copper smelters from space.**
CSE 406 Software Engineering term project, group CoPPernicus.

## Project report

**[Read the project report (PDF)](docs/latex/orbitcu_report.pdf)**, the reference document of the project
(LaTeX source: [`docs/latex/orbitcu_report.tex`](docs/latex/orbitcu_report.tex)).

It answers one question: can free satellite data tell, before the official
figures, how much copper the largest smelters produce, and is this information
worth money? It covers the goal and requirements, what was tried, the system
and its architecture, the data sources, the deployment, every result with its
evidence, and how to use the code.

| Result | Key number |
|---|---|
| Smelter list | 29 active smelters, 11.7 Mt/yr, about 47 % of world capacity |
| Running or stopped, every week | 55 stops and 57 restarts dated since 2019 |
| Copper output from heat | 8.0 % error vs 11.1 % naive on 99 hidden published figures |
| China nowcast | 2.78 % vs 2.95 % naive error, 11 days before the official figure |
| Trading | cable makers in Japan, Korea and India: Sharpe 1.26 (2014-2026), worst loss 3.8 %, ready for live trading |

## Documents

Everything is in [`docs/`](docs/):

| Document | Files |
|---|---|
| Project report | [`docs/latex/orbitcu_report.pdf`](docs/latex/orbitcu_report.pdf) (source `.tex` and `figures/` in the same folder) |
| Presentation (9 slides, speaker notes) | [`docs/presentation/OrbitCu_Presentation.pptx`](docs/presentation/OrbitCu_Presentation.pptx), [PDF](docs/presentation/OrbitCu_Presentation.pdf), [speaker script](docs/presentation/OrbitCu_Presentation_Script.pdf) |
| Poster (A3 landscape) | [`docs/poster/OrbitCu_Poster_A3.pptx`](docs/poster/OrbitCu_Poster_A3.pptx), [PDF](docs/poster/OrbitCu_Poster_A3.pdf) |

## How to run the program

OrbitCu is one Python package with one command-line tool, `orbitcu`. Every
step can be run by hand on a laptop, in Docker, or automatically every day on
Kubernetes.

### 1. Install and test (Python 3.10 or later)

```bash
git clone https://github.com/RobinDemClu/OrbitCu---SWE.git
cd OrbitCu---SWE
pip install -e ".[dev,era5,s5p,emissions]"
pytest                        # 91 unit tests, no internet and no key needed
```

### 2. Set the two free data keys

| Key | Where to get it | Used for |
|---|---|---|
| `FIRMS_MAP_KEY` | NASA FIRMS: https://firms.modaps.eosdis.nasa.gov/api/map_key | VIIRS heat spots |
| `CDSAPI_KEY` | Copernicus Climate Data Store profile page (accept the ERA5 licence) | ERA5 wind and clouds |

```bash
export FIRMS_MAP_KEY=...      # Windows PowerShell: $env:FIRMS_MAP_KEY = "..."
export CDSAPI_KEY=...         # Windows PowerShell: $env:CDSAPI_KEY = "..."
```

Images and SO2 (Microsoft Planetary Computer) need no key. Keys are never
committed; for Docker put them in a git-ignored `.env` file (`cp .env.example .env`).

### 3. Download, compute and look at the results

```bash
orbitcu statusmap --open                  # VIIRS heat of the last 12 months on a world map
orbitcu optical --sensor sentinel2 --sites PL-GLOGOW --start 2026-10-01 --end 2026-10-31
orbitcu era5-update --out output          # wind and cloud cover at each smelter
orbitcu activity-index --results <results folder>   # weekly status, index, dated stops
orbitcu nowcast-china  --results <results folder>   # China output nowcast
orbitcu trading-signal --results <results folder>   # weekly position of the cable-maker rule
orbitcu sitemap --data <results folder> --out output/carte_statut_fonderies.html   # results page (7 tabs)
orbitcu serve --dir output --open         # serve the page at http://localhost:8000/
```

The results folder (weekly status since 2019, index, estimates, nowcast,
trading history, about 0.3 GB) is not stored in Git: it lives in the project's
Azure storage under `work/current/results/`, restored to `/work/results` on the VM before each daily run. Every
command has `-h`, and the report's appendix "Using the code" lists them all.

### 4. Run in Docker

```bash
cp .env.example .env          # then put your keys in .env
docker build -t orbitcu:dev .
docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
```

### 5. Run every day on Kubernetes

```bash
kubectl apply -k infra/kubernetes/local   # Docker Desktop: results page at http://localhost:8080/
kubectl apply -k infra/kubernetes         # always-on machine (k3s), daily runs at 06:30 UTC
```

The production set-up (Azure VM, storage, secrets) is described step by step
under [Infrastructure](#infrastructure) below.

### 6. Publish the results page on the internet

The page can be shared through a free Cloudflare quick tunnel, with no port
opened and no account:

```bash
orbitcu serve --dir output                       # page at http://localhost:8000/
cloudflared tunnel --url http://localhost:8000   # prints a public https://<words>.trycloudflare.com link
```

The link is public and changes each time the tunnel restarts; a named
Cloudflare tunnel on your own domain gives a fixed address.

## Repository layout

```
docs/latex/          project report (PDF, LaTeX source, figures)
docs/presentation/   presentation (pptx with speaker notes, PDF, script)
docs/poster/         A3 poster (pptx, PDF)
src/orbitcu/         Python package (sites, ingestion, status map, SO2, activity index, nowcast, signal, results page)
tests/               unit tests (no network)
scripts/             analysis scripts (trading, nowcast, figures, ...)
notebooks/           hit-ratio notebook of the trading rule
data/registry/       smelter registry, exclusions, site coordinates, thumbnails
data/reference/      known events, published output and official statistics (validation)
data/nowcast/        China nowcast results
data/trading/        market data, strategy searches and the frozen trading rules
data/nickel/         nickel price check (side study)
Dockerfile, docker/  container image and its pinned dependencies
.github/             CI/CD workflows and their helper scripts
infra/kubernetes/    Kubernetes manifests (Kustomize)
infra/scripts/       daily pipeline and backfills run by Kubernetes
infra/storage/       durable-storage adapter (check, upload, restore, backup)
```

## Infrastructure

**Deployment status (December 2026):**

| Part | Status |
|---|---|
| Container image | Published on GHCR from `main` after the full CI |
| Always-on machine | **Running**: a small Azure VM (about 4 GiB of memory, Ubuntu 24.04) with single-node k3s |
| Daily run (`orbitcu-daily`, 06:30 UTC) | **Running**: one successful run every day since 3 December 2026 (`firms`, `firms-noaa20`, `s5p`, `era5` daily; `images` and `so2` on Mondays). Note: NASA FIRMS has delivered almost no S-NPP detections since November 2026, so the published status map counts NOAA-20 days from November 2026 (`ORBITCU_STATUSMAP_NOAA20_FROM`, default `2026-11`; needs an image built from commit 24ecc98 or later). S-NPP is still downloaded for the index and the trading signal |
| Daily upload (`orbitcu-upload`, 12:00 UTC) | **Running**: Azure Blob container `orbitcu` (France Central); first upload 458 files, about 100 MB |
| `index`, `nowcast`, `signal`, `map` | **Running** from 14 December 2026: the results folder was added to the storage on 13 December (780 files, checked with the daily commands) and the daily run restores and updates it |
| Public results page | **Available on demand**: `orbitcu serve` behind a Cloudflare quick tunnel (address `*.trycloudflare.com`, changes when the tunnel restarts) |
| Backup to a second storage | **Not enabled**: the tooling is ready and tested (`backup-cronjob.yaml`), but no second storage exists, so there is a **single durable copy** of the data |

Keys and the storage SAS live only in Kubernetes Secrets on the VM. Market
prices and official statistics are still updated by hand.

### Architecture overview

```
GitHub ──CI (tests, image, Kubernetes, security)──► GHCR image ghcr.io/robindemclu/orbitcu:<sha>
                                                          │
Kubernetes namespace orbitcu                              ▼
  06:30 UTC CronJob orbitcu-daily : restore missing files ─► daily.sh (downloads, analysis, results map)
  12:00 UTC CronJob orbitcu-upload: check files ─► copy-only upload
  PVC /work (working copy)                    Azure Blob (durable copy) ──weekly──► second storage (backup, not enabled)
```

The infrastructure only runs `orbitcu` CLI commands: every step can also be
run by hand on a laptop.

### Docker usage

```bash
cp .env.example .env          # then put your own keys in .env (never commit it)
docker build -t orbitcu:dev .
docker run --rm orbitcu:dev --help
docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
```

Results land in `work/output/` and downloads in `work/cache/` (both
git-ignored). On Windows PowerShell use `"${PWD}/work:/work"`. The image runs
as a non-root user, with tini, and contains no data and no key.

### CI workflow

[`ci.yml`](.github/workflows/ci.yml) runs on every pull request and push to
`developpement` / `main`:

* `pytest` on Python 3.10, 3.12 and 3.14;
* the Docker build and smoke tests, the storage test against an Azure Blob
  emulator, and the pipeline script tests;
* the Kubernetes manifests (kubeconform and a Kind cluster test);
* secret scanning (gitleaks) and a workflow-policy check.

There are no secrets in CI and every action is SHA-pinned.

### Container image location

`ghcr.io/robindemclu/orbitcu:<full commit SHA>` (immutable; use this tag to
deploy), `:X.Y.Z` / `:X.Y` for release tags `vX.Y.Z`, and `:main`. There is no
`latest`. The image is published by
[`docker-publish.yml`](.github/workflows/docker-publish.yml) after the full CI
passes on `main` or on a release tag. The deployed tag is set in
`infra/kubernetes/kustomization.yaml` on the VM.

### Kubernetes setup

Plain manifests and Kustomize in [`infra/kubernetes/`](infra/kubernetes/):

* `base/`: the namespace with Pod Security `restricted`, NetworkPolicies,
  the ConfigMap, the PVC, two CronJobs and the results page server
  (`orbitcu-web`, read-only, the only open port);
* `kustomization.yaml`: production entry point, image tag; the page is reached with
  `kubectl -n orbitcu port-forward svc/orbitcu-web 8080:80` (http://localhost:8080/);
* `local/`: the same for a personal computer (Docker Desktop with Kubernetes):
  `kubectl apply -k infra/kubernetes/local` publishes the page at http://localhost:8080/;
* `backfill-job.yaml`, `backup-cronjob.yaml`, `restore-from-backup-job.yaml`:
  manual or opt-in;
* `test/`: an overlay with an in-cluster storage emulator, and the
  end-to-end tests.


### Daily scheduling

`orbitcu-daily` runs at **06:30 UTC** with `concurrencyPolicy: Forbid`, up to
3 attempts after a crash (none after a `partial` or `locked` result, which a
retry would only repeat) and a 4 h limit. Each step is independent, so one failing source
does not stop the others:

| Step | Command | What it does |
|---|---|---|
| `firms`, `firms-noaa20` | `statusmap` | VIIRS night heat from the two satellites |
| `s5p` | `s5p-batch` | Sentinel-5P SO2 pixels around each smelter |
| `images` | `image-scores` | Sentinel-2 / Landsat heat score per image (Mondays) |
| `era5` | `era5-update` | ERA5 wind and cloud cover at each smelter, new days only |
| `so2` | `so2-copper` | SO2 emission per month and copper estimate (Mondays) |
| `index` | `activity-index` | weekly running/stopped status, activity index, dated stops |
| `nowcast` | `nowcast-china` | China output estimate for months not yet published |
| `signal` | `trading-signal` | weekly position of the trading candidate |
| `map` | `sitemap` | results map rebuilt from the updated results |

`index`, `nowcast`, `signal` and `map` work on the results folder
`/work/results` (a copy of the project data folder, kept by the durable
storage); they add the new days and recompute the recent weeks only. Market
prices and official statistics are still updated by hand. Steps take a run
lock, write a JSON summary, and can post failures to a chat webhook. `orbitcu-upload` runs at **12:00 UTC**. Historical backfills
run separately with [`backfill.sh`](infra/scripts/backfill.sh).

### Storage architecture

* **Durable copy:** Azure Blob, container `orbitcu`, laid out as
  `<dataset>/current|versions|history`. Uploads are copy-only and never
  delete; replaced files are kept in `versions/`; damaged files are never
  uploaded.
* **Working copy:** the PVC `/work`. It is refilled from the durable copy
  after a loss.
* **Second copy:** a weekly backup to another storage (`backup-cronjob.yaml`,
  Sundays 15:30 UTC). **Not enabled yet:** it needs a second storage account
  or provider. A second account in the same Azure for Students subscription
  would not survive the end of the subscription; an external drive would.
* **Never:** satellite data in Git or in the image.

Tested against the Azure Blob emulator, including the loss of the whole
primary storage, and in production with the real Azure account (uploads with a
container SAS without delete permission and `KEEP_VERSIONS=0`). The second
storage is not created.

### Secrets configuration

`FIRMS_MAP_KEY` and `CDSAPI_KEY` (data providers), the storage SAS
(`rclone.conf`), and optionally `ORBITCU_NOTIFY_URL`:

* on a laptop, in a git-ignored `.env` (template [`.env.example`](.env.example));
* in Kubernetes, in Secrets created from git-ignored files.

They are never in Git, images, CI or logs; pipeline logs are redacted.

### Local testing instructions

No key and no cloud account are needed:

```bash
pytest                                                     # unit tests
docker build -t orbitcu:dev . && bash .github/scripts/docker_smoke_test.sh orbitcu:dev
bash infra/storage/test_storage_roundtrip.sh orbitcu:dev   # storage + backup (Azure Blob emulator)
kind create cluster --name orbitcu-test
docker tag orbitcu:dev ghcr.io/robindemclu/orbitcu:dev && kind load docker-image ghcr.io/robindemclu/orbitcu:dev --name orbitcu-test
bash infra/kubernetes/test/test_cluster.sh                 # manifests on a real cluster
bash infra/kubernetes/test/validate_real_data.sh             # real satellite data, backup, disaster recovery
```

### Deployment instructions

In order: publish the image (merge to `main`), create the Azure storage and
upload the data the team already has (including the results folder), install
k3s on an always-on machine, create the Secrets `orbitcu-credentials` (keys)
and `orbitcu-storage` (`rclone.conf`) from git-ignored files, set the image
tag with `kustomize edit set image`, `kubectl apply -k infra/kubernetes`,
start a first run with
`kubectl -n orbitcu create job --from=cronjob/orbitcu-daily first-run`, then
enable the weekly backup.

Notes from the real deployment:

* Student subscriptions only allow some regions and have a vCPU quota of 0
  for several VM families: check *Subscriptions → Usage + quotas* before
  choosing a VM size. Keep the VM in the storage account's region.
* The memory limits (2.5 GiB for a run) are sized for a 4 GiB VM; check the
  peak with `kubectl -n orbitcu top pod` during a Monday run.
* `CDSAPI_KEY` is the personal access token of the CDS profile page, and the
  ERA5 licences must be accepted on the CDS website.
* On Windows, run the `.sh` scripts from WSL2 (Ubuntu) with Docker Desktop's
  WSL integration; `.gitattributes` keeps them with Unix line endings.
* A VM bills its compute while it runs: stop it in the portal when the
  project no longer needs daily runs.

### Troubleshooting

| Symptom | What to check |
|---|---|
| A daily Job `Failed` | `kubectl -n orbitcu logs job/<name> -c pipeline`: the summary table names the failed step; `/work/logs/last-daily.json` has the same |
| Run status `partial` (exit 3) | a source reported gaps (`SKIPPED`, missing orbits, FIRMS quota, wrong key): the Job shows `Failed` (reason `PodFailurePolicy`, no automatic retry) and the next day's run fills the gaps; after fixing a key, start a run by hand |
| Exit 75 `locked` | another run or a backfill holds `/work/.orbitcu.lock`; a lock without heartbeat for 15 min is taken over |
| `era5` step partial | the CDS refused queued requests: lower `ORBITCU_ERA5_WORKERS` |
| Storage "object count went DOWN" | the upload stops on purpose; restore from `versions/` or the backup |

## Team

Baptiste, Radu, Ethan, Robin.
