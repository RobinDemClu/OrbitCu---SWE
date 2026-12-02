# OrbitCu

OrbitCu is an open, reproducible pipeline that uses **free satellite data** to
measure, every day, whether the world's largest copper smelters are running.
The activity signal is turned into capacity-weighted indices, used to nowcast
refined copper supply before official statistics are published, and tested
inside point-in-time backtests of copper futures strategies.

CSE 406 Software Engineering term project, team CoPPernicus.

## Documentation

**All the documentation is in one file:
[`docs/latex/orbitcu_report.pdf`](docs/latex/orbitcu_report.pdf)**
(LaTeX source `docs/latex/orbitcu_report.tex`). It covers the project goal and
requirements, architecture, data sources, smelter registry, what has been built,
how to use the code, difficulties and next steps.

Infrastructure documentation (Docker, Kubernetes, daily automation, storage,
CI/CD, security) is in [`docs/`](docs/README.md), see
[Infrastructure](#infrastructure) below.

> **Status (December 2026): the project is complete.** Every step of the chain
> is built and tested: smelter registry (29 sites), the 5 satellite sources,
> heat scores and SO2 emissions, weekly running/stopped status and activity
> index, copper output estimates, China nowcast, trading backtests and the
> offline results page. The daily runs are built and tested in containers but
> not deployed; this and other improvements are listed in the report, section
> "What could be improved".

## Repository layout

```
data/registry/      smelter registry, exclusions, site coordinates
data/reference/     known events and published output (validation)
src/orbitcu/        Python package (sites, ingestion, geolocation, status map, SO2)
tests/              unit tests (no network)
scripts/            analysis scripts (trading, nowcast, ...)
docs/latex/         project documentation (LaTeX + PDF)
docs/*.md           infrastructure documentation (index: docs/README.md)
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
pytest                        # 76 tests, no network (needs the extras above)
orbitcu statusmap --open      # interactive smelter status map
orbitcu sitemap --data <data folder>   # results map (status, events, output, alerts, images, SO2)
```

All commands and options are described in the report, section "Using the code".

## Infrastructure

> **Status (December 2026, project complete):** the Docker image, CI, image publishing, the
> durable-storage adapter with backup, the Kubernetes manifests, the daily
> automation and the security controls are **implemented and tested**:
>
> * the pipeline downloaded real Sentinel-2 data inside Kubernetes;
> * the CI runs on every pull request.
>
> **Nothing is deployed for real use:** deployment was left as an improvement
> after the project. It needs an always-on machine, the Azure storage account,
> and the data-provider keys in a Secret. Runs are started by hand, and no
> image is published until the workflow reaches `main`.
>
> * What exists, what was tested and what remains:
>   [`docs/IMPLEMENTATION_STATUS.md`](docs/IMPLEMENTATION_STATUS.md).
> * The ordered deployment checklist: [`docs/deployment.md`](docs/deployment.md).
> * The final report (architecture, results, limits, costs, next steps):
>   [`docs/FINAL_REPORT.md`](docs/FINAL_REPORT.md).

### Architecture overview

```
GitHub ──CI (tests, image, Kubernetes, security)──► GHCR image ghcr.io/robindemclu/orbitcu:<sha>
                                                          │
Kubernetes namespace orbitcu                              ▼
  06:30 UTC CronJob orbitcu-daily : restore missing files ─► daily.sh (incremental orbitcu CLI steps)
  12:00 UTC CronJob orbitcu-upload: check files ─► copy-only upload
  PVC /work (working copy)                    Azure Blob (durable copy) ──weekly──► second storage (backup)
```

The application is not changed: the infrastructure runs the existing
`orbitcu` CLI. See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the
decisions (CronJob rather than Argo, rclone rather than a mount, costs), and
[`docs/INFRASTRUCTURE_AUDIT.md`](docs/INFRASTRUCTURE_AUDIT.md) for the audit
of the code it is built on.

### Docker usage

```bash
cp .env.example .env          # then put your own keys in .env (never commit it)
docker build -t orbitcu:dev .
docker run --rm orbitcu:dev --help
docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
```

Results land in `work/output/` and downloads in `work/cache/` (both
git-ignored). On Windows PowerShell use `"${PWD}/work:/work"`. The image runs
as a non-root user, with tini, and contains no data and no key. Details:
[`docs/DOCKER.md`](docs/DOCKER.md).

### CI workflow

[`ci.yml`](.github/workflows/ci.yml) runs on every pull request and push to
`developpement` / `main`:

* `pytest` on Python 3.10, 3.12 and 3.14;
* the Docker build and smoke tests, the storage test against an Azure Blob
  emulator, and the pipeline script tests;
* the Kubernetes manifests (kubeconform and a Kind cluster test);
* secret scanning (gitleaks) and a workflow-policy check.

There are no secrets in CI and every action is SHA-pinned. Details:
[`docs/CI_CD.md`](docs/CI_CD.md).

### Container image location

`ghcr.io/robindemclu/orbitcu:<full commit SHA>` (immutable; use this tag to
deploy), `:X.Y.Z` / `:X.Y` for release tags `vX.Y.Z`, and `:main`. There is no
`latest`. The image is published by
[`docker-publish.yml`](.github/workflows/docker-publish.yml) after the full CI
passes on `main` or on a release tag. **None is published yet.**
[Naming and release steps](docs/CI_CD.md#image-naming-convention).

### Kubernetes setup

Plain manifests and Kustomize in [`infra/kubernetes/`](infra/kubernetes/):

* `base/`: the namespace with Pod Security `restricted`, a NetworkPolicy,
  the ConfigMap, the PVC and two CronJobs;
* `kustomization.yaml`: production entry point, image tag;
* `backfill-job.yaml`, `backup-cronjob.yaml`, `restore-from-backup-job.yaml`:
  manual or opt-in;
* `test/`: an overlay with an in-cluster storage emulator, and the
  end-to-end tests.

Details: [`docs/KUBERNETES.md`](docs/KUBERNETES.md).

### Daily scheduling

`orbitcu-daily` runs at **06:30 UTC** with `concurrencyPolicy: Forbid`, up to
3 attempts and a 4 h limit. Each source is an independent step: FIRMS status
map, Sentinel-5P, and weekly Sentinel-2/Landsat image scores. Steps are
incremental, take a run lock, write a JSON summary, and can post failures to
a chat webhook. `orbitcu-upload` runs at **12:00 UTC**. Historical backfills
run separately with [`backfill.sh`](infra/scripts/backfill.sh). Details:
[`docs/OPERATIONS.md`](docs/OPERATIONS.md).

### Storage architecture

* **Durable copy:** Azure Blob, container `orbitcu`, laid out as
  `<dataset>/current|versions|history`. Uploads are copy-only and never
  delete; replaced files are kept in `versions/`; damaged files are never
  uploaded.
* **Working copy:** the PVC `/work`. It is refilled from the durable copy
  after a loss.
* **Second copy:** a weekly backup to another storage.
* **Never:** satellite data in Git or in the image.

Tested against the Azure Blob emulator, including the loss of the whole
primary storage. **The Azure account and the second storage are not created
yet.** Details: [`docs/STORAGE.md`](docs/STORAGE.md).

### Secrets configuration

`FIRMS_MAP_KEY` and `CDSAPI_KEY` (data providers), the storage SAS
(`rclone.conf`), and optionally `ORBITCU_NOTIFY_URL`:

* on a laptop, in a git-ignored `.env` (template [`.env.example`](.env.example));
* in Kubernetes, in Secrets created from git-ignored files.

They are never in Git, images, CI or logs; pipeline logs are redacted.
Details, rotation and incident steps: [`docs/SECURITY.md`](docs/SECURITY.md).

### Local testing instructions

No key and no cloud account are needed:

```bash
pytest                                                     # 76 tests
docker build -t orbitcu:dev . && bash .github/scripts/docker_smoke_test.sh orbitcu:dev
bash infra/storage/test_storage_roundtrip.sh orbitcu:dev   # storage + backup (Azure Blob emulator)
kind create cluster --name orbitcu-test
docker tag orbitcu:dev ghcr.io/robindemclu/orbitcu:dev && kind load docker-image ghcr.io/robindemclu/orbitcu:dev --name orbitcu-test
bash infra/kubernetes/test/test_cluster.sh                 # manifests on a real cluster
bash infra/kubernetes/test/validate_phase10.sh             # real satellite data, backup, disaster recovery
```

Set-up of Python, Docker and Kind: [`docs/ENVIRONMENT_SETUP.md`](docs/ENVIRONMENT_SETUP.md).

### Deployment instructions

The ordered checklist, from the team decisions to the first daily run, is
[`docs/deployment.md`](docs/deployment.md): publish the image, create the
storage, prepare a k3s machine, create the Secrets, `kubectl apply -k
infra/kubernetes`, run the first Job, then enable the backup.

### Troubleshooting

| Symptom | See |
|---|---|
| `FileNotFoundError ... smelter_sites.csv`, scipy missing for `pytest`, `libexpat` | [`docs/OPERATIONS.md`](docs/OPERATIONS.md#7-troubleshooting) |
| A daily Job `Failed`: `partial`, `locked` (exit 75), missing key | [`docs/OPERATIONS.md`](docs/OPERATIONS.md#22-results-exit-codes-and-where-to-look) |
| Storage: "object count went DOWN", a damaged file, storage lost | [`docs/STORAGE.md`](docs/STORAGE.md#112-recovery-runbooks) |
| Image build or run problems | [`docs/DOCKER.md`](docs/DOCKER.md#8-troubleshooting) |
| CI failures | [`docs/CI_CD.md`](docs/CI_CD.md#if-ci-fails) |

## Team

Baptiste, Radu, Ethan, Robin.
