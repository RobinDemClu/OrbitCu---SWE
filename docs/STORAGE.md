# OrbitCu — Persistent Storage for Satellite Data

> **Status (29 November 2026, Phase 6):**
> * **Implemented and tested:** the storage adapter in
>   [`infra/storage/`](../infra/storage/). It provides a pre-upload check and
>   inventory (`check_files.py`), copy-only upload / restore / verify with
>   kept versions (`storage_sync.sh`), an rclone configuration template and an
>   Azure lifecycle policy that never deletes. An end-to-end test runs it
>   against **Azurite**, the official Azure Blob Storage emulator (§10). CI runs
>   that test on every pull request.
> * **Not created:** the real Azure Storage account. It uses Azure for
>   Students credit, so it needs team approval (§9). Until it exists, the
>   downloads stay only on team laptops, which is **not backed up**.
> * **Kubernetes (Phase 7):** the CronJobs `orbitcu-daily` (restore) and
>   `orbitcu-upload` (check + upload) run these tools. They were tested on a
>   real cluster with an in-cluster Azurite, including the loss of the PVC
>   ([KUBERNETES.md](KUBERNETES.md) §7).

## 1. What the CLI writes (verified in the code)

The application writes only to **local paths**, relative to the working
directory or to `--out` / `--firms-dir` / `--data`. The storage design keeps
these layouts unchanged, because other commands read them back
(`statusmap --no-download`, `so2-copper --data`, `production`).

| Tier | Path | Written by | Incremental? |
|---|---|---|---|
| RAW | `cache/firms_hist/<site>/<YYYY-MM>.parquet` (VIIRS detections, with `acquired_at`, `available_at`, `ingested_at`) | `orbitcu statusmap` | Yes, per month |
| RAW | `output/s5p_batch/<YYYY-MM>.parquet` (SO2 pixels, all sites) | `orbitcu s5p-batch` | Yes, per month (atomic tmp+rename) |
| RAW | `output/<site>/<sensor>/<item_id>.tif` (GeoTIFF clips about 3 × 3 km) | `orbitcu optical` | Yes, per clip |
| RAW | `output/<site>/<sensor>_manifest.parquet` (PIT dates, cloud, quality, `clip_path`) | `orbitcu optical` | **No**, overwritten per run window |
| RAW | `output/<site>/firms.parquet`, `s5p_so2.parquet`, `s5p_orbits.parquet` | `orbitcu firms`, `orbitcu s5p` | **No**, overwritten |
| RAW | `output/<site>/era5/<YYYY-MM>.nc`, `output/<site>/era5.parquet` | `orbitcu era5` | `.nc` never refreshed; `.parquet` overwritten |
| RAW | `output/era5_ts/<site>_<start>_<end>.parquet` | `ingest.era5.retrieve_timeseries` (library only, **no CLI**) | Skipped if present |
| PROCESSED | `output/image_scores/<site>_<sensor>_<year>.parquet`, `image_scores_*.csv` | `orbitcu image-scores` | Yes, per finished year |
| FINAL | `output/status_map.html` / `.json`, `output/site_map.html`, `output/so2_copper/*.csv` | `statusmap`, `sitemap`, `so2-copper` | Rebuilt each run |

Outside the CLI, the team's analysis scripts (`scripts/`) read and write a
**shared data folder**, `ORBITCU_DATA` (default `/mnt/project-files/data/`;
for example `activity_index/`, `production/`, `trading/`). Some also use raw
archives under `HOLDOUT_RAW` (default `/home/user/data_run/`). These folders
are valuable too, and the adapter can protect them as separate **data sets**
(§5).

**Metadata.** Observation date (`acquired_at`), availability date
(`available_at`, the no-look-ahead rule of `ingest/pit.py`), its basis
(`pit_basis`), source, site ID, quality (cloud and shadow fractions,
`qa_value`, the image `quality` flag), download time (`ingested_at`) and
`clip_path` are already stored **inside** the files by the existing code. The
adapter copies files byte for byte, checked with MD5, and never rewrites
them. The inventory (§4.1) adds a file-level catalogue: path, tier, source,
site, period, size, time and check result.

## 2. Durable vs temporary storage

| Kind | Where | Survives pod deletion | Survives cluster / laptop loss | Role |
|---|---|---|---|---|
| **Durable** | Object storage (Azure Blob container `orbitcu`) | Yes | **Yes** | Source of truth and archive |
| **Working copy** | Local folder: `/work` (Docker volume, Kubernetes PVC) or the laptop's checkout | PVC: yes | **No** | The fast filesystem the CLI writes to |
| **Temporary** | `/tmp`, `*.tmp` files of unfinished writes | No | No | Scratch, never uploaded |
| **Never** | Git, the container image, a pod's root filesystem | – | – | Imagery must never be stored there |

Git and the image are protected by `.gitignore` and `.dockerignore`, and
checked in CI (the smoke test looks for `*.tif`, `*.nc` and `*.parquet` in
the image).

## 3. Choice of object storage

| Option | Cost for the team | Pros | Cons |
|---|---|---|---|
| **Azure Blob Storage** (recommended) | Paid from Azure for Students credit | Already available to students; SAS tokens limited to one container and without delete permission; lifecycle tiers; soft delete | The credit is limited and the subscription expires; egress and operations are charged |
| S3-compatible (Cloudflare R2, Backblaze B2, MinIO) | Low prices or free tiers (check the provider) | Same rclone commands (option C of the template) | Usually needs a credit card; another account to manage |
| External drive or second laptop (rclone `local`) | \$0 | Good **second copy** (option D) | Manual, not off-site unless taken home |
| PVC or laptop only | \$0 | – | **Not acceptable** as the only copy |

**Cost drivers on Azure** (check the pricing calculator for your region
before creating anything; prices change):

* GB stored per month (Hot or Cool tier).
* Write and list operations. Many small Parquet files mean many operations;
  a daily upload of unchanged files only lists them and transfers nothing.
* Egress, which is paid only when restoring to a machine outside Azure.

**The data volume has not been measured yet.** Measure it on the laptop with
the most data (run `check_files.py`, §4.1, or `du -sh output cache`) before
sizing the account.

Why rclone instead of mounting the container (BlobFuse2 / Azure Blob CSI
driver) or changing the code:

* rclone needs no privileged node components, so it works the same on a
  laptop, in Docker, on Kind and on any cloud.
* It speaks Azure, S3 and local disks with the same commands.
* It checks MD5 checksums.
* A FUSE mount would make the many small Parquet reads slow, and is not
  available on Kind.
* Writing to blob storage from Python would mean changing every `Path` write
  in the application, which is out of scope.

## 4. The tools (implemented)

All four are in [`infra/storage/`](../infra/storage/). The OrbitCu image
contains them under `/app/infra/storage/`.

### 4.1 `check_files.py`: check and inventory before upload

Runs with the image's pyarrow. It reads the data and never modifies it.

```bash
docker run --rm -v "$PWD/work:/work" --entrypoint python orbitcu:dev /app/infra/storage/check_files.py /work --exclude-out /work/logs/storage/exclude.txt --inventory-out /work/logs/storage/inventory.csv
```

* It opens every Parquet footer and checks the header of GeoTIFF and NetCDF
  files (`--deep` also opens GeoTIFFs with rasterio). It also parses JSON
  files.
* A file cut off by a killed write ([INFRASTRUCTURE_AUDIT.md](INFRASTRUCTURE_AUDIT.md),
  risk R4) is listed in `exclude.txt`. **The upload then skips it, so it can
  never replace a good copy in durable storage.**
* `inventory.csv` has one row per file: `path, tier, source, site_id, period,
  bytes, mtime_utc, status, problem`. The tier is RAW, PROCESSED, FINAL, LOG or
  UNCLASSIFIED, read from the existing path layouts in §1.
* It prints a summary, for example `9 files, 0.0 MB in /work: FINAL 1,
  PROCESSED 1, RAW 6, UNCLASSIFIED 1`, plus one line per damaged or
  unfinished file. The exit code is 0, or 1 with `--strict` when a damaged
  file is found.

### 4.2 `storage_sync.sh`: copy-only upload, restore, verify

POSIX `sh` plus rclone. It runs in the official `rclone/rclone:1.76.0` image,
or on any Linux or macOS machine with rclone installed.

| Command | What it does | Can it delete or overwrite durable data? |
|---|---|---|
| `upload` | `rclone copy --checksum` from the local folder to `<dataset>/current/`. It skips `*.tmp`, `*.part`, the run lock `.orbitcu.lock/` and the files in `exclude.txt`. | **Never deletes data.** A file it replaces is first **moved to `<dataset>/versions/<UTC time>/`** (with `KEEP_VERSIONS=0`: overwritten in place, see §9). It fails with exit code 4 if the object count went down. It writes `<dataset>/history/upload-<time>.json` (counts before and after). |
| `restore` | `rclone copy --ignore-existing` from `<dataset>/current/` to the local folder | No. It also never overwrites a local file. |
| `verify` | `rclone check --one-way --checksum`: every local file (except excluded ones) must be in storage with the same MD5 | No (read-only) |
| `size` | Object count and size of `current/` and `versions/` | No |
| `versions` | Lists the version folders | No |
| `backup` (Phase 10) | Copies `<dataset>/current/` of the primary storage to a **second storage** (`BACKUP_REMOTE`): another account, provider or an external drive. Uses `--checksum`; a file it replaces is kept in the backup's own `versions/<time>/`. Writes `history/backup-<time>.json`. | **Never deletes.** It refuses to start (exit 5) when the primary is empty or unreachable, so a wrong credential can never look like a successful backup of nothing. It refuses when `BACKUP_REMOTE` is the primary itself. It fails (exit 4) if the backup holds fewer objects than the primary or than before. |
| `verify-backup` (Phase 10) | `rclone check --one-way --checksum`: every stored file is in the backup with the same MD5 | No (read-only) |

There is deliberately **no `sync` command**: `rclone sync` deletes files on
the destination. `DRY_RUN=1` shows what an upload would do without changing
anything.

Settings, all environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `RCLONE_REMOTE` | (required) | Remote and container, for example `orbitcu-blob:orbitcu` |
| `DATASET` | `work` | Name of the data set in the container |
| `LOCAL_DIR` | `/work` | Local folder of that data set |
| `EXCLUDE_FILE` | `$LOCAL_DIR/logs/storage/exclude.txt` | Output of `check_files.py`; optional |
| `RCLONE_CONFIG` | – | Path of `rclone.conf` (read by rclone) |
| `DRY_RUN` | `0` | `1`: change nothing |
| `BACKUP_REMOTE` | – | Second storage for `backup` / `verify-backup`, for example `backup:orbitcu-backup`. It can be defined in `rclone.conf` or with rclone environment variables (`RCLONE_CONFIG_BACKUP_TYPE=...`). A remote defined by environment variables must have a name without `-` (rclone limitation): hence `backup`, not `orbitcu-backup`. **Restore from the backup** = the normal `restore` with `RCLONE_REMOTE` set to the backup remote (same layout). |
| `KEEP_VERSIONS` | `1` | `1`: move replaced files to `versions/` (the credential needs **delete** permission). `0`: overwrite in place, for a credential **without** delete permission; old copies are then kept only by the storage's own blob versioning (§9). |

### 4.3 `rclone.conf.example`

A template with placeholders only. It has one remote named `orbitcu-blob` and
five variants: A) Azure with a container SAS without delete permission
(recommended); B) Azure with an account key; C) S3-compatible; D) local
folder or external drive; E) Azurite for tests. Copy it to `rclone.conf`,
which is git-ignored and must **never be committed**
([SECURITY.md](SECURITY.md)).

### 4.4 `azure-lifecycle-policy.json`

Moves old versions to the Cool tier after 30 days, and untouched RAW caches
(`cache/`, `s5p_batch/`) after 180 days. **It contains no delete rule**
(§7).

## 5. Layout in durable storage

```
orbitcu/                                  (Azure container or bucket)
  work/                                   data set "work" = the CLI's /work folder
    current/                              mirror of the local folder, never pruned
      cache/firms_hist/<site>/<YYYY-MM>.parquet        RAW
      output/s5p_batch/<YYYY-MM>.parquet               RAW
      output/<site>/<sensor>/<item_id>.tif             RAW
      output/image_scores/...                          PROCESSED
      output/status_map.html, so2_copper/...           FINAL
      logs/daily-<time>.log, logs/storage/inventory.csv   LOG
    versions/<YYYYMMDDTHHMMSSZ>/...       files replaced by that upload, same paths
    history/upload-<YYYYMMDDTHHMMSSZ>.json   object counts before / after each upload
  project-data/                           optional data set: the shared ORBITCU_DATA folder
    current/ versions/ history/
```

This changes the Phase 2 plan, which mirrored `/work` at the root of the
container. The `<dataset>/current|versions|history` split is needed for two
reasons. First, rclone requires the version folder to sit outside the copied
tree. Second, it lets the team protect several folders in one container.
Inside `current/`, the paths are exactly the CLI's, so a restore gives back a
folder the CLI can use as is.

The RAW, PROCESSED and FINAL tiers of the report are a **classification**
(the inventory's `tier` column), not top-level folders. The CLI mixes RAW and
FINAL files under `output/`, and splitting them physically would need code
or CLI-option changes.

**Protecting another folder** (for example the shared `ORBITCU_DATA`):

```bash
DATASET=project-data LOCAL_DIR=/data RCLONE_REMOTE=orbitcu-blob:orbitcu sh infra/storage/storage_sync.sh upload
```

## 6. How to use it

Every command below needs `RCLONE_CONFIG` pointing at your `rclone.conf`.

### On a laptop with Docker (Windows, macOS, Linux)

Check the folder first (`work/` = the folder you mount as `/work` for the
CLI):

```bash
docker run --rm -v "$PWD/work:/work" --entrypoint python orbitcu:dev /app/infra/storage/check_files.py /work --exclude-out /work/logs/storage/exclude.txt --inventory-out /work/logs/storage/inventory.csv
```

Upload (copy only, never deletes):

```bash
docker run --rm -v "$PWD/work:/work" -v "$PWD/rclone.conf:/config/rclone/rclone.conf:ro" -v "$PWD/infra/storage:/storage:ro" -e RCLONE_REMOTE=orbitcu-blob:orbitcu --entrypoint sh rclone/rclone:1.76.0 /storage/storage_sync.sh upload
```

Restore and verify use the same command with `restore` or `verify` instead
of `upload`. The rclone image reads `/config/rclone/rclone.conf` by default.
On Windows PowerShell, write `${PWD}` instead of `$PWD`.

To protect an existing laptop folder that was not created under `work/` (for
example the repository's own `output/` and `cache/`), mount its parent: the
repository root, mounted as `/work`. `LOCAL_DIR` stays `/work`, and only
`output/`, `cache/` and `logs/` should be in it, or the source code would be
uploaded too. A cleaner way is to move `output/` and `cache/` into a `work/`
folder once.

### With rclone installed (Linux / macOS)

```bash
export RCLONE_CONFIG="$PWD/rclone.conf" RCLONE_REMOTE=orbitcu-blob:orbitcu LOCAL_DIR="$PWD/work"
```

```bash
sh infra/storage/storage_sync.sh upload
```

### In Kubernetes

Each day, before the pipeline, `restore` runs (a no-op when the PVC is
intact). After the pipeline, `check_files.py` runs, then `upload`. See
[KUBERNETES.md](KUBERNETES.md).

## 7. Guarantees

Each guarantee is checked by the end-to-end test (§10):

| Requirement | How | Test step |
|---|---|---|
| Data survives the loss of the pod, PVC, cluster or laptop | Durable copy in object storage, plus `restore` | 3 |
| Restored data is identical, including the no-look-ahead fields | Byte-for-byte copy; `available_at` read back after restore | 3 |
| No duplicate downloads | The CLI skips files that exist locally, and `restore` puts them back before the run. Uploads transfer only new or changed files (MD5). | 4 |
| Retries are safe and idempotent | Re-running an upload with no change transfers nothing and creates no version | 4 |
| Previous data is kept when a file changes | `--backup-dir`: the replaced file is moved to `versions/<time>/` | 5 |
| Historical data is never deleted automatically | `copy`, never `sync`; no delete rule in the lifecycle policy; a SAS without delete permission; the count-decrease guard | 6, 9, plus a mutation test (§10) |
| A failed or killed job does not corrupt durable data | Damaged files are excluded; `*.tmp` is never uploaded | 1, 2, 7 |
| Recovery from a damaged local file | Delete it locally, run `restore` | 7 |
| Every upload is traceable | `history/upload-<time>.json`, plus `inventory.csv` uploaded under `logs/` | 8 |
| Data is never stored in Git or in the image | `.gitignore`, `.dockerignore`, CI smoke test check 8 | CI |
| **A second copy survives the loss of the whole primary storage** (Phase 10) | `backup` to a second storage, `verify-backup`, then restore from the backup | 11, 11b, and the cluster validation |

Not provided by the code (configure it on the account, §9): Azure **soft
delete** and a **resource lock** against deleting the account. The **second
copy** is provided by `storage_sync.sh backup` and the optional
`backup-cronjob.yaml` (§11), but **no real second storage exists yet**: it
was only tested with an emulator and a local folder.

## 8. Retention and lifecycle

* **Policy: keep everything.** Raw satellite data is never deleted
  automatically. Old versions are kept too.
* `versions/` grows with the files that are replaced. A daily run rewrites
  the current FIRMS months, the status map, the unfinished Sentinel-5P months
  and the current image-score year, so expect roughly one copy of each per
  day. Run `storage_sync.sh size` monthly to watch it.
* Cost control without deleting: apply `azure-lifecycle-policy.json`, which
  moves blobs to the Cool tier. Cool storage is cheaper, but reads cost more
  and there is an early-deletion fee for 30 days, which is why only data that
  is no longer modified is moved.
* If the team ever decides to clean `versions/`, do it **manually**, after a
  team decision, and only for old version folders of FINAL files (maps,
  logs). It can be done with a dry run first:
  `rclone delete --dry-run orbitcu-blob:orbitcu/work/versions/<folder>`. Never
  touch `current/`.

Apply the lifecycle policy once the account exists:

```bash
az storage account management-policy create --account-name <account> --resource-group orbitcu-rg --policy @infra/storage/azure-lifecycle-policy.json
```

## 9. Creating the Azure storage (needs team approval: uses student credit)

Commands are in [ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) §4: a resource
group, a StorageV2 account (LRS, TLS 1.2, no public blob access), the
container `orbitcu`, soft delete (30 days) and a `CanNotDelete` lock on the
resource group.

### Which credential, and which upload mode (tested)

Keeping a replaced file in `versions/` is a server-side **copy followed by a
delete** of the old blob in `current/`. The test against Azurite with real
container SAS tokens (§10, step 10) showed:

| Credential | `KEEP_VERSIONS=1` (default) | `KEEP_VERSIONS=0` |
|---|---|---|
| SAS `racwl` (read, add, create, write, list: **no delete**) | New files: OK. **A changed file fails** (`AuthorizationPermissionMismatch` on the delete). Nothing is lost: the stored copy stays as it was, and the job reports an error. | OK. The changed file is overwritten in place. |
| SAS `racwdl` (with delete), or the account key | OK; the old version goes to `versions/` | OK (no `versions/`) |
| Direct delete attempt | Refused with `racwl`, allowed with `racwdl` | – |

Choose one of two set-ups:

1. **Least privilege (recommended for Azure).** A container SAS with
   `racwl` (no delete), HTTPS only, expiring at the end of the semester, plus
   uploads with **`KEEP_VERSIONS=0`**, plus **blob versioning** turned on
   for the account (Azure then keeps every overwritten version itself) and
   soft delete. The credential used by the jobs can then **never delete**
   anything, whatever a script does.
   *Not tested here:* Azure's blob versioning itself, because Azurite does
   not emulate it. After creating the account, overwrite one test file twice
   and check that the portal lists the previous versions.
2. **Portable.** A SAS with delete (`racwdl`), plus `KEEP_VERSIONS=1`, plus
   soft delete. Old versions are in `versions/`, readable with plain rclone,
   in the same way on S3 or a local disk. The protection against deletion is
   then the tools (copy-only, count guard) plus soft delete, not the
   credential.

For a second copy on an external drive (option D), use set-up 2: a local
disk has no blob versioning.

Create the SAS in the portal (Storage account → Containers → `orbitcu` →
Shared access tokens), or with the Azure CLI (`az storage container
generate-sas --permissions racwl --https-only --expiry <date>`), and put the
URL in `rclone.conf` (option A). Record the expiry date in the team's
decision log, because the jobs stop working when it expires.

Turn on blob versioning for set-up 1:

```bash
az storage account blob-service-properties update --account-name <account> --resource-group orbitcu-rg --enable-versioning true
```

## 10. Validation (29 November 2026)

[`infra/storage/test_storage_roundtrip.sh`](../infra/storage/test_storage_roundtrip.sh)
starts **Azurite 3.38.0** (Microsoft's official Azure Storage emulator, which
speaks the real Azure Blob protocol). It then runs the tools from the
repository in the OrbitCu image and in `rclone/rclone:1.76.0`:

```bash
bash infra/storage/test_storage_roundtrip.sh orbitcu:dev
```

Each run creates a **throw-away Azurite account with a random key**, so no
key is stored in the repository. Result in the authoring sandbox: **all 37
checks passed**. That is 25 in Phase 6, plus 2 for the first run in Phase 7,
plus 1 in Phase 8 (the run lock `.orbitcu.lock/` of `daily.sh` is never
uploaded), plus 9 in Phase 10 for the backup: an empty or unreachable primary
is refused; a backup onto the primary itself is refused; the backup holds
all files and is verified; a file deleted by mistake in the primary is still
in the backup; a history record is written; the primary container and the
local copy are destroyed; and the restore from the backup is
byte-identical.

| Step | What happens | Result |
|---|---|---|
| 0 | Restore when the container does not exist yet / exists but is empty (Phase 7) | Missing container: fails with "not found: create it first"; empty container: succeeds and restores nothing (first run) |
| Set-up | 9 files with the CLI's layouts: 3 FIRMS months with `acquired_at`/`available_at`, a Sentinel-5P month, a real GeoTIFF clip, an image-score year, a status map, **1 truncated Parquet** and **1 unfinished `.tmp`** | Created |
| 1 | `check_files.py` | Truncated file detected (`Parquet magic bytes not found in footer`) and excluded; inventory with tier, source, site and month |
| 2 | `upload` | 9 objects (7 good data files + 2 storage logs); damaged and `.tmp` files not uploaded; `verify` OK |
| 3 | The whole local folder is deleted (lost pod, PVC or laptop), then `restore` | Byte-identical tree (SHA-256); `available_at` = `2026-10-02 04:10:00+00:00` read back |
| 4 | Same upload again | Same count, no version folder: nothing transferred twice |
| 5 | The current month's file changes | `current/` updated; the old file kept in `versions/<time>/` with its original MD5 |
| 6 | A file is deleted locally, then upload | Still in durable storage |
| 7 | A good month is truncated locally, check + upload | The good remote copy is unchanged (same MD5); delete + `restore` brings it back |
| 8 | History, and `DRY_RUN=1` | One record per upload; the dry run changes nothing |
| 9 | `storage_sync.sh sync`, or no `RCLONE_REMOTE` | Both refused |
| 10 | Container **SAS without delete** (`sp=racwl`), signed with the Python standard library (the signature was checked to be identical to the official Azure SDK's) | First upload OK; changed file with `KEEP_VERSIONS=1`: fails, stored copy unchanged; with `KEEP_VERSIONS=0`: uploaded; a direct delete is refused |

The test was also checked **against broken versions of the adapter**
(mutation tests):

* `rclone copy` replaced by `rclone sync`: the count guard stopped the upload
  (`object count went DOWN (9 -> 8)`, exit 4), and the test failed.
* The damaged-file exclusion disabled: 4 checks failed (damaged file
  uploaded, good copy overwritten, ...).

Unit tests: `tests/test_storage_check.py`, **18 tests** (path
classification for every layout in §1, damaged and empty files, read-only
behaviour, rclone pattern escaping). They run with the rest of the suite (72
tests in total), on 3 Python versions and inside the image.

CI: the `docker` job of [`ci.yml`](../.github/workflows/ci.yml) runs the
round-trip test after the smoke tests, so it also protects every image
publish.

**Not tested:**

* A real Azure account. SAS permissions were tested on Azurite, which
  implements the same authorization model; Azure blob versioning was not
  tested (§9).
* Data volumes beyond the small test set, and the time a full restore takes.
* Network outages in the middle of an upload. rclone copies each file
  completely or not at all, and a re-run completes the rest, but this was
  not simulated.
* Kubernetes integration with the real Azure account (the cluster test used Azurite).

## 11. Backup (second copy) and recovery runbooks

### 11.1 The second copy (Phase 10)

The durable storage is one account in one region. If the account or the
container is deleted, or the credit runs out and the subscription is
suspended, the primary copy is gone. A **backup** is a second, independent
copy:

| Where | Cost | How |
|---|---|---|
| A second Azure account or container in another region, or another provider (Cloudflare R2, Backblaze B2) | Low, check the provider | **Weekly `orbitcu-backup` CronJob** ([`backup-cronjob.yaml`](../infra/kubernetes/backup-cronjob.yaml), opt-in, Sundays 15:30 UTC, after the latest possible end of that day's upload). The remote is defined by rclone environment variables in the Secret `orbitcu-backup`. |
| An external drive kept by a team member | \$0 | On a laptop, monthly: `RCLONE_REMOTE=orbitcu-blob:orbitcu BACKUP_REMOTE=drive:/media/<you>/orbitcu-backup sh infra/storage/storage_sync.sh backup`, with a `[drive] type = local` remote in `rclone.conf` |

Each backup run copies only new or changed files. It never deletes data,
and it keeps replaced files in the backup's own `versions/`. Moving a
replaced file there is a copy plus a delete inside the backup container
(§9), so **the backup credential needs write and delete permission on the
backup container**, and only there. The primary credential needs only read
and list. The backup refuses to run from an empty or unreachable primary.
The CronJob then runs `verify-backup`.

The data is streamed **through the backup pod** (`--disable
ServerSideAcrossConfigs`). Without that option, when both storages are Azure
Blob, rclone asks the backup account to copy each blob straight from the
primary account. That needs the backup side to read the primary, and it
failed in the Phase 10 test (`CannotVerifyCopySource`). Streaming costs a
little bandwidth on the cluster machine, but the two accounts stay fully
independent.

The backup remote is named `backup`, not `orbitcu-backup`: a remote defined
by rclone environment variables (`RCLONE_CONFIG_<NAME>_...`) cannot have a
`-` in its name.

Setting it up:

1. Choose and create the second storage. **This needs a team decision.**
2. Write a git-ignored `.env.backup` with the rclone remote, for example
   `RCLONE_CONFIG_BACKUP_TYPE=azureblob` and
   `RCLONE_CONFIG_BACKUP_SAS_URL=<SAS URL of the backup container>`.
3. Create the Secret, then the CronJob (set the image tag first):

```bash
kubectl -n orbitcu create secret generic orbitcu-backup --from-env-file=.env.backup
```

```bash
kubectl -n orbitcu apply -f infra/kubernetes/backup-cronjob.yaml
```

**Status:** the tool and the manifests are **tested**. The storage test
backs up to a local folder and restores after destroying the primary; the
cluster validation backs up to a second in-cluster Azurite and recovers from
a full disaster ([OPERATIONS.md](OPERATIONS.md) §5). **No real second
storage is configured.** Until one is, the project has **no backup**.

### 11.2 Recovery runbooks

| Situation | What to do |
|---|---|
| Pod or job failed or was deleted | Nothing: the PVC is intact, and the next run continues (incremental). Tested with real data. |
| PVC, node or Kind cluster lost | Recreate the PVC (`kubectl apply -k`). The daily Job's restore step copies everything back from storage. Tested with real data. |
| Laptop lost or broken | On another machine: clone the repository, create `rclone.conf`, then `LOCAL_DIR=<new folder> storage_sync.sh restore` |
| A local file is damaged (reading fails) | Delete that file, then `restore`. If the damaged version was already uploaded, take the good one from `versions/` (below). |
| A file must come back to an earlier version | `storage_sync.sh versions`, then `rclone copy orbitcu-blob:orbitcu/work/versions/<time>/<path> <local folder of that path>` |
| A blob was deleted by mistake | Undelete it within the soft-delete window (portal, or `az storage blob undelete`), or copy it back from the backup |
| **The whole primary storage is lost** (account deleted, container purged, subscription suspended) | 1. Suspend `orbitcu-daily`. 2. Run [`restore-from-backup-job.yaml`](../infra/kubernetes/restore-from-backup-job.yaml), which refills the PVC from the backup. 3. Create the new primary container and update the Secret `orbitcu-storage` if it changed. 4. Run the upload Job, which rebuilds the primary from the PVC. 5. Resume the daily CronJob. **Tested on the cluster with real data** (step 10 of the validation). Without a configured backup: not recoverable, so keep the `CanNotDelete` lock. |
| **Primary storage and PVC both lost** | Same steps; the restore from the backup refills the empty PVC |
| `upload` stops with "object count went DOWN" | Stop all uploads. Compare the `history/` records and look for manual deletions in the storage account. Do not use `--force`-style workarounds. |

## 12. Limitations

* Uploads are not locked: two uploads of the same data set must not run at
  the same time. Kubernetes `concurrencyPolicy: Forbid` covers the scheduled
  jobs; people must not start a manual upload during a scheduled one.
* The working copy must hold the whole data set, because `restore` copies
  everything. If it grows too large, old clips can be excluded from the
  restore, but the CLI downloads a clip again when it is not on disk.
* Non-idempotent CLI commands (`firms`, `s5p`, `optical` manifests, `era5`)
  overwrite their files. The adapter keeps the previous version, but daily
  automation should still use the incremental commands
  ([OPERATIONS.md](OPERATIONS.md)).
* The upload checks file integrity, not scientific correctness: a valid
  Parquet file with wrong values is uploaded like any other file.
