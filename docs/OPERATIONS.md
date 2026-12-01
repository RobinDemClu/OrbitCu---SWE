# OrbitCu — Operations: Daily Run, Backfills, Validation, Troubleshooting, Recovery

> **Status (30 November 2026, Phase 8):** the daily automation is
> implemented and tested.
>
> * **Code:** [`infra/scripts/daily.sh`](../infra/scripts/daily.sh),
>   [`backfill.sh`](../infra/scripts/backfill.sh) and
>   [`lib.sh`](../infra/scripts/lib.sh), run by the CronJobs in
>   [`infra/kubernetes/`](../infra/kubernetes/).
> * **Real downloads:** the daily pipeline **ran in the container against the
>   real Microsoft Planetary Computer API** (Sentinel-2/Landsat clips and image
>   scores). See §2.4 for the results.
> * **Not exercised for real:** NASA FIRMS and Copernicus CDS (they need the
>   team's keys), and Sentinel-5P downloads (its file host was not reachable
>   from the authoring sandbox). That last case turned into a useful test of
>   the failure path, which revealed and guarded a real data-loss bug (§2.3).
> * **Not deployed:** nothing runs every day yet, because that needs an
>   always-on cluster, the storage account and the keys
>   ([IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md)).

## 1. Daily schedule

| Time (UTC) | Object | What |
|---|---|---|
| 06:30 | CronJob `orbitcu-daily` | Restore missing files from durable storage, then `daily.sh` (4 h limit, up to 3 attempts) |
| 12:00 | CronJob `orbitcu-upload` | `check_files.py`, then `storage_sync.sh upload` (copy-only, keeps replaced files) |
| On demand | Job from `backfill-job.yaml` → `backfill.sh` | Historical backfill, never scheduled |

All times are UTC (`timeZone: Etc/UTC`), the same time base as every
timestamp in the data (`acquired_at`, `available_at`). In Central Europe,
06:30 UTC is 07:30 in winter and 08:30 in summer.

## 2. The daily pipeline

### 2.1 What a run does

`daily.sh` runs **only existing `orbitcu` CLI commands**, one after the
other, because they share `/work` and the CLI has no locking. Each source is
an **independent step**: when one fails (an expired key, a provider outage),
the others still run and their data is still saved. Every command is
incremental, because the CLI skips finished months and years already on
disk, so a retry or a re-run is cheap.

| Step | Command (defaults) | When | Downloads only |
|---|---|---|---|
| `firms-refresh` | `statusmap --start <previous month> --end <previous month> --refresh ...` | Days 1–5 of the month | The previous month again (it is never refreshed once cached otherwise) |
| `firms` | `statusmap --start <current − 11> --end <current> --firms-dir cache/firms_hist --out output/status_map.html --json output/status_map.json` | Every run | Months not on disk, plus the current month |
| `s5p` | `s5p-batch --start <previous month> --end <current month> --out output` | Every run | Months not finished (until 5 days after their end) |
| `images` | `image-scores --start-year <year> --end-year <year> --sensors sentinel2 landsat --out output/image_scores` (previous year too in January) | Mondays (`weekly`), or `daily` / `never` | The current year (each call rescores the whole year) |

Documented placeholders: every run prints, and records in its summary, what
is **not automated yet**:

* `so2-copper`: needs `output/era5_ts/`, which no CLI command produces (gap G1).
* `era5`: never refreshes a downloaded month (audit R6).
* Fusion, activity index, copper estimate, trading: no CLI command yet.

Nothing pretends to run them.

### 2.2 Results, exit codes and where to look

| Exit code | Run status | Meaning | Kubernetes |
|---|---|---|---|
| 0 | `ok` | Every step succeeded | Job `Complete` |
| 3 | `partial` | A command finished but reported gaps (`SKIPPED`, `RETRY LATER`, `could not be downloaded`, `orbits failed`), or the empty-month guard fired. The next run fills them in. | Job `Failed` → retried (`backoffLimit: 2`) |
| 1 | `failed` | A step failed (command error, or a missing key for a step that should run) | Job `Failed` → retried |
| 75 | `locked` | Another run (daily or backfill) is writing `/work`; nothing was started | Job `Failed` → retried later |
| 143 | `interrupted` | SIGTERM (pod deleted, deadline reached); the current command was stopped cleanly | Job `Failed` |

Each run leaves three traces:

1. **The Kubernetes Job status**: `kubectl -n orbitcu get jobs`.
2. **The log**: `kubectl logs job/<name> -c pipeline` for 14 days, and
   `logs/daily-<UTC time>.log` in `/work`, uploaded to durable storage.
3. **A machine-readable summary**: `logs/runs/daily-<UTC time>.json` and
   `logs/last-daily.json`. It holds the status, exit code, one entry per step
   (status, exit code, seconds, reason, exact command) and the list of steps
   that are not automated. It is uploaded with the data, so the history of
   every run is kept.

The log ends with a summary table, for example (real run, 30 November 2026):

```
[daily] ---- summary of run 20261130T044104Z ----
[daily]   s5p      partial         22s  every orbit file was unreachable for month(s) 2026-10 2026-11; the empty month file(s) were removed so the next run retries them
[daily]   images   ok              29s
[daily] result: partial (exit code 3)
```

**Optional notification.** Add `ORBITCU_NOTIFY_URL` (a chat webhook URL; it
usually contains a token, so it goes in the Secret `orbitcu-credentials`, not
in the ConfigMap). Each failed, partial, locked or interrupted run then
posts `{"text": "OrbitCu daily run <id>: failed (exit 1). firms=ok s5p=failed ..."}`.
Set `ORBITCU_NOTIFY_ON=always` to also be told about successful runs. A
notification that cannot be sent prints a warning and never changes the
result. This was tested against a local receiver only, not against a real
chat service.

### 2.3 Safety mechanisms

* **One writer at a time.** `concurrencyPolicy: Forbid` prevents overlapping
  *scheduled* runs. In addition, `daily.sh` and `backfill.sh` take a **lock
  in `/work`** (`.orbitcu.lock/`). It covers manual Jobs and backfills,
  across pods (tested on the cluster).
  * The owner refreshes a heartbeat every 60 s. A lock without a heartbeat
    for 15 min (`ORBITCU_LOCK_STALE_S`), for example after a killed pod, is
    taken over.
  * A backfill that has been running for 22 h but is alive is respected.
  * The lock is never uploaded or restored.
  * The **upload** waits while a run holds the lock (fresh heartbeat), so a
    file is never uploaded half-written; it gives up after 90 min (exit 75).
    The weekly backup starts at 15:30 UTC on Sundays, after the latest
    possible end of that day's upload (Phase 12,
    [VALIDATION.md](VALIDATION.md) §8).
* **Empty Sentinel-5P months (data-loss bug found in Phase 8).**
  1. fsspec reports *every* error when opening a file (network, proxy, expired
     token) as `FileNotFoundError`.
  2. `s5p_batch` treats that as "404, permanently missing".
  3. When the orbit host cannot be reached, `s5p-batch` therefore **saves an
     empty month and exits 0**. Once the month is finished, it would never
     be downloaded again. This was observed for real: 52/52 orbits
     "missing", an empty 2026-10 file, exit 0.

  `daily.sh` and `backfill.sh` guard against it. When *all* orbits of a
  month were reported missing and the file written by this run has 0 rows,
  they delete that file, so the next run retries it, and mark the step
  `partial`. Partial misses, such as 3/52, can be real archive gaps and are
  kept. The proper fix belongs in the application; a 4-line patch, tested,
  is given in [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) (gap G9).
* **No overwrite of good data by bad data.** Damaged files are excluded from
  the upload ([STORAGE.md](STORAGE.md)). Uploads never delete, and they keep
  replaced files.
* **SIGTERM** stops the running command (tini as PID 1). The interrupted step
  is recorded, the summary is written and the lock is released.
* **Secrets never reach the logs.** All output of a run passes through a
  filter that replaces the values of `FIRMS_MAP_KEY`, `CDSAPI_KEY`,
  `ORBITCU_NOTIFY_URL` and `PC_SDK_SUBSCRIPTION_KEY` with `***` (Phase 9,
  [SECURITY.md](SECURITY.md) §4).

### 2.4 Settings (ConfigMap `orbitcu-config`)

| Key | Default | Effect |
|---|---|---|
| `ORBITCU_STEPS` | `firms s5p images map` | Steps of the daily run. Drop `firms` if no FIRMS key exists yet, instead of failing every day. |
| `ORBITCU_RESULTS_DIR` | `results` | Folder (under `/work`) read by the `map` step (`orbitcu sitemap`): the result files of the project data folder (`activity_index/`, `production/`, `image_scores/`, `so2/`, `trading/`). The step is skipped while `results/activity_index/` is absent. Output: `output/carte_statut_fonderies.html`. |
| `ORBITCU_SITES` | empty (all 29) | Site ids for `s5p-batch` and `image-scores` (`statusmap` has no `--sites` option) |
| `ORBITCU_STATUSMAP_MONTHS` | `12` | Window of the status map |
| `ORBITCU_RUN_IMAGE_SCORES` | `weekly` | `daily`, `weekly` (Mondays) or `never` |
| `ORBITCU_IMAGE_SCORES_SENSORS` | `sentinel2 landsat` | Sensors scored |
| `ORBITCU_FIRMS_WORKERS` / `ORBITCU_S5P_WORKERS` / `ORBITCU_IMAGE_SCORES_WORKERS` | `4` / `4` / `8` | Parallel requests (FIRMS quota: 5000 per 10 min per key) |
| `ORBITCU_LOCK_STALE_S` | `900` | Seconds without a heartbeat after which a lock is abandoned |
| `ORBITCU_NOTIFY_ON` | `failure` | `failure` or `always` (with `ORBITCU_NOTIFY_URL` in the Secret) |
| `ORBITCU_DRY_RUN` | `0` | `1`: print the commands, run none |
| `ORBITCU_TODAY` | (not set) | **Tests only**: pretend today is `YYYY-MM-DD` |

### 2.5 Test results

**Script tests** ([`infra/scripts/test_scripts.sh`](../infra/scripts/test_scripts.sh),
with a fake `orbitcu`, inside the image, also in CI): **31/31** (27 in Phase 8, plus 2 for log redaction in Phase 9, plus 2 for the results map step). They cover:

* the dates: 2 December (refresh of November, image scores not due), 4
  January 2027 (image scores 2026–2027), 30 November;
* `ORBITCU_SITES`;
* a missing FIRMS key (the other steps still run, exit 1);
* partial failures with exit code 0 (status map, `SKIPPED`), giving exit 3;
* a crashing step;
* the empty-month guard (all missing: removed; 3/52: kept);
* the lock (active, alive 22-hour backfill, abandoned, heartbeat);
* SIGTERM (exit 143, lock released);
* the webhook (posted on failure, silent on success, unreachable webhook
  ignored);
* `backfill.sh` (argument checks, ranges, map not overwritten, lock shared
  with daily).

**Cluster test** ([KUBERNETES.md](KUBERNETES.md) §7): **22/22** at the time (24/24 since Phase 12), with the
pipeline in dry-run mode inside the real CronJob pod. It includes the summary
JSON on the PVC, and a lock held by another pod stopping the daily Job
(exit 75, reason in its log).

**Real runs** (authoring sandbox, OrbitCu image, real Microsoft Planetary
Computer API, Glogów smelter, 30 November 2026):

| Run | Result |
|---|---|
| `optical --sensor sentinel2 --sites PL-GLOGOW --start 2026-11-01 --end 2026-11-29` | 17 scenes, 17 GeoTIFF clips and the manifest in 25 s; 0 errors. Every row has `available_at` ≥ `acquired_at`, from the provider timestamp (`pit_basis = provider_timestamp:s2:generation_time`). |
| Same command again | 4 s, **0 of 17 clips downloaded again** (incremental) |
| `check_files.py --deep` on these files | 18 files, 3.1 MB, all valid. **About 0.17 MB per clip**: the first real volume measure. |
| `daily.sh` with `ORBITCU_STEPS="s5p images"`, `ORBITCU_SITES=PL-GLOGOW`, image scores daily, Sentinel-2 | Exit 3, `partial` in 52 s. **images ok**: 139 Sentinel-2 images of 2026 scored (90 hot, 54 clear, 0 failed) in 27 s. **s5p partial**: the orbit file host was blocked by the sandbox, and the guard removed the two empty months (2026-10, 2026-11). |
| `image-scores` Landsat 2026 / `optical` Landsat 2 months | 31 images in 12 s / 6 scenes in 5 s; **peak memory about 220 MB / 200 MB** |

Estimates from these numbers, **not measured at full scale**: one weekly
image-score run for 29 sites × 2 sensors (about 170 images per site and year)
is about 5,000 images, which is roughly 15–30 minutes at the measured rate,
well inside the 4 h deadline. Memory of `s5p-batch` (worker processes with a
96 MB HDF5 cache each) is **not measured**: watch it on the first real runs.

## 3. Routine operations

| Task | Command |
|---|---|
| Status of schedules and runs | `kubectl -n orbitcu get cronjobs,jobs,pods` |
| Result of the last run, per step | `kubectl -n orbitcu logs job/<job-name> -c pipeline \| tail -8` (summary table), or `logs/last-daily.json` |
| Full log of a run | `kubectl -n orbitcu logs job/<job-name> -c pipeline` |
| Logs of the restore step | `kubectl -n orbitcu logs job/<job-name> -c restore` |
| Why a pod failed | `kubectl -n orbitcu describe pod <pod>` |
| Run the pipeline now | `kubectl -n orbitcu create job --from=cronjob/orbitcu-daily manual-$(date +%s)` (the lock protects against an overlap) |
| Upload now | `kubectl -n orbitcu create job --from=cronjob/orbitcu-upload upload-$(date +%s)` |
| Pause / resume the schedule | `kubectl -n orbitcu patch cronjob orbitcu-daily -p '{"spec":{"suspend":true}}'` (`false` to resume) |
| Run only some steps (for example, no FIRMS key yet) | Set `ORBITCU_STEPS: "s5p images"` in `base/configmap.yaml`, then `kubectl apply -k infra/kubernetes` |
| Old logs and run summaries (after the Job TTL) | `rclone ls orbitcu-blob:orbitcu/work/current/logs/` |
| Disk use on the PVC | Debug pod (below) |
| Deploy a new image | [CI_CD.md](CI_CD.md) §8 |

Debug pod that mounts the PVC and prints its usage. Run it only when no Job
is running, because the PVC is `ReadWriteOnce`. Change the `command` to
`["ls","-R","/work/cache"]` to list files.

```bash
kubectl -n orbitcu run pvc-debug --rm -it --restart=Never --image=busybox:1.36 --overrides='{"spec":{"securityContext":{"runAsUser":10001},"volumes":[{"name":"w","persistentVolumeClaim":{"claimName":"orbitcu-work"}}],"containers":[{"name":"pvc-debug","image":"busybox:1.36","command":["du","-sh","/work/output","/work/cache"],"volumeMounts":[{"name":"w","mountPath":"/work"}]}]}}'
```

**Monitoring routine:** turn on `ORBITCU_NOTIFY_URL` with a team chat
webhook, so that failures are reported without anyone looking. Without it,
one team member checks `kubectl -n orbitcu get jobs` every morning; a Job
`Failed` three times in a row is worth a look at its summary table.

## 4. Historical backfills

Backfills are **separate from the daily run**, which only looks at the last
months. They run through [`backfill.sh`](../infra/scripts/backfill.sh), with
the same lock, step report, summary JSON (`logs/runs/backfill-*.json`) and
empty-month guard.

**When to start one:** not between 12:00 and 15:00 UTC, while the upload may
run. The upload waits for a backfill that is already running, but a
backfill started *during* an upload is not blocked by it
([VALIDATION.md](VALIDATION.md) §8).


| Source | Arguments | Runs |
|---|---|---|
| VIIRS (FIRMS) | `firms 2019-01 2026-10` | `statusmap --start 2019-01 --end 2026-10 --firms-dir cache/firms_hist --out /tmp/backfill_status_map.html` (the daily status map is not overwritten) |
| Sentinel-5P | `s5p 2022-01 2026-10` | `s5p-batch --start 2022-01 --end 2026-10 --out output` |
| Image scores | `images 2018 2025` | `image-scores --start-year 2018 --end-year 2025 --out output/image_scores` |

`ORBITCU_SITES` and `ORBITCU_IMAGE_SCORES_SENSORS` restrict a backfill to a
few sites or one sensor.

1. Edit the image tag and `args` in `infra/kubernetes/backfill-job.yaml`.
2. Create the Job:

   ```bash
   kubectl -n orbitcu create -f infra/kubernetes/backfill-job.yaml
   ```

3. Follow it: `kubectl -n orbitcu logs -f job/<orbitcu-backfill-xxxxx>`.
4. When it ends, upload:
   `kubectl -n orbitcu create job --from=cronjob/orbitcu-upload upload-after-backfill`.

You do not need to suspend the daily CronJob any more: whichever run starts
second exits with code 75 and is retried later. A backfill that is still
running at 06:30 makes that day's daily run fail with "ANOTHER RUN IS ACTIVE";
the next day's run catches up. All three sources are **resumable**. After a
failure or a deadline, create the Job again and finished months or years
are skipped.

On a laptop, the same backfill runs with Docker:

```bash
docker run --rm --env-file .env -v "$PWD/work:/work" --entrypoint /usr/bin/tini orbitcu:dev -- /bin/bash /app/infra/scripts/backfill.sh s5p 2022-01 2026-10
```

## 5. Validation (Phase 10)

### 5.1 How it was run

[`infra/kubernetes/test/validate_phase10.sh`](../infra/kubernetes/test/validate_phase10.sh)
runs the whole checklist on a real cluster, with **real satellite downloads**:

* the production manifests through the test overlay (namespace
  `orbitcu-test`, Pod Security `restricted`);
* a real backfill Job of the Sentinel-2 image scores of one smelter
  (`PL-GLOGOW`, 2025, then 2024) from Microsoft Planetary Computer, which
  needs no key;
* the Azure Blob emulator (Azurite 3.38.0) as the durable storage, and a
  second Azurite as the backup storage.

```bash
bash infra/kubernetes/test/validate_phase10.sh          # about 10 minutes, needs internet
```

Options: `SITE`, `YEAR`, `KEEP_NAMESPACE=1`, and `PROXY_URL` /
`PROXY_CA_FILE` behind an HTTPS proxy.

### 5.2 Results (30 November 2026, k3s v1.37.2): 28/28 checks passed

| # | Test | What was done | Result |
|---|---|---|---|
| 1 | Download a small data set | Backfill Job, image scores of PL-GLOGOW for 2025 | ✅ 136 real Sentinel-2 images scored (88 hot, 39 clear, 0 failed); the Parquet file is on the PVC |
| 2 | It is in persistent storage | Upload CronJob run as a Job | ✅ the file is in the durable copy |
| 3 | Restart / delete the pod | Every pod and Job of the namespace deleted | ✅ |
| 4 | The data still exists | Same file, same row count, same modification time on the PVC | ✅ |
| 5 | Re-run the download | The same backfill again | ✅ finished in about 7 s, 2025 not scored again |
| 6 | Duplicates avoided | The modification time of the file did not change | ✅ |
| 7 | Simulated job failure | Backfill of 2024 with the network cut (unreachable proxy) | ✅ Job `Failed` after its retries; the cause (`APIError`) is in the log; no partial 2024 file kept |
| 8 | Retry and recovery | The same Job with the network back | ✅ `Complete`; 2024 downloaded |
| 9 | Logs accessible | `kubectl logs`, and the run summary in the storage | ✅ summary table in the log; `logs/last-backfill.json` in the durable copy |
| 10 | Historical data never deleted | Object count of the storage after each upload | ✅ 0 → 8 → 15, never down |
| 11 | Loss of the volume (pod / node) | PVC deleted, manifests re-applied, daily Job on the new empty PVC | ✅ restore step brought back the 2025 and 2024 files; 2025 was **not** downloaded again |
| 12 | Backup to a second storage | `orbitcu-backup` CronJob run as a Job | ✅ `backup` + `verify-backup`: 20 objects in the backup, 20 in the primary |
| 13 | Loss of the cluster storage **and** of the primary storage | Primary container purged, PVC deleted, `restore-from-backup-job.yaml` | ✅ data back on the PVC from the backup; the normal upload rebuilt a new primary; nothing downloaded again |

The cluster test ([KUBERNETES.md](KUBERNETES.md) §7, 22/22) and the storage
test ([STORAGE.md](STORAGE.md) §10, 37/37) passed in the same session.

Problems the validation found, and fixed before the result above:

* the backup remote was named `orbitcu-backup`, which rclone cannot read from
  environment variables (no `-` allowed): renamed `backup`;
* the backup asked the backup storage to copy straight from the primary
  account: the data now goes through the pod ([STORAGE.md](STORAGE.md) §11.1);
* the emulator refuses server-side copies when it is addressed by its DNS
  name: the tests use the Service IP. This is a test-only limit; real Azure
  is not affected.

### 5.3 What it does not prove

* **Real Azure and real keys.** The storage was the emulator. FIRMS and CDS
  were not run (no keys). Re-run tests 1–13 by hand with the real account
  after deployment ([deployment.md](deployment.md) B7).
* **A real node failure.** The cluster has one node; the loss of a node was
  simulated by deleting the volume, which is what a single-node k3s loses.
* **The schedule itself.** Runs were started by hand from the CronJobs; the
  `Forbid` scheduling was tested separately ([KUBERNETES.md](KUBERNETES.md) §7).
* **Two manual Jobs at once.** `concurrencyPolicy` applies only to scheduled
  runs. Two manual Jobs are kept apart by the run lock (the second exits with
  code 75), tested in the cluster test.

### 5.4 Recovery after losing a pod, a node or the cluster

| Lost | What happens | What to do |
|---|---|---|
| A pod | The Job retries it (up to 3 attempts); the PVC is untouched | Nothing. If the Job is `Failed`, read its log and start it again (§3) |
| The node or its disk (single node: the PVC) | The next daily run restores the missing files from the durable copy before running | Re-apply the manifests (`kubectl apply -k infra/kubernetes`) and start the daily Job (§6) |
| The whole cluster | Same as above, on a new machine | Install k3s, re-create the Secrets, apply, start the daily Job ([deployment.md](deployment.md) B3–B5) |
| The durable copy | The backup holds the data | [STORAGE.md](STORAGE.md) §11.2: restore from the backup, then upload to a new primary |

## 6. Recovery runbooks

**Job failed.** Read the logs (§3). If the cause was transient (quota,
network, provider outage), do nothing: the next daily run fills the gaps. If
it was the configuration (key, Secret, image), fix it and start a manual Job.

**Pod stuck in `Pending`.** `kubectl describe pod`. Usual causes: the PVC is
not bound (no default storage class), or the cluster lacks the CPU or memory
for the requests.

**`ImagePullBackOff`.** Wrong tag, or the GHCR package is private. Check the
tag in `kustomization.yaml` and the package visibility, or add a pull secret
([KUBERNETES.md](KUBERNETES.md), §5.4).

**Node or PVC lost.** Run `kubectl apply -k infra/kubernetes` (this recreates
the PVC), then start a manual daily Job. The `restore` init container copies
everything back from Blob. The first run after the loss is slow (a full
download from Blob).

**Whole cluster lost.**

1. Create a new cluster.
2. Create the namespace.
3. Recreate the two Secrets from your local files.
4. Run `kubectl apply -k infra/kubernetes`.
5. Start a manual daily Job.

No data is lost if the upload ran. At most one day of downloads (since the
last upload) has to be fetched again, and the CLI does that automatically.

**Corrupt Parquet file** (error reading a cache file). Delete only that file
on the PVC. The next run downloads it again. If the corrupt version was
already uploaded, restore the previous blob version (portal → blob →
Versions).

**Blob deleted by mistake.** Undelete it within the 30-day soft-delete window
(portal, or `az storage blob undelete`). After that window, the data is gone:
**there is no second backup yet**.

## 7. Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `FileNotFoundError: .../data/registry/smelter_sites.csv` | Package installed non-editable (`REPO_ROOT` points into site-packages) | `pip install -e .` from the checkout; in Docker use the documented Dockerfile |
| `ModuleNotFoundError: No module named 'scipy'` when running `pytest` | Only `.[dev]` installed | `pip install -e ".[dev,era5,s5p,emissions]"` |
| `ImportError: libexpat.so.1` in a slim container | Missing system library for the rasterio wheel | `apt-get install libexpat1` (in the documented Dockerfile) |
| `RuntimeError: FIRMS_MAP_KEY is not set` | Key missing in the shell, `.env` or Secret | Set it ([SECURITY.md](SECURITY.md)) |
| `KeyError: 'CDSAPI_KEY'` | Same, for ERA5 | Set `CDSAPI_KEY` and accept the ERA5 licence |
| FIRMS answers "Invalid MAP_KEY" or "Exceeding allowed transaction limit" | 5000 transactions per 10 minutes exceeded | The client already pauses and retries; lower `--workers`; never run two FIRMS jobs with the same key |
| `SKIPPED 2026-10: ...` from `s5p-batch` | Catalogue or network error, or failed orbits | Rerun; the month is retried. The daily script fails the Job (exit 3) so this is noticed |
| `RETRY LATER <site> <sensor> <year>` | More than 20 % of image fetches failed | Rerun later; the year is not saved until it succeeds |
| `N site-months could not be downloaded` | FIRMS quota or network | Run the same command again |
| Job killed at exactly 4 h | `activeDeadlineSeconds` | Usually `image-scores`: run it as a backfill Job or raise the deadline |
| `OOMKilled` | Memory limit too low (`s5p-batch` worker processes) | Lower `ORBITCU_S5P_WORKERS` or raise the limit |
| `statusmap --open` does nothing in a container | No browser in a container | Open `output/status_map.html` on the host |
| Permission denied on `/work` with `docker run -v` (Linux) | Container UID 10001 | `chown 10001:10001 work` or `--user "$(id -u):$(id -g)"` |
| Job `Failed`, log ends with `result: partial (exit code 3)` | A command reported gaps but finished (FIRMS quota, a provider outage, unfinished orbits) | Nothing to do: the Job retries, and the next daily run fills the gaps. Look at the summary table for the step and reason. |
| `step s5p: GUARD removed empty month file(s) ...` | No orbit file of that month could be opened (network, proxy, expired provider token); `s5p-batch` saved an empty month | Already handled: the file was removed and the next run retries. If it repeats every day, check the network access to the Sentinel-5P file host. The application fix is gap G9. |
| `ANOTHER RUN IS ACTIVE on this data`, exit 75 | A backfill or a manual run holds `/work` | Wait for it; the Job retries. If no run is active (a node was lost), the lock is taken over automatically 15 min after its last heartbeat. |
| `step firms: failed (FIRMS_MAP_KEY is not set ...)` | Key missing in the Secret | Add it ([SECURITY.md](SECURITY.md)), or remove `firms` from `ORBITCU_STEPS` until you have one |
| `Zombie processes will not be re-parented to Tini` | The container was started with `docker run --init`; the image already has tini as PID 1 | Harmless, but drop `--init` |
| CronJob never fires on Kind | Laptop asleep or Docker stopped; with `startingDeadlineSeconds: 3600` late runs are skipped | Start a manual Job; for unattended runs use an always-on host |
