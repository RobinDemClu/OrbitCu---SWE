# OrbitCu — Infrastructure Implementation Status

> Last updated: **30 November 2026** (branch `feature/phase13-final-report`, stacked on
> PR #23 (Phase 12), #22, #21, #20, #19, #18, #17, #16, #15, #14 and #13).
> Legend: ✅ exists and verified · 🧪 designed and tested locally, not
> committed · 📝 designed (documented only) · ⛔ blocked / needs a decision
> · ❌ not started.

## 1. Summary

The **application** works and is run by hand. Eight infrastructure parts are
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
  22/22 checks (24/24 since Phase 12), and the `Forbid` scheduling. CI runs it on Kind
  ([KUBERNETES.md](KUBERNETES.md) §7).
* **Phase 8 (daily automation):** `infra/scripts/daily.sh`, `backfill.sh` and
  `lib.sh`, with:
  * independent steps per source, and exit codes and a JSON summary per run;
  * a cross-pod lock with a heartbeat;
  * a guard against empty Sentinel-5P months;
  * an optional failure webhook;
  * documented placeholders for what cannot be automated yet.

  27/27 script tests. **The pipeline ran for real in the container**, with
  real Planetary Computer downloads, incremental re-runs and the guard
  triggered by a real access failure ([OPERATIONS.md](OPERATIONS.md) §2.5).

* **Phase 9 (secrets and security):**
  * a credential inventory and rules;
  * leak tests with real network attempts (no key printed by `firms`,
    `statusmap`, `era5` or rclone);
  * log redaction in the pipeline;
  * gitleaks on the whole Git history, a tracked-credential-file check and
    a workflow-policy check in CI (new job `security`);
  * an image check for baked-in credentials;
  * more `.gitignore` patterns;
  * rotation and incident steps.

  Every control was also tested against a deliberately broken case
  ([SECURITY.md](SECURITY.md)).

* **Phase 10 (validation and backup):**
  * a `backup` / `verify-backup` command in the storage adapter: copy-only
    to a second, independent storage, refusing an empty primary;
  * an opt-in weekly `orbitcu-backup` CronJob and a manual
    `restore-from-backup` Job;
  * `validate_phase10.sh`, the whole validation checklist on a real cluster
    with **real Sentinel-2 downloads inside the pods: 28/28 passed**
    (persistence, no re-download, failure and recovery, logs, nothing deleted,
    loss of the PVC, backup, and loss of both the PVC and the primary storage);
  * recovery runbooks for the loss of a pod, a node, the cluster or the
    storage ([OPERATIONS.md](OPERATIONS.md) §5, [STORAGE.md](STORAGE.md) §11).

  The validation found three bugs, fixed before the final run. **No backup
  exists yet for real**: it needs the second storage (team decision).

Phase 11 organised the documentation: a step-by-step
[deployment.md](deployment.md), an index of the documents
([docs/README.md](README.md)), and a README with one section per topic. The
files the specification lists already existed from the earlier phases, so none
was duplicated.

Phase 12 ran the whole validation list again on the final code
([VALIDATION.md](VALIDATION.md)): every suite passed, from the 76 unit tests
to the 28 checks with real data in Kubernetes. It fixed three problems: the
upload now waits for a running backfill, the weekly backup no longer
overlaps a late upload, and raw satellite files are git-ignored wherever
they are written.

Not done:

* nothing runs every day yet: there is no always-on machine, no cloud storage
  account, and the team's keys are not configured;
* FIRMS, CDS and Sentinel-5P downloads were not exercised for real (no keys,
  or the host was unreachable from the sandbox).

No cloud resource exists, and nothing has been deployed to any cluster or
cloud for real use.

## 2. Existing functionality (verified)

| Item | Status | Evidence |
|---|---|---|
| `orbitcu` CLI: `firms`, `optical`, `s5p`, `s5p-batch`, `era5`, `statusmap`, `sitemap` (new on `developpement`), `image-scores`, `so2-copper` | ✅ | `--help` of every command; [INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md) §4 |
| Unit tests | ✅ 76 passed (58 application + 18 storage) | `pytest` on Python 3.13.18 with all extras, and inside the Docker image (Python 3.12, pinned versions) |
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
| Daily pipeline | `infra/scripts/daily.sh`, `lib.sh` | ✅ | Phase 8. Independent steps, exit codes 0/3/1/75/143, JSON summary per run, cross-pod lock with heartbeat, empty-month guard, placeholders. 27/27 script tests; 22/22 cluster test (dry run in the pod). **Real run in the container**: Sentinel-2 image scores (139 images) ok; Sentinel-5P guard fired on a real access failure. FIRMS/CDS not run (no keys). |
| Backfills | `infra/scripts/backfill.sh`, `infra/kubernetes/backfill-job.yaml` | ✅ | Phase 8. firms / s5p / images ranges; shares the lock and the guard with the daily run; tested with the fake CLI and in dry-run mode in Docker |
| Secret scanning and workflow policy | `.gitleaks.toml`, `.github/scripts/check_workflow_policy.py`, CI job `security` | ✅ (local) | Phase 9. gitleaks: no leak in the history; 3/3 realistic fake secrets detected; policy: 7/7 deliberate violations caught. First CI run on GitHub (PR #20): passed. |
| Log redaction | `infra/scripts/lib.sh` | ✅ | Phase 9. Secret values replaced by `***` in all run output; tested, and the test fails without the filter |
| GitHub secret scanning / push protection | Repository settings | ❌ | Not confirmed as enabled; a repo admin turns it on ([SECURITY.md](SECURITY.md) §4) |
| Failure notification | `ORBITCU_NOTIFY_URL` (Secret) | ✅ (local test only) | Posted to a local receiver in the tests; not tried against a real chat service |
| Durable object storage (Azure Blob) | Azure resources | ⛔ | Needs team approval (uses Azure for Students credit) and an account owner |
| Storage adapter | `infra/storage/` (`check_files.py`, `storage_sync.sh`, `rclone.conf.example`, `azure-lifecycle-policy.json`) | ✅ | Phase 6. End-to-end test against Azurite (Azure Blob emulator): **25/25 checks**, including loss and restore, no duplicates, versions kept, nothing deleted, damaged files never overwrite good copies, and a no-delete SAS. Two mutation tests prove the test catches regressions. 17 unit tests. Runs in CI. |
| Backup tooling | `storage_sync.sh backup` / `verify-backup`, `infra/kubernetes/backup-cronjob.yaml`, `restore-from-backup-job.yaml` | ✅ | Phase 10. Storage test 37/37 (local-disk backup, disaster restore byte-identical); in the cluster, backup CronJob, then loss of PVC + primary restored from the backup ([STORAGE.md](STORAGE.md) §11) |
| Backup / second copy (real) | Second storage | ⛔ | **Not configured**: needs a second storage account or an external drive (team decision) |
| Always-on cluster for unattended runs | VM / k3s or AKS | ⛔ | Needs approval; Kind runs only while a laptop is on |
| Monitoring / alerting | Job status, logs, JSON summaries, optional webhook | ✅ (partly) | No dashboard or metrics; the webhook needs a team chat URL |
| Phase 10 validation | `infra/kubernetes/test/validate_phase10.sh` | ✅ (emulated storage) | **28/28 on k3s with real Sentinel-2 downloads** in the pods; storage = Azure Blob emulator. Remains: the same checks with the real Azure account after deployment ([OPERATIONS.md](OPERATIONS.md) §5) |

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
| G9 | **`s5p-batch` saves an empty month when no orbit file can be opened**, and exits 0. fsspec turns every open error (network, proxy, expired token) into `FileNotFoundError`, which `s5p_batch._with_retry` treats as "404, permanent". A finished month is then never downloaded again. **Seen for real** in Phase 8: 52/52 orbits "missing", an empty 2026-10 file, exit 0. | **Silent, permanent data gaps** after any network or access incident | Guarded on the infrastructure side by `daily.sh`/`backfill.sh` (empty file removed, step `partial`). Application fix, **tested** (the month is no longer saved; 76 tests pass), proposed to the code owners, **not applied**: see the patch below. |
| G10 | `firms._get` catches only `ConnectionError`/`Timeout`; a rarer `requests` error could carry the URL, which contains `FIRMS_MAP_KEY` | A key in a traceback (not observed) | Catch `requests.RequestException` in `_get` (code owners); masked in automated runs by the log redaction ([SECURITY.md](SECURITY.md) S1) |
| G8 | README said 24 tests, the report says 42, the real count is 55 | Confusing | README fixed; the LaTeX report still says 42 |

### Proposed fix for G9 (`src/orbitcu/ingest/s5p_batch.py`, function `ingest_month`)

```diff
     if failed:
         # never cache an incomplete month: it would be skipped on the next run
         raise RuntimeError(f"{month}: {failed}/{len(jobs)} orbits failed; month not saved, rerun to retry")
+    if missing and missing == len(jobs):
+        # fsspec reports every open error (network, proxy, expired token) as FileNotFoundError:
+        # when no orbit at all could be opened, do not cache an empty month as complete
+        raise RuntimeError(f"{month}: none of the {len(jobs)} orbit files could be opened; month not saved, rerun to retry")
     if missing:
         log.warning("%s: %d/%d orbit files listed but missing from storage (404), skipped",
                     month, missing, len(jobs))
```

Tested on 30 November 2026, with the orbit host unreachable: the CLI printed
`SKIPPED 2026-10: RuntimeError: 2026-10: none of the 52 orbit files could be
opened; month not saved, rerun to retry`, no file was written, and the 76
tests passed. A more complete fix would separate real 404s from other errors
(`FileNotFoundError.__cause__`); that is a decision for the Sentinel-5P code
owners.

## 5. Next steps (in order)

1. **Review and merge the stacked infrastructure PRs** (#13 to #23 and the
   Phase 13 report) into `developpement`, in order. The consolidated next
   steps are in [FINAL_REPORT.md](FINAL_REPORT.md) §15.
2. ~~Add `Dockerfile`, `.dockerignore`, `.env.example` and the `.gitignore`
   additions~~ (done, Phase 3). The unmodified `Dockerfile`, with its
   `apt-get` line, is built by CI on every pull request.
3. ~~Add `.github/workflows/ci.yml`; check Python 3.10~~ (done, Phase 4; first
   GitHub run green). **Remaining:** a repo admin turns on branch protection on
   `main`, requiring the CI checks (3 × pytest, Docker, Kubernetes, Security). This matters more now, because every
   push to `main` publishes an image.
4. ~~Add `infra/kubernetes/`, `infra/scripts/daily.sh` and a Kubernetes CI
   job~~ (done, Phase 7), ~~daily automation~~ (done, Phase 8).
   **Remaining:**
   * one real run with the team's FIRMS key, on a laptop:
     `docker run --rm --env-file .env -v "$PWD/work:/work" --entrypoint /usr/bin/tini orbitcu:dev -- /bin/bash /app/infra/scripts/daily.sh`;
   * measure `s5p-batch` memory on the first real runs;
   * set `ORBITCU_NOTIFY_URL` to a team chat webhook;
   * apply the G9 fix (code owners).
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
7. ~~Run the Phase 10 validation~~ (done, 28/28 with an emulated storage).
   **Remaining:** repeat it with the real Azure account, and choose the
   second storage for the backup ([OPERATIONS.md](OPERATIONS.md) §5).
8. Team decision: an always-on host for unattended daily runs.
9. With the code owners: G1–G3, then add `so2-copper` to the daily script.
10. Later: Argo Workflows once several dependent jobs exist;
    a dashboard of the run summaries (`logs/runs/*.json`).
