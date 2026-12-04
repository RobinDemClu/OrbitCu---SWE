# OrbitCu

**Watching the world's largest copper smelters from space.**
CSE 406 Software Engineering term project, team CoPPernicus.

| | |
|---|---|
| **Project report** | [`docs/latex/orbitcu_report.pdf`](docs/latex/orbitcu_report.pdf) (LaTeX source [`orbitcu_report.tex`](docs/latex/orbitcu_report.tex)) |
| **Presentation** | [`docs/presentation/OrbitCu_Presentation.pptx`](docs/presentation/OrbitCu_Presentation.pptx) (speaker script in the slide notes and in [`OrbitCu_Presentation_Script.pdf`](docs/presentation/OrbitCu_Presentation_Script.pdf)) |

OrbitCu is an open, reproducible pipeline that uses **free satellite data** to
measure, every week, whether the world's largest copper smelters are running.
The activity signal is turned into capacity-weighted indices, used to estimate
copper output, to nowcast Chinese refined copper before the official statistics,
and to test trading strategies point in time.

The report covers the goal and requirements, architecture, data sources,
smelter registry, results, how to use the code, difficulties and possible
improvements. The containers, the daily runs on Kubernetes and the storage are
described in its section "Deployment: containers and daily runs"; the commands
are summarised under [Infrastructure](#infrastructure) below.

> **Status (December 2026): the project is complete.** Every step of the chain
> is built and tested: smelter registry (29 sites), the 5 satellite sources,
> heat scores and SO2 emissions, weekly running/stopped status and activity
> index, copper output estimates, China nowcast, trading backtests and signal,
> and the offline results page, all run by one daily job on an Azure virtual
> machine (see [Infrastructure](#infrastructure)).

## Repository layout

```
data/registry/      smelter registry, exclusions, site coordinates, thumbnails
data/reference/     known events, published output and official statistics (validation)
data/activity_index/ weekly status, activity index and dated stops (results)
data/nowcast/       China nowcast results
data/trading/       market data, strategy searches and the frozen trading rules
data/nickel/        nickel price check (side study)
src/orbitcu/        Python package (sites, ingestion, status map, SO2, activity index, nowcast, signal)
tests/              unit tests (no network)
scripts/            analysis scripts (trading, nowcast, ...)
docs/latex/         project report (LaTeX + PDF)
docs/presentation/  presentation (slides with speaker notes, script)
Dockerfile, docker/ container image and its pinned dependencies
.github/            CI/CD workflows and their helper scripts
infra/kubernetes/   Kubernetes manifests (Kustomize)
infra/scripts/      daily pipeline and backfills run by Kubernetes
infra/storage/      durable-storage adapter (check, upload, restore, backup)
```

## Quick start

```bash
pip install -e ".[dev,era5,s5p,emissions]"
export FIRMS_MAP_KEY=...      # Windows PowerShell: $env:FIRMS_MAP_KEY = "..."
export CDSAPI_KEY=...         # Windows PowerShell: $env:CDSAPI_KEY = "..."
pytest                        # unit tests, no network (needs the extras above)
orbitcu statusmap --open      # interactive smelter status map
orbitcu sitemap --data <data folder>   # results map (status, events, output, alerts, images, SO2)
orbitcu serve --dir output --open     # serve the results page at http://localhost:8000/
```

All commands and options are described in the report, section "Using the code".

## Infrastructure

**Deployment status (3 December 2026):**

| Part | Status |
|---|---|
| Container image | Published on GHCR from `main` after the full CI |
| Always-on machine | **Running**: a small Azure VM (about 4 GiB of memory, Ubuntu 24.04) with single-node k3s |
| Daily run (`orbitcu-daily`, 06:30 UTC) | **Running**: `firms`, `firms-noaa20`, `s5p`, `era5` ok on the first real runs; `images` and `so2` run on Mondays |
| Daily upload (`orbitcu-upload`, 12:00 UTC) | **Running**: Azure Blob container `orbitcu` (France Central); first upload 458 files, about 100 MB |
| `index`, `nowcast`, `signal`, `map` | **Waiting** for the project results folder to be uploaded to `results/` in the storage (they are skipped until then) |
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
