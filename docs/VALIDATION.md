# OrbitCu — Validation Report (Phase 12)

The final check of the infrastructure, run **before declaring the work
complete**. Every result below was produced by a command in this session,
with its output read. Nothing here claims a cloud deployment: no cloud
resource exists yet ([IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)).

* **Date:** 30 November 2026.
* **Code:** branch `feature/phase12-validation` (all infrastructure phases
  stacked on `developpement`).
* **Where:** the authoring sandbox (Linux, Docker, a single-node **k3s
  v1.37.2** cluster in Docker), plus GitHub Actions on every pull request.
* **Storage in the tests:** the Azure Blob emulator (Azurite 3.38.0), not a
  real Azure account.

## 1. Summary

| # | Check (Phase 12 list) | Result | Where it is shown |
|---|---|---|---|
| 1 | Existing tests | ✅ **76 passed** (58 application, 18 storage-tool) | §2 |
| 2 | Infrastructure tests | ✅ scripts 29/29, image 19/19, storage 37/37, cluster **24/24**, Phase 10 with real data **28/28** | §2 |
| 3 | Build the Docker image | ✅ built from the repository `Dockerfile` (1.2 GB) | §3 |
| 4 | Docker CLI | ✅ all 9 commands answer `-h`; non-root, tini, SIGTERM, read-only root | §3 |
| 5 | Kubernetes YAML | ✅ server-side validation by Kubernetes 1.37; kubeconform in CI | §4 |
| 6 | Kustomize configuration | ✅ production renders 7 objects, test overlay 10 | §4 |
| 7 | Local Kubernetes dry run | ✅ every manifest accepted by a server dry run | §4 |
| 8 | Storage configuration | ✅ upload, restore, verify, backup, disaster restore | §5 |
| 9 | No secrets committed | ✅ gitleaks on the whole history: no leak; no credential file tracked | §6 |
| 10 | Downloaded data excluded from Git | ✅ after one fix (raw satellite formats) | §7 |
| 11 | Jobs do not overlap unintentionally | ✅ after one fix (upload vs. a running backfill; Sunday backup) | §8 |
| 12 | Schedules are correct | ✅ | §8 |
| 13 | Application not broken | ✅ no application file changed; real runs work | §9 |

Phase 12 found **three problems**, all fixed in this PR:

* **Upload versus a running backfill.** The upload did not respect the run
  lock. A manual backfill running at 12:00 UTC could have had its files
  uploaded half-written. The upload now waits for the lock.
* **Sunday backup versus a late upload.** The weekly backup at 14:00 UTC
  could overlap an upload that started late. The backup now starts at
  15:30 UTC.
* **Raw satellite files outside `output/` and `cache/`.** They were not
  ignored by Git, for example after `--out` was pointed at another folder.
  They are now ignored.

## 2. Tests

| Suite | Command | Result |
|---|---|---|
| Application and storage-tool unit tests | `pytest` | **76 passed** |
| Pipeline scripts (`daily.sh`, `backfill.sh`, `lib.sh`), with a fake CLI | `bash infra/scripts/test_scripts.sh` (in the image) | **29/29** |
| Image smoke tests | `bash .github/scripts/docker_smoke_test.sh orbitcu:ci` | **19/19** |
| Storage round trip against the Azure Blob emulator, including backup and disaster restore | `bash infra/storage/test_storage_roundtrip.sh orbitcu:ci` | **37/37** |
| Cluster end-to-end test: real Jobs, test overlay, pipeline in dry-run mode | `bash infra/kubernetes/test/test_cluster.sh` | **24/24** |
| Phase 10 validation, with **real Sentinel-2 downloads inside the pods** | `bash infra/kubernetes/test/validate_phase10.sh` | **28/28** |

The same suites, except the Phase 10 validation, also run in GitHub Actions
on every pull request ([CI_CD.md](CI_CD.md)). The Phase 10 validation is
not in CI: it needs internet access to Planetary Computer and takes about
5–10 minutes.

## 3. Docker image and CLI

* Built from the repository `Dockerfile` with `docker/requirements.lock`.
  The size is 1.2 GB, as documented in [DOCKER.md](DOCKER.md).
  * In the sandbox only, two build inputs came from local copies because of
    its network proxy: the proxy CA, and tini taken from the Docker
    installation instead of apt. The application layers are the same.
  * The unmodified `Dockerfile` is built by CI on every pull request.
* Smoke tests (19/19):
  * the default command prints the help;
  * `firms`, `optical`, `s5p`, `s5p-batch`, `era5`, `statusmap`, `sitemap`,
    `image-scores` and `so2-copper` each answer `-h`;
  * the container runs as UID 10001;
  * the registry is loaded from `/app/data/registry`;
  * a missing `FIRMS_MAP_KEY` gives exit 1;
  * PID 1 is tini, and SIGTERM gives exit 143;
  * it works with a read-only root filesystem, writing only to `/work`;
  * there is no data or secret file in the image and no credential in its
    environment or layer history;
  * pytest passes inside the image.

## 4. Kubernetes manifests and Kustomize

| Check | Result |
|---|---|
| `kubectl kustomize infra/kubernetes` | 7 objects: Namespace, ServiceAccount, NetworkPolicy, ConfigMap, PersistentVolumeClaim, CronJobs `orbitcu-daily` and `orbitcu-upload` |
| `kubectl kustomize infra/kubernetes/test` | 10 objects: the above, plus an Azurite Deployment, its Service and NetworkPolicy |
| Server dry run, in the same order as CI (namespace first, then `kubectl apply -k infra/kubernetes --dry-run=server`) | All objects accepted by the Kubernetes 1.37 API server |
| `backfill-job.yaml`, `restore-from-backup-job.yaml` (`kubectl create --dry-run=server`: they use `generateName`) | Accepted |
| `backup-cronjob.yaml`, `secret.example.yaml` (`kubectl apply --dry-run=server`) | Accepted |
| Pod Security `restricted` | Enforced on the namespace; every OrbitCu pod was admitted in the cluster test |
| kubeconform (JSON-schema check) | Runs in CI. It cannot run in the sandbox, whose network blocks its schema download. |

## 5. Storage configuration

* **Adapter** (`infra/storage/`): upload is copy-only, and replaced files
  are kept in `versions/`. Damaged files are never uploaded. Restore copies
  only missing files. `verify` and `verify-backup` compare checksums.
  37/37 against the emulator.
* **In the cluster:**
  * the PVC `orbitcu-work` holds the working copy;
  * the durable copy is rebuilt onto an empty PVC by the daily run (cluster
    test step 3, Phase 10 step 8);
  * the backup CronJob, and the restore after losing both the PVC and the
    primary storage, passed (Phase 10 steps 9–10).
* **Credentials:** `rclone.conf` comes only from the Secret
  `orbitcu-storage`, and the backup remote only from the Secret
  `orbitcu-backup`. Both are mounted read-only and are not in the image.
* **Not tested:** a real Azure account. It does not exist yet; creating it
  needs team approval ([deployment.md](deployment.md) B2).

## 6. Secrets

| Check | Result |
|---|---|
| gitleaks v8.30.1 on the **whole Git history**, with `.gitleaks.toml` | No leak |
| Tracked files named like credentials (`.env*`, `rclone.conf`, `*.pem`, `*.key`, kubeconfig, ...) | None, apart from the `.env.example` template |
| `.env`, `.env.k8s`, `.env.backup`, `rclone.conf`, `infra/storage/rclone.conf`, `kubeconfig` | All git-ignored |
| Workflow policy (SHA-pinned actions, minimal permissions, no secrets in CI) | OK, 2 workflow files |
| Credentials in the image (environment, layer history, files) | None (smoke test) |

## 7. Downloaded data and Git

* `output/`, `cache/`, `work/` and `logs/` are git-ignored, and also
  excluded from the Docker build context by `.dockerignore`.
* **Fixed in Phase 12.** The CLI writes raw files under its `--out` folder:
  GeoTIFF clips from `optical`, NetCDF from `s5p` and `era5`. With `--out`
  pointing outside `output/`, these were **not** ignored. `.gitignore` now
  also ignores `*.tif`, `*.tiff`, `*.jp2`, `*.nc`, `*.grib`, `*.grib2`,
  `*.h5`, `*.hdf`, `*.SAFE/` and `*.zarr/` everywhere. No tracked file
  matches these rules (`git ls-files -ci --exclude-standard` is empty).
* **No satellite image or downloaded dataset is tracked.** One small
  derived table is committed by the team:
  `data/activity_index/china_extra/extra_daily_flags.parquet` (40 KB, an
  analysis result). It was left as it is.

## 8. Overlaps and schedules

### Timeline (UTC)

| Job | Starts | Latest start (`startingDeadlineSeconds`) | Hard limit (`activeDeadlineSeconds`) | Latest end |
|---|---|---|---|---|
| `orbitcu-daily` | 06:30 every day | 07:30 | 4 h | **11:30** |
| `orbitcu-upload` | 12:00 every day | 13:00 | 2 h (includes waiting for the lock) | **15:00** |
| `orbitcu-backup` (opt-in) | **15:30 Sundays** (was 14:00) | 17:30 | 6 h | 23:30 |
| Backfill / restore Jobs | by hand | – | 24 h / 6 h | – |

All three CronJobs use `concurrencyPolicy: Forbid` and `timeZone: Etc/UTC`.

### What prevents overlaps

| Pair | Protection | Tested |
|---|---|---|
| Two scheduled runs of the same CronJob | `Forbid` | Yes: a missed run started only after the first one ended (KUBERNETES §7) |
| Daily run vs. manual daily, backfill or another backfill | Run lock in `/work` with a heartbeat. The second run exits with code 75 without doing anything. | Yes: cluster test 1b, script tests |
| Daily run vs. upload | The schedule (the daily run ends by 11:30 at the latest) **and** the lock wait below | Yes |
| **Backfill or late run vs. upload** (fixed) | The upload now **waits** while the lock is held with a fresh heartbeat. It gives up after 90 min (exit 75, reason in the log). | Yes: cluster test 2b, new |
| **Upload vs. Sunday backup** (fixed) | The backup moved from 14:00 to 15:30, after the latest possible end of the upload | Server dry run of the new schedule |
| Lock left by a killed pod | Treated as abandoned once its heartbeat is older than 15 min | Yes: script tests |

One limit remains: a backfill started **by hand during** an upload is not
blocked by the upload. Operators should not start a backfill between 12:00
and 15:00 UTC ([OPERATIONS.md](OPERATIONS.md) §3).

### Schedules

* The cluster test reads the CronJobs back from the API server:
  * `orbitcu-daily` is `Forbid 30 6 * * * Etc/UTC`;
  * `orbitcu-upload` is `Forbid 0 12 * * * Etc/UTC`.
* The reasons for the times (after the night's NRT products, before the
  European working day) are in [KUBERNETES.md](KUBERNETES.md) §3.
* The real schedule firing was tested in Phase 7 with a copy of the CronJob
  running every minute.
* The production schedule has **not** run unattended for days: there is no
  always-on machine yet.

## 9. Application functionality

* **No application file was changed** by the infrastructure work.
  `git diff origin/developpement -- src scripts data pyproject.toml` is
  empty. The only change under `tests/` is a new test file for the storage
  tool. No existing test was removed or weakened.
* The CLI ran for real in Kubernetes pods. `image-scores` scored 136 real
  Sentinel-2 images of 2025 and then 2024. It skipped a finished year on
  re-run, and it kept no partial file after a network failure (Phase 10).
* `statusmap --no-download` produced its map inside a pod (cluster test).
* Known application gaps (G1–G10) are unchanged and listed in
  [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) §4. The infrastructure
  works around G9 (empty Sentinel-5P months) without changing the code.

## 10. Not validated (and not claimed)

* **Any cloud deployment.** No Azure account, no AKS and no always-on k3s
  machine exist yet.
* **Real Azure Blob** (emulator only), and a real second storage for the
  backup.
* **FIRMS and CDS (ERA5) downloads in the pipeline.** The project keys are
  not available here. FIRMS was tested only for its failure path.
* **GHCR publishing.** It runs for the first time when the workflow
  reaches `main`. The push path was tested against a local registry.
* **Unattended daily runs over several days**, a multi-node cluster, and
  memory use of `s5p-batch` under real load.

## 11. How to repeat this validation

From the repository root, on a machine with Docker:

```bash
pytest
```

```bash
docker build -t orbitcu:ci -t ghcr.io/robindemclu/orbitcu:dev .
```

```bash
bash .github/scripts/docker_smoke_test.sh orbitcu:ci
```

```bash
bash infra/storage/test_storage_roundtrip.sh orbitcu:ci
```

Then on a Kind cluster ([KUBERNETES.md](KUBERNETES.md) §5):

```bash
bash infra/kubernetes/test/test_cluster.sh
```

```bash
bash infra/kubernetes/test/validate_phase10.sh
```
