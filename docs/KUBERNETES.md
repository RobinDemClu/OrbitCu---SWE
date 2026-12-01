# OrbitCu — Kubernetes

> **Status (30 November 2026, Phase 7): implemented and tested on a real
> cluster.** The manifests are in [`infra/kubernetes/`](../infra/kubernetes/)
> and the daily pipeline script in [`infra/scripts/daily.sh`](../infra/scripts/daily.sh).
> They were validated as follows:
>
> * server-side dry run against the Kubernetes **1.37** API;
> * an end-to-end test with real Jobs on a k3s v1.37.2 cluster, in a namespace
>   that enforces Pod Security `restricted` (24/24 checks since Phase 12, §7);
> * a scheduling test of `concurrencyPolicy: Forbid`.
>
> CI runs the same test on a Kind cluster for every pull request.
>
> **Not done:** a deployment for real use. That needs an always-on machine,
> the Azure storage account and real keys (team decisions, see
> [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)). The pipeline has only
> run in **dry-run mode** on the cluster, because the cluster pods could not
> reach the data providers. The same pipeline ran **for real in the
> container** (Planetary Computer downloads) in Phase 8
> ([OPERATIONS.md](OPERATIONS.md) §2.5).

## 1. Layout

```
infra/
  kubernetes/
    kustomization.yaml        production entry point: base/ + image tags
    base/
      kustomization.yaml      the resources below, namespace orbitcu
      namespace.yaml          namespace orbitcu, Pod Security "restricted" enforced
      serviceaccount.yaml     orbitcu-runner, no API token mounted
      networkpolicy.yaml      deny all ingress (the jobs only make outbound calls)
      configmap.yaml          orbitcu-config: pipeline and storage settings (no secrets)
      storage.yaml            PVC orbitcu-work (working copy of /work)
      cronjob-daily.yaml      orbitcu-daily  06:30 UTC: tools, restore, pipeline
      cronjob-upload.yaml     orbitcu-upload 12:00 UTC: check, upload
    backfill-job.yaml         manual one-off Job running backfill.sh (never scheduled, not in the kustomization)
    secret.example.yaml       placeholders only (not in the kustomization)
    backup-cronjob.yaml       OPTIONAL weekly backup to a second storage (Phase 10, not in the kustomization)
    restore-from-backup-job.yaml  MANUAL disaster recovery from the backup (Phase 10, not in the kustomization)
    test/
      kustomization.yaml      TEST overlay (namespace orbitcu-test): base + Azurite + dry run + local image
      azurite.yaml            in-cluster Azure Blob emulator (tests only)
      test_cluster.sh         end-to-end test on a real cluster (namespace orbitcu-test)
      validate_phase10.sh     Phase 10 validation with REAL satellite data, backup and disaster recovery
  scripts/
    daily.sh                  the pipeline: incremental orbitcu CLI commands, sequential
  storage/                    durable-storage adapter (docs/STORAGE.md)
```

Plain YAML and Kustomize, which is built into `kubectl`. There is no Helm
chart: one application, two schedules and one test overlay do not justify
one. The `base/` + overlay split is required by Kustomize, which refuses an
overlay placed inside the folder it builds on ("cycle detected").

## 2. Design decisions

**One sequential daily job, not one job per source.** All steps write into
the same `/work` tree and the CLI has no locking. `so2-copper` also depends
on other steps (audit §9). A single job is the simplest safe choice, and it is
cheap to retry because every command skips finished work. Argo Workflows is
the upgrade path once there are several dependent CLI steps
([ARCHITECTURE.md](ARCHITECTURE.md) §3.4).

**Storage in two jobs.** The application image has no rclone, and a Job has
no "after the main container" hook. So:

| CronJob | Containers, in order | Why |
|---|---|---|
| `orbitcu-daily` (06:30 UTC) | `tools` (OrbitCu image: copies `storage_sync.sh` into a shared `emptyDir`), then `restore` (rclone image: puts back files missing on the PVC; a no-op when it is intact), then `pipeline` (OrbitCu image: `daily.sh`) | Restoring first makes the job self-healing after a lost volume. Downloads are never repeated, because the CLI skips files on disk. |
| `orbitcu-upload` (12:00 UTC) | `check` (OrbitCu image: `check_files.py`, exclude list + inventory; copies the adapter), then `upload` (rclone image: `storage_sync.sh upload`, `/work` mounted **read-only**) | Runs after the daily job's worst-case end (06:30 + 1 h start delay + 4 h deadline = 11:30). It also runs when the pipeline failed, so finished months are still saved. Damaged files never overwrite good copies. |

The adapter is copied from the image, rather than mounted from a ConfigMap,
so the script always matches the image version, and because Kustomize cannot
read files outside its folder.

## 3. Settings explained

| Setting | Value | Why |
|---|---|---|
| `schedule` / `timeZone` | `30 6 * * *` and `0 12 * * *`, `Etc/UTC` | After the night's NRT products are published, before the European working day. All OrbitCu timestamps are UTC. |
| `concurrencyPolicy` | `Forbid` | No two runs at once (the CLI has no locking). **Tested** (§7). |
| `startingDeadlineSeconds` | 3600 | A run that cannot start within 1 h (cluster down, laptop asleep) is skipped, so it cannot run into the upload. |
| `backoffLimit` | 2 (daily), 3 (upload, backfill) | Transient API errors are common; retries are cheap (incremental) |
| `activeDeadlineSeconds` | 4 h, 2 h, 24 h | Stops hung downloads. `image-scores` on a full year can take hours: use the backfill Job for that. |
| `restartPolicy` | `Never` | A failed attempt keeps its pod and logs; the Job starts a new pod |
| `ttlSecondsAfterFinished` | 14 days | Job objects and their `kubectl logs` stay available for two weeks. Older logs are in durable storage (`work/current/logs/`). |
| `successfulJobsHistoryLimit` / `failedJobsHistoryLimit` | 7 / 7 | One week of history in `kubectl get jobs` |
| Requests / limits | See the files | Pipeline: request 1 Gi, limit 4 Gi. Measured in Phase 8 on real downloads: `image-scores` and `optical` peak at **about 220 MB**, so the limit is generous for them. `s5p-batch` (worker **processes** with a 96 MB HDF5 cache each; memory grows with `ORBITCU_S5P_WORKERS`) is **not measured**: check it on the first real runs (`kubectl top pod` needs metrics-server). |
| Pod security | UID/GID 10001, `runAsNonRoot`, no privilege escalation, all capabilities dropped, read-only root filesystem, `RuntimeDefault` seccomp, no service-account token | Least privilege. The namespace **enforces** Pod Security `restricted`, so Kubernetes rejects any pod that breaks these rules (tested: a privileged pod is refused). |
| `NetworkPolicy deny-all-ingress` | All pods | Nothing listens. Egress stays open, because the data providers and storage are on the internet. The policy only works if the cluster's network plugin enforces NetworkPolicies. k3s does (it was used in the tests); for Kind or AKS, check the network plugin. |
| PVC `orbitcu-work` | 20 Gi, `ReadWriteOnce`, default StorageClass | A working copy only. Size it with `check_files.py`'s total. |
| `terminationGracePeriodSeconds` | 120 | tini forwards SIGTERM; the CLI stops cleanly (exit 143) |

ConfigMap `orbitcu-config` (all strings):

| Key | Default | Read by |
|---|---|---|
| `ORBITCU_*` (steps, sites, sensors, workers, image-score schedule, lock, notification, dry run) | see [OPERATIONS.md](OPERATIONS.md) §2.4 | `daily.sh`, `backfill.sh` |
| `RCLONE_CONFIG`, `RCLONE_REMOTE`, `DATASET`, `LOCAL_DIR` | `/config/rclone.conf`, `orbitcu-blob:orbitcu`, `work`, `/work` | `storage_sync.sh` |
| `KEEP_VERSIONS` | `0` | `storage_sync.sh`: `0` for a SAS without delete permission plus Azure blob versioning; `1` otherwise ([STORAGE.md](STORAGE.md) §9) |
| `DRY_RUN` | `0` | `storage_sync.sh` (storage dry run; separate from `ORBITCU_DRY_RUN`) |

Secrets (never in Git; created by hand, see [SECURITY.md](SECURITY.md)):
`orbitcu-credentials` (`FIRMS_MAP_KEY`, `CDSAPI_KEY`, optionally
`ORBITCU_NOTIFY_URL`) and `orbitcu-storage` (key `rclone.conf`).

## 4. Deploy

Prerequisites: a cluster (Kind for testing, or k3s / AKS for unattended
runs), `kubectl` ≥ 1.27, the image published by CI (`ghcr.io/robindemclu/orbitcu:<commit-sha>`,
[CI_CD.md](CI_CD.md) §4), and the storage container created
([STORAGE.md](STORAGE.md) §9).

1. Create the namespace (the Secrets must exist before the first run):

```bash
kubectl apply -f infra/kubernetes/base/namespace.yaml
```

2. Create the Secrets from git-ignored local files:

```bash
kubectl -n orbitcu create secret generic orbitcu-credentials --from-env-file=.env.k8s
```

```bash
kubectl -n orbitcu create secret generic orbitcu-storage --from-file=rclone.conf=./rclone.conf
```

3. Choose the image (an immutable commit SHA). Run this from
   `infra/kubernetes/`; it edits `kustomization.yaml`, which you then commit:

```bash
kustomize edit set image ghcr.io/robindemclu/orbitcu=ghcr.io/robindemclu/orbitcu:<commit-sha>
```

If `kustomize` is not installed, edit `newTag` in
`infra/kubernetes/kustomization.yaml` by hand.

4. Check, then apply:

```bash
kubectl apply -k infra/kubernetes --dry-run=server
```

```bash
kubectl apply -k infra/kubernetes
```

5. Run once now instead of waiting for 06:30 UTC, and follow the logs:

```bash
kubectl -n orbitcu create job --from=cronjob/orbitcu-daily orbitcu-daily-first
```

```bash
kubectl -n orbitcu logs -f job/orbitcu-daily-first -c pipeline
```

More operations (status, pause, upload now, backfill, troubleshooting):
[OPERATIONS.md](OPERATIONS.md).

### Private image

Only needed if the GHCR package is not public: create a pull secret with a
token that has only `read:packages`:

```bash
kubectl -n orbitcu create secret docker-registry ghcr-pull --docker-server=ghcr.io --docker-username=<github-user> --docker-password=<token-with-read-packages>
```

Then add it to `base/serviceaccount.yaml`:

```yaml
imagePullSecrets:
  - name: ghcr-pull
```

### Multi-node clusters

The PVC is `ReadWriteOnce`, so the daily, upload and backfill pods must run
on the same node. That is always true on Kind and on single-node k3s. On a
multi-node cluster, use a `ReadWriteMany` StorageClass, or pin the pods to
one node with `nodeSelector`.

## 5. Local test cluster with Kind

```bash
kind create cluster --name orbitcu-test
```

```bash
docker build -t ghcr.io/robindemclu/orbitcu:dev .
```

```bash
kind load docker-image ghcr.io/robindemclu/orbitcu:dev --name orbitcu-test
```

```bash
bash infra/kubernetes/test/test_cluster.sh
```

The test deploys the **test overlay** in its own namespace, **`orbitcu-test`**:
the production base, plus Azurite as in-cluster storage, plus the pipeline in
dry-run mode, plus the local `dev` image. It never touches the namespace
`orbitcu`, so a real deployment on the same cluster is safe. This was tested:
a marker object in `orbitcu` survived two consecutive test runs. It uses
throw-away secrets, removes a leftover test namespace at the start, and
deletes it at the end (`KEEP_NAMESPACE=1` keeps it). No real key and no cloud account are needed.
Delete the cluster afterwards with `kind delete cluster --name orbitcu-test`.
Deleting a Kind cluster deletes its PVCs: that is why durable storage is
outside the cluster.

## 6. Upgrades and rollback

* **Upgrade:** set the new commit SHA (step 3), commit, then
  `kubectl apply -k infra/kubernetes`. The next scheduled run uses it; running
  Jobs keep the old image.
* **Rollback:** set the previous SHA and apply again. Images are never
  overwritten (immutable SHA tags), and data is not tied to an image version.
* **Remove the deployment:** `kubectl delete -k infra/kubernetes` deletes the
  whole namespace, because the namespace is part of the kustomization. That
  includes the **PVC and the Secrets** (keep `.env.k8s` and `rclone.conf` to
  recreate them). The durable copy stays in object storage, and a new
  deployment restores it. To stop the schedule without deleting anything,
  suspend the CronJobs instead ([OPERATIONS.md](OPERATIONS.md) §3).

## 7. Validation (30 November 2026)

Environment: authoring sandbox, **k3s v1.37.2+k3s1** in Docker (Kubernetes
API 1.37). Two settings were specific to that sandbox (kubelet
`fail-cgroupv1=false`, containerd `restrict_oom_score_adj`) and images were
imported into the cluster because it had no registry access; none of this
is part of the manifests. CI runs the same test on Kind (§8).

| Check | Result |
|---|---|
| `kubectl kustomize` on the production kustomization and on the test overlay | OK: 7 objects (production); production + Deployment, Service, NetworkPolicy (test). Images: `ghcr.io/robindemclu/orbitcu:<tag>` ×3, `rclone/rclone:1.76.0` ×2 |
| `kubectl apply -k infra/kubernetes --dry-run=server` (Kubernetes API 1.37) | All 7 objects accepted |
| `backfill-job.yaml` and `secret.example.yaml`, server dry run | Accepted |
| Pod Security `restricted` enforced | A privileged pod is **refused** in the namespace; all OrbitCu pods and the test Azurite are admitted |
| kubeconform schema check | **Not run in the sandbox** (GHCR blocked); runs in CI |
| **End-to-end test** (`test_cluster.sh`) | **24/24 checks passed** (20 in Phase 7, 2 in Phase 8, 2 in Phase 12) |
| – deployment | Test overlay applied in `orbitcu-test`, Pod Security label checked; Azurite running as non-root; both CronJobs: `Forbid`, the right schedule, `Etc/UTC` |
| – 1. first daily run on empty storage and an empty PVC | Job `Complete` (tools → restore → pipeline); `kubectl logs` shows the dry-run commands; the pod runs as UID 10001 |
| – 1. summary (Phase 8) | `logs/last-daily.json` on the PVC: status `ok`; steps `firms`, `s5p` and `images` present, each `ok` or `skipped` (the list depends on the date: `firms-refresh` on days 1–5 of a month, image scores on Mondays); 3 documented placeholders |
| – 1b. lock across pods (Phase 8) | A lock with a fresh heartbeat, created by another pod: the daily Job **does not start the pipeline** (exit 75, `Failed`, "ANOTHER RUN IS ACTIVE" in its log) |
| – 2. upload | With a status map, a good Parquet and a truncated Parquet on the PVC: Job `Complete`; the check step flags the truncated file; the upload copies the rest |
| – 2b. upload and the run lock (Phase 12) | A lock with a fresh heartbeat held by another pod: the upload Job **waits** ("WAITING" in its `check` log, still running after 45 s); once the lock is released it completes |
| – 3. loss of the PVC | CronJobs, Jobs and **PVC deleted**, manifests applied again, daily run on the new empty PVC: Job `Complete`, **all good files restored**, the damaged file not (it was never stored) |
| – 4. failure visibility | Wrong storage key: Job **`Failed`** in `kubectl get jobs`; the cause is in the `restore` container's log |
| **Scheduling with `Forbid`** (a copy of the CronJob every minute, with a job lasting 150 s) | Job of 03:33 ran 150 s; the 03:34 trigger was **skipped**; the missed 03:35 run started only **after** the first ended. **Never two active jobs.** |
| Two consecutive test runs, with a marker object in the production namespace `orbitcu` | 20/20 both times (Phase 7); the marker is untouched; `orbitcu-test` is removed at the end |
| Problems found and fixed while testing | (0) The first test version used the production namespace and deleted it at the end: running it on a real cluster would have erased the deployment → separate namespace `orbitcu-test`; a second run started while the namespace was still terminating → wait for the deletion. (1) Kustomize "cycle detected" → `base/` + overlay layout. (2) Restore with a missing storage container failed with a vague rclone error → clear message; an existing empty container restores nothing and succeeds (both now in the storage test). (3) Azurite behind a service DNS name needs `--disableProductStyleUrl` (test overlay only). (4) Phase 10: Azurite refuses server-side copies (a replaced file kept in `versions/`) when addressed by its DNS name (`CannotVerifyCopySource`) → the tests put the Service IP in the endpoint (test only; real Azure is unaffected). |
| **Phase 10 validation with real data** (`validate_phase10.sh`) | **28/28 checks passed**: real Sentinel-2 downloads inside the pods, persistence, no re-download, a network failure and its recovery, logs, nothing deleted, loss of the PVC, the backup CronJob, and the loss of both the PVC and the primary storage restored from the backup ([OPERATIONS.md](OPERATIONS.md) §5) |

**Not tested:**

* AKS or any cloud cluster.
* Multi-node scheduling.
* Resource limits under real load.
* SIGTERM on a running pod. It was tested with Docker ([DOCKER.md](DOCKER.md)
  §6); in Kubernetes the same tini entrypoint is used.

## 8. CI

The `kubernetes` job of [`ci.yml`](../.github/workflows/ci.yml) runs on every
pull request and push, and before every image publish:

1. Installs Kind v0.33.0 and kubeconform v0.8.0 (pinned, with SHA-256
   verified against the published checksums).
2. Renders both kustomizations and validates them, with `backfill-job.yaml`
   and `secret.example.yaml`, using `kubeconform -strict`. Checks the syntax
   of the shell scripts.
3. Builds the image and loads it into a fresh Kind cluster.
4. Runs a server-side dry run of the production manifests.
5. Runs `test_cluster.sh`, and prints pods, events and logs on failure.
