# OrbitCu — Security and Secrets

> **Status (30 November 2026, Phase 9): implemented and tested.** This page
> lists every credential the project uses, where each one lives, and how it
> is kept out of Git, images and logs. Each control is checked
> automatically: by CI (job `security`, the image smoke test, the script
> tests), or by a recorded test with real network attempts (§5). Not done:
> real keys and the storage account do not exist yet, so the Kubernetes
> Secrets have only been created with test values.

## 1. Credential inventory (verified in the code on 30 November 2026)

| Credential | Read by | What it gives access to | Where it lives | Never in |
|---|---|---|---|---|
| `FIRMS_MAP_KEY` | `src/orbitcu/ingest/firms.py` (`firms`, `statusmap`) | NASA FIRMS API, 5000 transactions / 10 min | Laptop: `.env`; Kubernetes: Secret `orbitcu-credentials` | Git, image, ConfigMap, CI |
| `CDSAPI_KEY` | `src/orbitcu/ingest/era5.py` (`era5`) | Copernicus CDS account | Same | Same |
| Storage credential (Azure **SAS URL**, or an S3 key pair) | rclone, through `infra/storage/storage_sync.sh` | The `orbitcu` container only (SAS) | Kubernetes: Secret `orbitcu-storage` (key `rclone.conf`); laptop: `rclone.conf` | Same |
| `ORBITCU_NOTIFY_URL` (optional) | `infra/scripts/lib.sh` (failure webhook) | Posting to the team chat channel; the URL usually **contains a token** | Secret `orbitcu-credentials` | Same |
| `GITHUB_TOKEN` | GitHub Actions | Created by GitHub per run, expires with the job. `ci.yml`: `contents: read`. `docker-publish.yml` job `publish`: plus `packages: write` | Provided by GitHub | – |
| GHCR pull token (only if the package stays private) | Kubernetes | `read:packages` | Secret `ghcr-pull` | Git |
| `PC_SDK_SUBSCRIPTION_KEY` | `planetary-computer` library | Optional; OrbitCu works anonymously | Not used | – |

**Not secrets:**

* `CDSAPI_URL` and all `ORBITCU_*`, `RCLONE_REMOTE`, `DATASET`,
  `KEEP_VERSIONS` settings: they live in the ConfigMap.
* `ORBITCU_DATA`, `HOLDOUT_RAW`, `FIRMS_RAW`, `TCC_DIR`, `NOWCAST_EXTRA`:
  paths and options of the analysis scripts.
* Azurite's account in the tests: a **random key generated per test run**,
  never stored.

**Tests and CI need no credential at all.** The unit tests are offline. The
image is built and tested without keys. The storage and cluster tests use
emulators with throw-away keys.

## 2. Rules

1. Never commit credentials. Never paste them into issues, PRs, chat or logs.
   Use the forms that keep them out of history: env files and Secrets.
2. Never pass a credential as a Docker `--build-arg`, and never write it with
   `ENV` in the Dockerfile: both are stored in the image history. Credentials
   are given **at run time only** (`docker run --env-file`, Kubernetes
   `secretRef`).
3. GitHub Secrets are for GitHub Actions only, and the workflows need none
   besides `GITHUB_TOKEN`. **Do not upload data-provider keys to GitHub.**
4. Least privilege:
   * a SAS limited to one container, HTTPS only, with an expiry date, and
     preferably without delete permission ([STORAGE.md](STORAGE.md) §9);
   * CI jobs with `contents: read`;
   * `packages: write` only for the publish job;
   * no Kubernetes API token in the pods;
   * the storage Secret mounted only in the containers that use it.
5. Rotate a credential as soon as it may have been exposed (§7).

## 3. How credentials are configured

**Laptop, Python:** environment variables (`export FIRMS_MAP_KEY=...`, or in
PowerShell `$env:FIRMS_MAP_KEY = "..."`), see
[ENVIRONMENT_SETUP.md](ENVIRONMENT_SETUP.md) §1.1.

**Laptop, Docker:** `cp .env.example .env`, fill in the values (without
quotes), then `docker run --env-file .env ...`. `.env` is git-ignored, and so
is every `.env.*` except `.env.example`, which holds placeholders only.

**Kubernetes:** create the Secrets from git-ignored local files, so the
values never appear in shell history or in YAML files in Git.

`.env.k8s` (git-ignored) contains:

```
FIRMS_MAP_KEY=<your key>
CDSAPI_KEY=<your token>
ORBITCU_NOTIFY_URL=<optional webhook URL>
```

Create the credentials Secret from it:

```bash
kubectl -n orbitcu create secret generic orbitcu-credentials --from-env-file=.env.k8s
```

Create the storage Secret from `rclone.conf` (git-ignored; template in
`infra/storage/rclone.conf.example`):

```bash
kubectl -n orbitcu create secret generic orbitcu-storage --from-file=rclone.conf=./rclone.conf
```

Check which keys are present. This prints the names, not the values:

```bash
kubectl -n orbitcu describe secret orbitcu-credentials
```

To change a value, recreate the Secret, for example with
`kubectl -n orbitcu create secret generic orbitcu-credentials --from-env-file=.env.k8s --dry-run=client -o yaml | kubectl apply -f -`.
Running Jobs keep the old value; the next Job uses the new one.

[`infra/kubernetes/secret.example.yaml`](../infra/kubernetes/secret.example.yaml)
shows the expected keys with placeholders. It is not part of the
kustomization and must never be filled in and committed.

**Azure SAS** (once the account exists): a container-level SAS for
`orbitcu`, HTTPS only, expiring at the end of the semester, created in the
portal (Storage account → Containers → orbitcu → Shared access tokens) or
with `az storage container generate-sas`. Recommended permissions: `racwl`
(no delete), with uploads in `KEEP_VERSIONS=0` mode and Azure blob versioning
on. Then the job credential can never delete anything (tested,
[STORAGE.md](STORAGE.md) §9). Record the expiry date: the jobs stop working
when it expires.

**On AKS later:** prefer Azure **workload identity**: a Kubernetes service
account federated with a managed identity that holds the "Storage Blob Data
Contributor" role on the container. With rclone (`env_auth = true`), there is
then no SAS or key to store at all. Keys for FIRMS and CDS could come from
Azure Key Vault through the Secrets Store CSI driver. Neither has been set
up: there is no AKS cluster.

## 4. Automated controls

| Control | Where | What it checks | Tested |
|---|---|---|---|
| `.gitignore` | Repository | `.env`, `.env.*` (except `.env.example`), `rclone.conf`, kubeconfig, `*.pem`, `*.key`, `*.p12`, `*.pfx`, `id_rsa*`, `id_ed25519*`, `credentials.json`, `*service-account*.json`, `/work/`, `/logs/` | `git check-ignore` on each pattern; `.env.example` stays tracked |
| **gitleaks** v8.30.1 | CI job `security` | The **whole Git history** (`fetch-depth: 0`), with every default rule. [`.gitleaks.toml`](../.gitleaks.toml) only allows the project's known fake values (`fake0…`, `LEAKTEST…`, `dummy-not-a-key`, `replace-with-…`), matched by value, not by file. Findings are reported with `--redact` (the secret is not printed in the CI log). All history (97 non-merge commits: gitleaks scanned the 93 with text changes; the other 4 only touch binary files or delete files) and the working tree: no leak. A realistic GitHub token, an Azure storage key and a FIRMS-style key, generated randomly and added to a copy of a test file, were **all 3 detected** |
| Tracked credential files | CI job `security` | No `.env`, `rclone.conf`, kubeconfig, private key or service-account file is tracked (even when forced with `git add -f`) | Correctly flags 6 such paths and none of 4 legitimate ones |
| Workflow policy ([`check_workflow_policy.py`](../.github/scripts/check_workflow_policy.py)) | CI job `security` | Read-only top-level permissions; no `write-all`; `packages: write` only in the publish job; no `pull_request_target`; every action pinned to a full SHA; the only secret is `GITHUB_TOKEN`, only in the publish job; `persist-credentials: false` on every checkout | Current workflows pass; **7 deliberate violations all caught** (write permission, `pull_request_target`, an unpinned action, `packages: write` in CI, an extra secret, persisted credentials, `write-all`) |
| `.dockerignore` | Image build | Keeps `.env*`, `rclone.conf`, kubeconfig and data out of the build context | Fake secret files were not sent to the build context ([DOCKER.md](DOCKER.md) §6) |
| Image smoke test, checks 8 and 8b | CI job `docker`, and the publish verification | No `.env`, `rclone.conf` or data file in the image; no KEY/TOKEN/SECRET/PASSWORD variable in the image environment or layer history (except the base image's public `GPG_KEY`) | Passes on the image; **fails** on an image built with `ENV FIRMS_MAP_KEY=...` |
| **Log redaction** (`lib.sh`) | Every `daily.sh` / `backfill.sh` run | All output (terminal, `kubectl logs`, `logs/*.log` uploaded to storage) passes through a filter that replaces the values of `FIRMS_MAP_KEY`, `CDSAPI_KEY`, `ORBITCU_NOTIFY_URL` and `PC_SDK_SUBSCRIPTION_KEY` with `***`. A `uid:key` token is also masked part by part. | A fake CLI that prints the three secrets: only `***` reaches the output and the log files. With the filter disabled, the test fails. |
| Notification content | `lib.sh` | The webhook message holds the run id and step statuses only | Tested: the posted text contains no key |

GitHub's own **secret scanning and push protection** should also be on
(repository Settings → Code security; free for public repositories). It
checks partner token formats at push time. It is a repository setting and
has **not** been changed.

## 5. Leak tests with real network attempts (30 November 2026)

Each command ran in the OrbitCu image with a recognisable fake key, against
the real provider hosts (blocked by the sandbox, so the error paths ran):

| Command | What happened | Key printed? |
|---|---|---|
| `orbitcu firms` (fake `FIRMS_MAP_KEY`) | 8 retries over 70 s, then `RuntimeError: FIRMS request failed (quota still exhausted or server unreachable)` | **No.** The client deliberately never echoes the URL, which contains the key; the traceback shows the source line, not the value. |
| `orbitcu statusmap` (same) | Same error, 57 s | **No** |
| `orbitcu era5` (fake `CDSAPI_KEY`) | cdsapi retried for minutes ("Recovering from connection error ... Retrying in 120 seconds") | **No.** The token goes in an HTTP header, not in the URL. |
| `storage_sync.sh upload` with an invalid SAS | `403 Server failed to authenticate the request`, exit 1 | **No.** rclone prints the URL without its query string, so no `sig=`. |

The first try of this test reported "no leak" only because Docker was not
running. That was noticed and the test was run again: a "pass" is only
counted when the command really reached the network.

## 6. Kubernetes hardening (Phase 7)

* Namespace `orbitcu` **enforces Pod Security `restricted`**: non-root,
  no privilege escalation, all capabilities dropped, seccomp. A privileged
  pod is rejected (tested).
* Pods: UID 10001, read-only root filesystem,
  `automountServiceAccountToken: false`. The service account has no RBAC
  permissions.
* `NetworkPolicy deny-all-ingress`.
* `orbitcu-storage` is mounted read-only, and only in the `restore` and
  `upload` containers. The `pipeline` container receives only the
  data-provider keys. The upload container mounts `/work` read-only.
* Secrets are base64-encoded objects in the cluster database. They are
  **not encrypted at rest** on Kind, or on k3s without
  `--secrets-encryption`. For an always-on k3s machine, start k3s with
  `--secrets-encryption`. On AKS, etcd is encrypted by the platform. Limit
  who can `kubectl get secret` in the namespace (cluster admins only).

## 7. Rotation and incident response

**A key or token may have been exposed** (pasted in chat, printed, committed):

1. **Revoke it at the provider first**:
   * FIRMS: request a new MAP_KEY;
   * CDS: regenerate the personal access token;
   * Azure: revoke the SAS by rotating the storage **account key** it was
     signed with, or delete the stored access policy;
   * webhook: regenerate the URL;
   * GitHub: delete the token.
2. Put the new value in `.env` / `.env.k8s` / `rclone.conf`, recreate the
   Secret (§3), and start a manual Job to check that it works.
3. If it was **committed**, rotating it is what protects you: the old commit
   stays in clones and forks. Rewriting history (`git filter-repo`) must be
   coordinated with the whole team and the open PRs. Decide that as a team;
   do not do it alone.
4. Note it in the team's decision log (what, when, rotated by whom).

**Planned rotation:** renew the SAS before its expiry date, and change the
keys when a team member leaves the project.

## 8. Residual risks and recommendations

| # | Risk | Severity | Recommendation |
|---|---|---|---|
| S1 | `firms._get` catches only `ConnectionError`/`Timeout`. A rarer `requests` error (`ChunkedEncodingError`, `TooManyRedirects`) would propagate with a message that might contain the request URL, and that URL contains `FIRMS_MAP_KEY`. | Low (not observed; the infrastructure redaction masks it in automated runs) | Code owners: catch `requests.RequestException` in `_get`, and keep the generic message |
| S2 | Secrets not encrypted at rest on Kind / plain k3s | Low for a laptop, medium for a shared machine | `--secrets-encryption` on k3s (§6) |
| S3 | Manual runs on laptops do not go through the redaction filter | Low | Run the pipeline through `daily.sh` / `backfill.sh` (they redact), not by hand, when sharing logs |
| S4 | The SAS is a bearer token until it expires | Medium | Short expiry, `racwl` only, HTTPS only; workload identity on AKS (§3) |
| S5 | GitHub secret scanning and push protection are not confirmed as enabled | Low (gitleaks runs in CI) | A repository admin turns them on (§4) |
