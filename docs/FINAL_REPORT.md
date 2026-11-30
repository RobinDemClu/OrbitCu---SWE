# OrbitCu — Infrastructure Final Report (Phase 13)

This report closes the infrastructure work, Phases 1 to 13. It summarises
what was built and how it was tested, and what the team still has to do. It
does not repeat the details: each section links to the document that holds
them.

> **Status (30 November 2026)**
>
> * **Implemented and tested:**
>   * the container image;
>   * CI and the image-publishing workflow;
>   * the durable-storage adapter, with backup;
>   * the Kubernetes manifests;
>   * the daily and backfill automation;
>   * the security controls.
>
>   Tests ran locally, on a k3s cluster (with real Sentinel-2 downloads inside
>   the pods) and in GitHub Actions.
> * **Not deployed:** no cloud resource exists, no image is published yet,
>   and no daily run happens without a person. Three team decisions are
>   needed (§13).
> * **The application was not changed.** `src/`, `scripts/`, `data/` and
>   `pyproject.toml` are identical to `developpement`.

Pull requests, one per phase, stacked in this order. Each one is based on
`developpement`; none is merged.

| Phase | Pull request |
|---|---|
| 2 | Design documents: RobinDemClu/OrbitCu---SWE#13 |
| 3 | Docker: RobinDemClu/OrbitCu---SWE#14 |
| 4 | CI: RobinDemClu/OrbitCu---SWE#15 |
| 5 | GHCR publishing: RobinDemClu/OrbitCu---SWE#16 |
| 6 | Persistent storage: RobinDemClu/OrbitCu---SWE#17 |
| 7 | Kubernetes: RobinDemClu/OrbitCu---SWE#18 |
| 8 | Daily automation: RobinDemClu/OrbitCu---SWE#19 |
| 9 | Secrets and security: RobinDemClu/OrbitCu---SWE#20 |
| 10 | Storage validation and backup: RobinDemClu/OrbitCu---SWE#21 |
| 11 | Project organisation: RobinDemClu/OrbitCu---SWE#22 |
| 12 | Validation: RobinDemClu/OrbitCu---SWE#23 |
| 13 | This report |

Phase 1 (the audit) is [INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md),
delivered with the Phase 2 PR.

## 1. Architecture implemented

```
GitHub: pull request ──► CI: pytest 3.10/3.12/3.14 · Docker build + smoke tests ·
                         storage test · Kind cluster test · gitleaks + workflow policy
        push to main / tag vX.Y.Z ──► CI again ──► GHCR ghcr.io/robindemclu/orbitcu:<sha>

Kubernetes (k3s on one always-on VM, or Kind for tests), namespace orbitcu, Pod Security "restricted"
  06:30 UTC  CronJob orbitcu-daily   restore missing files from storage ─► daily.sh
                                     (FIRMS status map · Sentinel-5P · weekly image scores)
  12:00 UTC  CronJob orbitcu-upload  wait for the run lock ─► check files ─► copy-only upload
  Sun 15:30  CronJob orbitcu-backup  (opt-in) durable copy ─► second storage, then verify
  by hand    Jobs: backfill, restore-from-backup
  PVC /work  = working copy        Azure Blob container orbitcu = durable copy
```

Main decisions ([ARCHITECTURE.md](ARCHITECTURE.md)):

* **The existing `orbitcu` CLI runs unchanged** inside one image.
* **A Kubernetes CronJob, not Argo.** The daily steps are independent and
  incremental, so one Job is enough.
* **Durable data in object storage, copied with rclone.** It is not mounted:
  rclone works the same on a laptop, on Kind and in the cloud, checks MD5
  checksums, and needs no privileged node components.
* **Free or student-credit resources only.**

## 2. Files created

| Area | Files |
|---|---|
| Container | `Dockerfile`, `.dockerignore`, `docker/requirements.lock`, `.env.example` |
| GitHub Actions | `.github/workflows/ci.yml`, `.github/workflows/docker-publish.yml`, `.github/dependabot.yml`, `.gitleaks.toml` |
| CI helper scripts | `.github/scripts/docker_smoke_test.sh`, `pytest_summary.py`, `check_release_version.py`, `check_workflow_policy.py` |
| Kubernetes, base | `infra/kubernetes/base/`: `kustomization.yaml`, `namespace.yaml`, `serviceaccount.yaml`, `networkpolicy.yaml`, `configmap.yaml`, `storage.yaml` (PVC), `cronjob-daily.yaml`, `cronjob-upload.yaml` |
| Kubernetes, entry point and optional parts | `infra/kubernetes/kustomization.yaml`, `backfill-job.yaml`, `backup-cronjob.yaml`, `restore-from-backup-job.yaml`, `secret.example.yaml` |
| Kubernetes, tests | `infra/kubernetes/test/`: `kustomization.yaml`, `azurite.yaml`, `test_cluster.sh`, `validate_phase10.sh` |
| Daily automation | `infra/scripts/`: `daily.sh`, `backfill.sh`, `lib.sh`, `test_scripts.sh` |
| Storage adapter | `infra/storage/`: `check_files.py`, `storage_sync.sh`, `rclone.conf.example`, `azure-lifecycle-policy.json`, `test_storage_roundtrip.sh` |
| Tests | `tests/test_storage_check.py` (18 tests of the file checker) |
| Documentation | `docs/`: `README.md` (index), `INFRASTRUCTURE_AUDIT.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_STATUS.md`, `ENVIRONMENT_SETUP.md`, `DOCKER.md`, `CI_CD.md`, `KUBERNETES.md`, `STORAGE.md`, `OPERATIONS.md`, `SECURITY.md`, `deployment.md`, `VALIDATION.md`, `FINAL_REPORT.md` |

## 3. Files modified

| File | Change |
|---|---|
| `README.md` | New "Infrastructure" part with the 11 sections asked for (architecture, Docker, CI, image, Kubernetes, scheduling, storage, secrets, local tests, deployment, troubleshooting), the new layout, and the test count (76) |
| `.gitignore` | Lines added only, none removed: local secret files (`.env.*`, `rclone.conf`, keys, kubeconfig), `/work/`, `/logs/`, unfinished writes, and raw satellite formats anywhere (`*.tif`, `*.nc`, `*.grib`, ...) |

No application file, test, dataset or existing document was changed or
deleted. Across all phases the diff has **1 deleted line**: a line of the
README replaced by a new version.

## 4. Docker commands

```bash
cp .env.example .env
```

Then put your own keys in `.env`. It is git-ignored; never commit it.

```bash
docker build -t orbitcu:dev .
```

```bash
docker run --rm orbitcu:dev --help
```

```bash
docker run --rm --env-file .env -v "$PWD/work:/work" orbitcu:dev statusmap --months 3
```

Run the whole daily pipeline once on a laptop:

```bash
docker run --rm --env-file .env -v "$PWD/work:/work" --entrypoint /usr/bin/tini orbitcu:dev -- /bin/bash /app/infra/scripts/daily.sh
```

The image is based on `python:3.12-slim-bookworm` with pinned dependencies,
and is about 1.2 GB. It runs as UID 10001 with tini as PID 1, and contains
no data and no keys. Results go to `work/output/` and downloads to
`work/cache/`. Details and troubleshooting: [DOCKER.md](DOCKER.md).

## 5. GitHub Actions workflows

**`ci.yml`** runs on every pull request and on every push to `developpement`
or `main`. It uses no secrets and only `contents: read`, and every action is
pinned to a full commit SHA. Its jobs:

| Job | What it checks |
|---|---|
| `pytest` (Python 3.10, 3.12, 3.14) | The 76 tests, with a summary in the run page |
| Docker build and smoke tests | The image builds; 19 smoke tests; pytest inside the image; the pipeline-script tests; the storage test against the Azure Blob emulator, backup included |
| Kubernetes manifests and cluster test | kubeconform; a server dry run of every manifest; the real cluster test on Kind (24 checks) |
| Secret scanning and workflow policy | gitleaks on the whole history; no credential file tracked; workflow rules (pinned actions, minimal permissions) |

**`docker-publish.yml`** runs on a push to `main`, a release tag `vX.Y.Z`,
or by hand. It first runs the full CI, then builds the image and pushes it
to GHCR with the built-in `GITHUB_TOKEN`; `packages: write` is given to the
publish job only. Finally it pulls the image back by digest to check it. On
a pull request it only does a dry run, with no push.

The latest CI run of each PR, #15 to #23, passed. Details: [CI_CD.md](CI_CD.md).

### Container image location

| Tag | Meaning |
|---|---|
| `ghcr.io/robindemclu/orbitcu:<full-commit-sha>` | Immutable; deploy with this tag |
| `:X.Y.Z` and `:X.Y` | Release tags |
| `:main` | The latest build of `main` |

There is no `latest` tag. **No image is published yet**: the first push
happens when the workflow reaches `main`.

## 6. Kubernetes deployment commands

The full ordered checklist is [deployment.md](deployment.md). The commands
below assume a k3s machine and a `rclone.conf`; the Secret details are in
[SECURITY.md](SECURITY.md) §3.

1. Create the namespace (Pod Security `restricted`):

   ```bash
   kubectl apply -f infra/kubernetes/base/namespace.yaml
   ```

2. Create the Secrets from git-ignored files:

   ```bash
   kubectl -n orbitcu create secret generic orbitcu-credentials --from-env-file=.env.k8s
   ```

   ```bash
   kubectl -n orbitcu create secret generic orbitcu-storage --from-file=rclone.conf
   ```

3. Pin the image, from inside `infra/kubernetes/`:

   ```bash
   kustomize edit set image ghcr.io/robindemclu/orbitcu=ghcr.io/robindemclu/orbitcu:<commit-sha>
   ```

4. Check the manifests against the cluster, then apply them:

   ```bash
   kubectl apply -k infra/kubernetes --dry-run=server
   ```

   ```bash
   kubectl apply -k infra/kubernetes
   ```

5. Start the first run now, then follow it:

   ```bash
   kubectl -n orbitcu create job --from=cronjob/orbitcu-daily first-run
   ```

   ```bash
   kubectl -n orbitcu logs -f job/first-run -c pipeline
   ```

Optional parts:

* Weekly backup, after creating the Secret `orbitcu-backup`:

  ```bash
  kubectl apply -f infra/kubernetes/backup-cronjob.yaml
  ```

* Backfill, after editing its arguments:

  ```bash
  kubectl create -f infra/kubernetes/backfill-job.yaml
  ```

Local test without keys, on Kind:

```bash
bash infra/kubernetes/test/test_cluster.sh
```

Details: [KUBERNETES.md](KUBERNETES.md).

## 7. Daily scheduling configuration

| CronJob | Schedule (`Etc/UTC`) | Overlap control | Retries and limits |
|---|---|---|---|
| `orbitcu-daily` | `30 6 * * *` | `Forbid`, plus the run lock in `/work` | 3 attempts; start within 1 h; 4 h limit, so it ends by 11:30 at the latest |
| `orbitcu-upload` | `0 12 * * *` | `Forbid`; waits while a run holds the lock | 4 attempts; start within 1 h; 2 h limit, so it ends by 15:00 at the latest |
| `orbitcu-backup` (opt-in) | `30 15 * * 0` (Sundays) | `Forbid`; runs after the upload's latest end | 3 attempts; 6 h limit |

How the daily run behaves:

* `daily.sh` runs three independent steps:
  * the FIRMS status map;
  * Sentinel-5P `s5p-batch`, for the previous and current month;
  * `image-scores`, weekly on Mondays.
* Every step is incremental, so a re-run only fills gaps.
* Exit codes: 0 ok, 3 partial, 1 failed, 75 locked, 143 stopped.
* Each run writes a JSON summary in `logs/runs/`.
* An optional webhook reports failures.
* Logs are redacted, so key values never appear.
* A guard removes empty Sentinel-5P months (application gap G9).

The settings are in the ConfigMap `orbitcu-config`. Historical backfills run
with `backfill.sh`. Details: [OPERATIONS.md](OPERATIONS.md) §1–4.

## 8. Persistent storage design

| Copy | Where | Role |
|---|---|---|
| Working copy | PVC `orbitcu-work` mounted at `/work` | What the CLI reads and writes. It can be lost: the daily run refills it from the durable copy first. |
| **Durable copy** | Azure Blob container `orbitcu`, laid out as `<dataset>/current/`, `versions/<time>/` and `history/` | The source of truth |
| Second copy (backup) | Another storage account, provider, or an external drive | Protects against losing the account |

Guarantees, all tested:

* uploads are **copy-only** and never delete;
* a replaced file is kept in `versions/`;
* damaged files (truncated Parquet, invalid HTML or JSON) are never
  uploaded over good ones;
* restore copies only missing files;
* `verify` compares checksums;
* the object count must never go down;
* the backup refuses to run from an empty or unreachable primary.

Satellite data is **never** in Git or in the image. Details:
[STORAGE.md](STORAGE.md).

## 9. Credentials and how to configure them

| Credential | Needed for | Laptop | Kubernetes |
|---|---|---|---|
| `FIRMS_MAP_KEY` | `firms`, `statusmap` (NASA FIRMS) | `.env` | Secret `orbitcu-credentials` |
| `CDSAPI_KEY` | `era5` (Copernicus CDS) | `.env` | Secret `orbitcu-credentials` |
| Storage SAS URL, in `rclone.conf` | Upload, restore | `rclone.conf` (git-ignored) | Secret `orbitcu-storage` |
| Backup-storage credential | Weekly backup | `rclone.conf` | Secret `orbitcu-backup` (`RCLONE_CONFIG_BACKUP_*`) |
| `ORBITCU_NOTIFY_URL` (optional) | Failure messages to a team chat | – | Secret `orbitcu-credentials` |
| GHCR pull token | Only if the package stays private | – | Secret `ghcr-pull` |

Rules:

* Credentials are given at run time only. They never go in Git, the image,
  build arguments, the ConfigMap, CI or logs.
* CI needs no credential: only the built-in `GITHUB_TOKEN`.
* Use a SAS limited to the `orbitcu` container, with an expiry date and
  preferably without delete permission.
* k3s is installed with `--secrets-encryption`.

Rotation and incident steps: [SECURITY.md](SECURITY.md).

## 10. Local test results

Run in the authoring sandbox on 30 November 2026
([VALIDATION.md](VALIDATION.md) §2–3):

| Suite | Result |
|---|---|
| pytest (application and storage tool) | **76 passed** |
| Pipeline-script tests (`test_scripts.sh`) | **29/29** |
| Image smoke tests | **19/19** |
| Storage round trip against Azurite: upload, restore, versions, no deletion, damaged files, no-delete SAS, backup, disaster restore | **37/37** |
| gitleaks on the whole Git history | No leak |
| Links and `orbitcu` options quoted in the docs | 0 problems |
| Real runs in the container: Sentinel-2 image scores; the Sentinel-5P guard on a real access failure | OK |

## 11. Kubernetes validation results

The cluster was k3s v1.37.2 (Kubernetes 1.37). CI repeats the cluster test
on Kind ([VALIDATION.md](VALIDATION.md), [KUBERNETES.md](KUBERNETES.md) §7).

| Check | Result |
|---|---|
| Kustomize render | Production: 7 objects. Test overlay: 10 objects. |
| Server dry run of every manifest | Accepted |
| Pod Security `restricted` | Enforced; a privileged pod is refused |
| `test_cluster.sh` (24 checks) | **24/24** |
| `Forbid` scheduling, with a CronJob firing every minute | Never two Jobs at once |
| **Phase 10 validation with real Sentinel-2 downloads in the pods** (`validate_phase10.sh`) | **28/28** |

What `test_cluster.sh` covers:

* the first run on an empty PVC;
* the run lock across pods;
* upload with a damaged file;
* the upload waiting for the lock;
* loss of the PVC and restore;
* a failure visible as a `Failed` Job.

What the Phase 10 validation covered:

* 136 real images were downloaded and stored;
* the data survived pod deletion;
* a second run downloaded nothing again;
* a network failure gave a `Failed` Job, and recovery then succeeded;
* the logs were accessible;
* nothing was deleted;
* after loss of the PVC, the data was restored without downloading it again;
* the backup ran;
* after loss of both the PVC and the primary storage, the data was restored
  from the backup.

## 12. Known limitations

**Not tested:**

* Any cloud environment: Azure Blob, AKS or a cloud VM. All storage tests
  used the Azurite emulator.
* FIRMS and CDS downloads in the pipeline, because there were no keys.
* The first GHCR publication.
* Unattended runs over several days.
* A multi-node cluster.
* Memory use of `s5p-batch` under real load.

**Design limits:**

* The PVC is `ReadWriteOnce`, so all pods must run on one node. That is the
  case on single-node k3s.
* A backfill started *during* an upload is not blocked by it. Start
  backfills outside 12:00–15:00 UTC.
* Kind runs only while the laptop is on.
* The backup exists only once the second storage is chosen.

**Application gaps** ([IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)
§4). The infrastructure works around them without changing the code:

* G1: `so2-copper` cannot run daily, because no command produces
  `output/era5_ts/`.
* G2: some commands exit 0 on a partial failure.
* G3: some Parquet writes are not atomic.
* G4: some commands overwrite their files instead of adding to them.
* G9: empty Sentinel-5P months are saved after a network error. It is
  guarded in the scripts, and a 4-line fix was tested but **not applied**
  (code owners).
* G10: a rare error path could show the FIRMS key. Logs are redacted, and a
  fix is proposed.

## 13. Cloud resources still to create by hand

**None was created.** Each one needs team approval, because it uses Azure for
Students credit or account ownership.

| Resource | Why | How |
|---|---|---|
| Azure Storage account (StorageV2, LRS, TLS 1.2, no public access), container `orbitcu`, soft delete and a `CanNotDelete` lock; optionally blob versioning and the lifecycle policy | The durable copy | [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) §4, [STORAGE.md](STORAGE.md) §9 |
| A container SAS for rclone, with an expiry date | The storage credential | [SECURITY.md](SECURITY.md) §3 |
| One small always-on Linux VM with k3s (`--secrets-encryption`), or AKS | Unattended daily runs | [deployment.md](deployment.md) B3 |
| A second storage (another account or provider, or an external drive) | The backup | [STORAGE.md](STORAGE.md) §11 |
| GHCR package visibility set to public, or a pull token | The cluster can pull the image | [CI_CD.md](CI_CD.md) §4 |
| Repository settings: branch protection on `main` with the CI checks required; secret scanning and push protection | Protect the publishing path | [CI_CD.md](CI_CD.md) §6, [SECURITY.md](SECURITY.md) §4 |
| Optional: a team-chat webhook | Failure messages | [OPERATIONS.md](OPERATIONS.md) §2.2 |

## 14. Cost considerations

The project has no budget; the target is \$0 or the student credit. **No
price is given here on purpose.** Prices change by region, and the data
volume has not been measured yet. Measure it first with `check_files.py` or
`du -sh output cache`, then use the Azure pricing calculator.

| Item | Cost | Cost drivers and ways to keep it low |
|---|---|---|
| GitHub Actions, GHCR | \$0 for a public repository and a public package | – |
| Kind on a laptop | \$0 | Runs only while the laptop is on |
| Azure Blob | Paid from the student credit | **Drivers:** GB stored per month; write and list operations, which a daily upload of unchanged files keeps low (it only lists); egress, paid only when restoring outside Azure. **Savings:** the lifecycle policy moves old data to the Cool tier; versions are kept, so storage only grows. |
| Always-on VM with k3s | Paid from the student credit while it lasts | The main recurring cost. One small VM is enough. Size it after measuring `s5p-batch` memory. AKS adds the cost of its nodes. |
| Second storage | Low, or \$0 with an external drive | – |

Risk: the student credit and subscription expire. When they do, the durable
copy goes with them, which is why the backup must sit outside the same
subscription.

## 15. Next steps for the project team

In order. Each step names who decides or acts.

1. **Review and merge** the stacked PRs into `developpement`, in order
   (#13 → #23, then this one). **Team.**
2. **A repository admin** turns on branch protection on `main`, requiring
   the CI checks: the 3 `pytest` jobs, Docker, Kubernetes and Security. They
   also turn on secret scanning and push protection.
3. **Merge `developpement` into `main`.** This publishes the first image
   `ghcr.io/robindemclu/orbitcu:<sha>`. Check the "Publish image" run, then
   the owner makes the package public. Optionally tag `v0.1.0`.
4. **Decide and create the Azure Storage account** (§13). Then:
   * measure the data volume on the laptop that has the most data;
   * write `rclone.conf` with a container SAS;
   * upload the existing data once:
     `RCLONE_REMOTE=orbitcu-blob:orbitcu LOCAL_DIR=<folder> sh infra/storage/storage_sync.sh upload`.
5. **Do one real run on a laptop with the team's FIRMS and CDS keys**, using
   the `docker run ... daily.sh` command in §4. Check the summary table.
6. **Decide the always-on host.** Install k3s, then follow
   [deployment.md](deployment.md) B4–B5: Secrets, image SHA, `apply -k`,
   first run, first upload.
7. **Choose the second storage** and enable the backup CronJob. Run it once
   by hand and check that `verify-backup` reports OK.
8. **Repeat the Phase 10 checks with the real account**
   ([OPERATIONS.md](OPERATIONS.md) §5). Watch the first days
   ([deployment.md](deployment.md) B7): runs succeed, nothing is downloaded
   twice, the storage only grows, and `s5p-batch` memory is acceptable.
9. **Set `ORBITCU_NOTIFY_URL`** to a team chat webhook.
10. **With the code owners:**
    * apply the G9 fix;
    * then G2 and G3 (exit codes, atomic writes);
    * then G1, so that `so2-copper` can join the daily run.
11. **Later:** a dashboard of `logs/runs/*.json`. Argo Workflows only once
    several dependent jobs exist.
