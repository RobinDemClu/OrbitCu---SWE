# OrbitCu — Deployment Guide

This is the **one ordered checklist** from an empty machine to OrbitCu
running every day. Each step links to the document with the details, so
nothing is described twice. Read [ARCHITECTURE.md](ARCHITECTURE.md) first for
the overall picture.

> **Status (30 November 2026):**
>
> * **Implemented and tested:** every artefact this guide uses (image, CI,
>   publishing workflow, storage adapter, Kubernetes manifests, daily and
>   backfill scripts, backup). The tests are listed in
>   [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md).
> * **Never done end to end:** the **production deployment** described in
>   Part B. It needs three team decisions that have not been taken: an
>   always-on machine, the Azure storage account, and the data-provider keys
>   in a Secret. Part A, the local trial, works today.

## Part A — Local trial (no key, no cloud account, about 15 minutes)

Use it to see the whole system run on a laptop, before deciding anything.

| # | Step | Command / link |
|---|---|---|
| A1 | Install Docker, `kubectl` ≥ 1.27 and Kind | [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) §2–3 |
| A2 | Build the image | `docker build -t ghcr.io/robindemclu/orbitcu:dev .` |
| A3 | Create a cluster and load the image | `kind create cluster --name orbitcu-test`, then `kind load docker-image ghcr.io/robindemclu/orbitcu:dev --name orbitcu-test` |
| A4 | Run the end-to-end test: real manifests, in-cluster storage emulator, pipeline in dry-run mode | `bash infra/kubernetes/test/test_cluster.sh` ([KUBERNETES.md](KUBERNETES.md) §5) |
| A5 | Optional: the Phase 10 validation with **real** Sentinel-2 downloads (needs internet; about 10 min) | `bash infra/kubernetes/test/validate_phase10.sh` ([OPERATIONS.md](OPERATIONS.md) §5) |
| A6 | Clean up | `kind delete cluster --name orbitcu-test` |

## Part B — Production deployment

### B0. Decisions to take first (team)

| Decision | Options | Where it is discussed |
|---|---|---|
| Where the CronJobs run | A small always-on Linux VM with k3s (Azure for Students credit), or AKS (more cost) | [ARCHITECTURE.md](ARCHITECTURE.md) §3.7 |
| Durable storage | Azure Blob (recommended), or S3-compatible | [STORAGE.md](STORAGE.md) §3 |
| Storage credential | No-delete SAS + `KEEP_VERSIONS=0` + Azure versioning (recommended), or a SAS with delete | [STORAGE.md](STORAGE.md) §9 |
| Backup | A second storage or an external drive. Without one there is **no backup**. | [STORAGE.md](STORAGE.md) §11 |
| Who holds the keys | FIRMS and CDS keys of the project | [SECURITY.md](SECURITY.md) §1 |

### B1. Publish the image (GitHub, free)

1. Merge the infrastructure PRs into `developpement`, then into `main`. Each
   push to `main` publishes `ghcr.io/robindemclu/orbitcu:<commit-sha>` after
   the full CI ([CI_CD.md](CI_CD.md) §4).
2. The owner (`RobinDemClu`) makes the `orbitcu` package **public** once
   (Packages → orbitcu → Package settings → Change visibility), or you create
   a pull secret ([KUBERNETES.md](KUBERNETES.md) §4).
3. A repository admin turns on branch protection for `main`, requiring the
   CI checks, plus secret scanning and push protection ([CI_CD.md](CI_CD.md) §6,
   [SECURITY.md](SECURITY.md) §4).
4. Note the commit SHA of the image you will deploy.

### B2. Create the storage (Azure, uses credit: needs approval)

1. Resource group, StorageV2 account (LRS, TLS 1.2, no public access),
   container `orbitcu`, soft delete, `CanNotDelete` lock:
   [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) §4.
2. Optional: blob versioning (for the recommended no-delete SAS) and the
   lifecycle policy ([STORAGE.md](STORAGE.md) §8–9).
3. Create the container SAS. Write `rclone.conf` from
   `infra/storage/rclone.conf.example` (git-ignored).
4. **Upload the data the team already has** from the laptop that holds it,
   so the cluster does not download history again ([STORAGE.md](STORAGE.md) §6):
   first check the files, then
   `RCLONE_REMOTE=orbitcu-blob:orbitcu LOCAL_DIR=<folder with output/ and cache/> sh infra/storage/storage_sync.sh upload`.

### B3. Prepare the cluster (always-on machine)

On a single Ubuntu VM, install k3s with Secrets encrypted at rest
([SECURITY.md](SECURITY.md) §6):

```bash
curl -sfL https://get.k3s.io | INSTALL_K3S_EXEC="--secrets-encryption" sh -
```

Check that the node is `Ready` (k3s bundles `kubectl`):

```bash
sudo k3s kubectl get nodes
```

On AKS, use the cluster's credentials instead, and see the workload-identity
note in [SECURITY.md](SECURITY.md) §3.

### B4. Secrets and deployment

1. Create the namespace (Pod Security `restricted`):
   `kubectl apply -f infra/kubernetes/base/namespace.yaml`.
2. Create the Secrets from git-ignored files ([SECURITY.md](SECURITY.md) §3):
   * `orbitcu-credentials` from `.env.k8s`: `FIRMS_MAP_KEY`, `CDSAPI_KEY`,
     and optionally `ORBITCU_NOTIFY_URL`;
   * `orbitcu-storage` from `rclone.conf`.
3. Adjust `infra/kubernetes/base/configmap.yaml` if needed:
   * `KEEP_VERSIONS` must match the storage credential;
   * remove `firms` from `ORBITCU_STEPS` if there is no FIRMS key yet
     ([OPERATIONS.md](OPERATIONS.md) §2.4).
4. Set the image (from `infra/kubernetes/`), then commit the change:
   `kustomize edit set image ghcr.io/robindemclu/orbitcu=ghcr.io/robindemclu/orbitcu:<commit-sha>`.
5. Check, then apply ([KUBERNETES.md](KUBERNETES.md) §4):
   `kubectl apply -k infra/kubernetes --dry-run=server`, then
   `kubectl apply -k infra/kubernetes`.

### B5. First run and checks

1. Start the first run now, instead of waiting for 06:30 UTC:
   `kubectl -n orbitcu create job --from=cronjob/orbitcu-daily first-run`.
2. Follow it: `kubectl -n orbitcu logs -f job/first-run -c pipeline`. The log
   ends with a summary table: every step should be `ok`
   ([OPERATIONS.md](OPERATIONS.md) §2.2).
3. Upload now: `kubectl -n orbitcu create job --from=cronjob/orbitcu-upload first-upload`.
4. Check that the data is in the storage: `sh infra/storage/storage_sync.sh size`
   from a laptop with the same `rclone.conf`.
5. Historical backfills, if a source has no history yet: [OPERATIONS.md](OPERATIONS.md) §4.

### B6. Backup and notification (recommended)

* Backup: create the Secret `orbitcu-backup` and apply
  `infra/kubernetes/backup-cronjob.yaml` ([STORAGE.md](STORAGE.md) §11). Then
  run it once by hand and check that `verify-backup` reports OK.
* Failure notification: put a team chat webhook in `ORBITCU_NOTIFY_URL`
  ([OPERATIONS.md](OPERATIONS.md) §2.2).

### B7. After the first days

| Check | How |
|---|---|
| The daily runs succeed | `kubectl -n orbitcu get jobs` (or the webhook) |
| Nothing is downloaded twice | The second day's log is short; `logs/runs/*.json` show the step durations |
| The storage only grows | `storage_sync.sh size`; the `history/upload-*.json` records |
| Memory of `s5p-batch` | `kubectl top pod` during a run; adjust the limits ([KUBERNETES.md](KUBERNETES.md) §3) |
| Phase 10 checklist with the real account | [OPERATIONS.md](OPERATIONS.md) §5 |
| SAS expiry date written down | Team decision log |

## Upgrades, rollback, removal

* Upgrade or rollback: change the image SHA, then `kubectl apply -k`
  ([KUBERNETES.md](KUBERNETES.md) §6).
* Stop the schedule without deleting anything: suspend the CronJobs
  ([OPERATIONS.md](OPERATIONS.md) §3).
* Remove the deployment: `kubectl delete -k infra/kubernetes`. This deletes
  the namespace, the PVC and the Secrets. The durable copy and the backup are
  not touched.

## When something goes wrong

[OPERATIONS.md](OPERATIONS.md) §6 (recovery runbooks) and §7
(troubleshooting), [STORAGE.md](STORAGE.md) §11 (storage and backup
recovery), [DOCKER.md](DOCKER.md) §8 (image problems).
