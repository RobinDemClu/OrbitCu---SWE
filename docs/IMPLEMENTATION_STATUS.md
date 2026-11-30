# OrbitCu — Infrastructure Implementation Status

> Last updated: **30 November 2026** (branch `feature/phase7-kubernetes`, stacked on
> PR #17 (Phase 6), #16 (Phase 5), #15 (Phase 4), #14 (Phase 3) and #13 (Phase 2)).
> Legend: ✅ exists and verified · 🧪 designed and tested locally, not
> committed · 📝 designed (documented only) · ⛔ blocked / needs a decision
> · ❌ not started.

## 1. Summary

The **application** works and is run by hand. Five infrastructure parts are
implemented:

* **Phase 3 (Docker):** `Dockerfile`, `.dockerignore`, a dependency lock
  file, `.env.example` and the `.gitignore` rules for local secrets. The image
  was built and tested ([DOCKER.md](DOCKER.md) §6).
* **Phase 4 (CI):** `.github/workflows/ci.yml` runs pytest on Python 3.10,
  3.12 and 3.14, plus a Docker build with smoke tests. **Its first run on
  GitHub (PR #15) passed all 4 checks** ([CI_CD.md](CI_CD.md) §7).
* **Phase 5 (image publishing):** `.github/workflows/docker-publish.yml`
  publishes `ghcr.io/robindemclu/orbitcu:<commit-sha>` from `main` and
  release tags, only after the full CI passes. **No image is published yet:**
  the first push happens when the workflow reaches `main`.
* **Phase 6 (durable storage adapter):** `infra/storage/` checks the data
  before upload, then uploads copy-only with kept versions, restores and
  verifies, against Azure Blob, S3 or a local disk. It is tested end to end
  against the Azure Blob emulator, in CI too ([STORAGE.md](STORAGE.md) §10).
  **The real Azure account is not created** (team approval needed).
* **Phase 7 (Kubernetes):** `infra/kubernetes/` (namespace with Pod Security
  `restricted`, NetworkPolicy, ConfigMap, PVC, the daily and upload
  CronJobs, a backfill Job, a test overlay) and `infra/scripts/daily.sh`.
  Tested on a real k3s v1.37 cluster: server dry run, an end-to-end test of
  20/20 checks, and the `Forbid` scheduling. CI runs it on Kind. The pipeline
  has only run in **dry-run mode** on a cluster ([KUBERNETES.md](KUBERNETES.md) §7).

Not done: **real daily runs** (Phase 8: real downloads from a container,
backfill procedure, monitoring), the **cloud storage account**, and an
**always-on machine** to run the CronJobs. No cloud resource exists. Nothing has been deployed to any cluster or cloud.

## 2. Existing functionality (verified)

| Item | Status | Evidence |
|---|---|---|
| `orbitcu` CLI: `firms`, `optical`, `s5p`, `s5p-batch`, `era5`, `statusmap`, `sitemap` (new on `developpement`), `image-scores`, `so2-copper` | ✅ | `--help` of every command; [INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md) §4 |
| Unit tests | ✅ 55 passed | `pytest` on Python 3.13.18 with all extras, and inside the Docker image (Python 3.12, pinned versions) |
| Incremental, resumable downloads (`statusmap` FIRMS cache, `s5p-batch`, `image-scores`) | ✅ (code reading) | Audit §5 |
| No-look-ahead metadata (`acquired_at`, `available_at`, `pit_basis`) | ✅ (code reading) | `src/orbitcu/ingest/pit.py` |
| Smelter registry (29 sites) | ✅ | `data/registry/smelter_sites.csv` |
| Secrets kept out of Git | ✅ | History scan ([SECURITY.md](SECURITY.md) §7) |
| Downloaded data kept out of Git | ✅ | `.gitignore` has `/output/`, `/cache/`; no imagery tracked |

## 3. Infrastructure

| Component | Target file(s) | Status | Notes |
|---|---|---|---|
| Documentation set | `README.md`, `docs/*.md` | ✅ | This phase |
| Dockerfile | `Dockerfile` | ✅ | Phase 3. Built and tested: all 9 commands, non-root, tini/SIGTERM, read-only root filesystem, 55 tests in the image. The `apt-get install libexpat1 tini` line, which the sandbox could not run, **built on GitHub's runner** in the first CI run. |
| `.dockerignore` | `.dockerignore` | ✅ | Tested with fake secrets and data files: none reached the build context |
| Dependency lock for the image | `docker/requirements.lock` | ✅ | 75 lines, Python 3.12/Linux; update procedure in [DOCKER.md](DOCKER.md) §7 |
| `.env.example`, `.gitignore` additions | `.env.example`, `.gitignore` | ✅ | Placeholders only; `git check-ignore` confirmed `.env`, `.env.*`, `rclone.conf`, `/work/`, `/logs/`, `*.tmp` are ignored and `.env.example` is not |
| CI workflow | `.github/workflows/ci.yml`, `.github/scripts/` | ✅ | Phase 4. Schema-valid, SHA-pinned, `contents: read`, no secrets. **First GitHub run (PR #15): 4/4 checks passed.** Also callable by the publish workflow (`workflow_call`). |
| Action updates | `.github/dependabot.yml` | ✅ | Monthly grouped PR into `developpement`; schema-valid; takes effect once on the default branch `main` |
| Branch protection requiring CI | GitHub settings | ❌ | A repo admin sets it after the first run ([CI_CD.md](CI_CD.md) §6) |
| Image publishing workflow | `.github/workflows/docker-publish.yml`, `.github/scripts/check_release_version.py` | ✅ (not yet run for real) | Phase 5. Schema-valid, SHA-pinned; `packages: write` only on the publish job; publishes only after CI passes; verifies the pushed image by digest. Push path tested against a local registry. The PR runs a dry run. |
| Published image | `ghcr.io/robindemclu/orbitcu:<sha>` | ❌ | Created by the first push to `main` after merge |
| Package visibility public | GHCR package settings | ❌ | The owner (`RobinDemClu`) does it once after the first publish ([CI_CD.md](CI_CD.md) §4) |
| Kubernetes manifests | `infra/kubernetes/` (`base/`, `kustomization.yaml`, `backfill-job.yaml`, `secret.example.yaml`, `test/`) | ✅ | Phase 7. Server dry run on Kubernetes 1.37; real Jobs on k3s: first run on empty storage, upload with a damaged file, loss of the PVC and restore, failure visible as `Failed`: **20/20**; `Forbid` scheduling verified; Pod Security `restricted` enforced. CI on Kind (with kubeconform). |
| Daily pipeline script | `infra/scripts/daily.sh` | ✅ (dry run only) | Phase 7, first version. Ran inside the CronJob on a cluster in dry-run mode; missing-key and SIGTERM tests in Docker. **No real API run yet** (Phase 8). |
| Durable object storage (Azure Blob) | Azure resources | ⛔ | Needs team approval (uses Azure for Students credit) and an account owner |
| Storage adapter | `infra/storage/` (`check_files.py`, `storage_sync.sh`, `rclone.conf.example`, `azure-lifecycle-policy.json`) | ✅ | Phase 6. End-to-end test against Azurite (Azure Blob emulator): **25/25 checks**, including loss and restore, no duplicates, versions kept, nothing deleted, damaged files never overwrite good copies, and a no-delete SAS. Two mutation tests prove the test catches regressions. 17 unit tests. Runs in CI. |
| Backup / second copy | – | ❌ | Not configured. Supported by the adapter (a second `RCLONE_REMOTE`, for example an external drive, [STORAGE.md](STORAGE.md) §11) |
| Always-on cluster for unattended runs | VM / k3s or AKS | ⛔ | Needs approval; Kind runs only while a laptop is on |
| Monitoring / alerting | – | ❌ | Manual `kubectl get jobs` check for now |
| Validation on Kind (Phase 10 plan) | – | ❌ | [OPERATIONS.md](OPERATIONS.md) §5 |

## 4. Gaps in the application that limit automation

These need **small code changes**, and the code owners have to agree first.
The infrastructure work did not change any application code.

| # | Gap | Effect | Smallest fix |
|---|---|---|---|
| G1 | No CLI command produces `output/era5_ts/` | `so2-copper` cannot run in the daily pipeline | Add `orbitcu era5-ts` that wraps `era5.retrieve_timeseries` |
| G2 | `s5p-batch`, `statusmap` and `image-scores` exit 0 on partial failure | Kubernetes reports success | Return a non-zero exit code (the script's log scan works around it for now) |
| G3 | Direct `to_parquet` writes in `statusmap` and `image_scores` | A kill mid-write can leave a corrupt file that is then skipped | Write to `*.tmp`, then rename (as `s5p_batch` already does) |
| G4 | `optical`/`firms`/`s5p` overwrite per-window files; `era5` never refreshes a month | Not usable for daily accumulation | Per-month files, or append mode |
| G5 | Registry path tied to `__file__` (`REPO_ROOT`) | Forces an editable install | Optional `ORBITCU_REGISTRY_DIR` override |
| G6 | Fusion, indices, copper estimate and trading have no CLI | They cannot be scheduled | Add commands as these modules mature |
| G7 | No pinned dependencies in `pyproject.toml` | Local installs are not reproducible (the image is pinned since Phase 3) | CI records the resolved versions of each run (artifact `tests-py<version>`) |
| G8 | README said 24 tests, the report says 42, the real count is 55 | Confusing | README fixed; the LaTeX report still says 42 |

## 5. Next steps (in order)

1. **Review and merge this documentation PR** into `developpement`.
2. ~~Add `Dockerfile`, `.dockerignore`, `.env.example` and the `.gitignore`
   additions~~ (done, Phase 3). **Remaining:** build once on a team laptop to
   confirm the `apt-get install libexpat1 tini` line (`docker build -t
   orbitcu:dev .`).
3. ~~Add `.github/workflows/ci.yml`; check Python 3.10~~ (done, Phase 4; first
   GitHub run green). **Remaining:** a repo admin turns on branch protection on
   `main`, requiring the 4 CI checks. This matters more now, because every
   push to `main` publishes an image.
4. ~~Add `infra/kubernetes/`, `infra/scripts/daily.sh` and a Kubernetes CI
   job~~ (done, Phase 7). **Remaining:** Phase 8, real daily runs: one real
   pipeline run in a container with real keys, then a deployment on an
   always-on machine.
5. ~~Add `docker-publish.yml`~~ (done, Phase 5). **Remaining:** merge into
   `main` (this publishes the first image), check the "Publish image" run,
   make the package public, and optionally tag `v0.1.0` as the first release
   ([CI_CD.md](CI_CD.md) §4).
6. Team decision: create the Azure Storage account (settings in
   [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) §4 and the credential choice
   in [STORAGE.md](STORAGE.md) §9). Measure the current data volume
   (`check_files.py` prints it), then upload the existing laptop data once with
   `storage_sync.sh upload`. Check Azure blob versioning on one test file if
   set-up 1 (`KEEP_VERSIONS=0`) is chosen.
7. Run the Phase 10 validation on Kind ([OPERATIONS.md](OPERATIONS.md) §5)
   and record the results here.
8. Team decision: an always-on host for unattended daily runs.
9. With the code owners: G1–G3, then add `so2-copper` to the daily script.
10. Later: Argo Workflows once several dependent jobs exist; a backup copy;
    failure notifications.
