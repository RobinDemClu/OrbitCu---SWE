# OrbitCu — Security and Secrets

> **Status:** today, keys are environment variables on team laptops, and
> `.env` is git-ignored. Everything about containers, Kubernetes Secrets,
> storage credentials and CI permissions below is **planned**.

## 1. Credential inventory (verified in the code)

| Secret | Read by | Scope | Where it lives (planned) |
|---|---|---|---|
| `FIRMS_MAP_KEY` | `src/orbitcu/ingest/firms.py` (`_key()`) | NASA FIRMS API, 5000 transactions / 10 min | Kubernetes Secret `orbitcu-credentials` |
| `CDSAPI_KEY` | `src/orbitcu/ingest/era5.py` | Copernicus CDS account | Kubernetes Secret `orbitcu-credentials` |
| `CDSAPI_URL` | `src/orbitcu/ingest/era5.py` | Not secret (endpoint) | Optional, ConfigMap |
| `ORBITCU_NOTIFY_URL` (optional) | `infra/scripts/lib.sh` (failure webhook) | A chat webhook URL; it usually **contains a token**, so treat it as a secret | Kubernetes Secret `orbitcu-credentials` (never the ConfigMap) |
| `PC_SDK_SUBSCRIPTION_KEY` | `planetary-computer` library | Optional; OrbitCu works anonymously | Not used |
| Storage credential (Azure SAS URL, or S3 key pair) | rclone, through `infra/storage/storage_sync.sh` | Blob container `orbitcu` | Kubernetes Secret `orbitcu-storage` (`rclone.conf`) |
| `GITHUB_TOKEN` | GitHub Actions: `ci.yml` read-only (`contents: read`); `docker-publish.yml` job `publish` adds `packages: write` to push to GHCR | Built-in, per run, expires with the job | Provided by GitHub; nothing to store |
| GHCR pull token | Kubernetes (only if the package is private) | `read:packages` | Secret `ghcr-pull` |

**No credential is needed to run the tests or to build the image.**

## 2. Rules

1. Never commit credentials. Never paste them into issues, PRs, chat or logs.
2. Never pass credentials as Docker `--build-arg`, and never write them with
   `ENV` in a Dockerfile. Build arguments and `ENV` lines are stored in the
   image history.
3. Give them only at run time: `docker run --env-file .env`, or Kubernetes
   `secretRef`.
4. GitHub Secrets are used **only** by GitHub Actions, and the workflows
   need none besides `GITHUB_TOKEN`. `ci.yml` references no secret at all;
   `docker-publish.yml` uses `GITHUB_TOKEN` only in its `publish` job, which
   never runs on pull requests. Do not upload data-provider
   keys to GitHub.
5. Least privilege everywhere: a SAS without the delete permission, CI jobs
   with `contents: read`, `packages: write` only on the publish job, no
   Kubernetes API token in the pods.
6. Rotate a key immediately if it is exposed: regenerate it at the provider,
   then recreate the Secret.

## 3. Creating the Kubernetes Secrets (planned)

Create them from local files, so that values never appear in shell history
or in YAML in Git.

`.env.k8s` (git-ignored) contains:

```
FIRMS_MAP_KEY=<your key>
CDSAPI_KEY=<your token>
```

Create the Secret from it:

```bash
kubectl -n orbitcu create secret generic orbitcu-credentials --from-env-file=.env.k8s
```

`rclone.conf` (git-ignored) holds the content shown in
[STORAGE.md](STORAGE.md), §5. Create the Secret from it:

```bash
kubectl -n orbitcu create secret generic orbitcu-storage --from-file=rclone.conf=./rclone.conf
```

Check which keys are present (this prints the names, not the values):

```bash
kubectl -n orbitcu describe secret orbitcu-credentials
```

To update a Secret, delete it and create it again (or use
`kubectl create ... --dry-run=client -o yaml | kubectl apply -f -`).

**Azure SAS for rclone.** A container-level SAS for `orbitcu` only, HTTPS
only, with an expiry date (for example the end of the semester). Recommended
permissions: **read, add, create, write, list (`racwl`, no delete)**, with
uploads in `KEEP_VERSIONS=0` mode and Azure blob versioning turned on. The
job credential can then never delete anything. Tested in Phase 6 against
Azurite: with `racwl`, a direct delete is refused, and the default
`KEEP_VERSIONS=1` mode fails on changed files, because moving the old
version needs delete. See [STORAGE.md](STORAGE.md) §9 for the two possible
set-ups. Create it in the portal (Storage account → Containers → orbitcu →
Shared access tokens) or with `az storage container generate-sas`. Record
the expiry date in the team's decision log, because the jobs stop working
when it expires.

Note: Kubernetes Secrets are only base64-encoded, and on Kind they are not
encrypted at rest. That is acceptable for a laptop cluster. On AKS, prefer
Azure Key Vault with the Secrets Store CSI driver and workload identity,
which also removes the SAS altogether.

## 4. `.gitignore` and `.env.example` (implemented in Phase 3)

`.gitignore` had `.env`, `/output/` and `/cache/`. Phase 3 added:

```
# local secrets (keep .env.example)
.env.*
!.env.example
rclone.conf
*.kubeconfig
kubeconfig
secret.yaml
# pipeline logs and partial writes
/logs/
*.tmp
# local Docker volume
/work/
```

`git check-ignore` confirmed that `.env`, `.env.local`, `rclone.conf`,
`work/`, `logs/` and `*.tmp` are ignored and `.env.example` is not.
(`secret.yaml` and `kubeconfig` from the earlier proposal: `kubeconfig` and
`*.kubeconfig` were added; a `secret.yaml` rule was not, because no such file
is planned. Real Secrets are created from `.env.k8s`, already covered by
`.env.*`.)

[`.env.example`](../.env.example) (placeholders only) contains:

```
FIRMS_MAP_KEY=replace-with-your-firms-map-key
CDSAPI_KEY=replace-with-your-cds-token
# CDSAPI_URL=https://cds.climate.copernicus.eu/api
```

The `.dockerignore` also excludes `.env`, `.env.*` and `rclone.conf`, so a key
file cannot reach the image even if someone runs `docker build` next to it.
This was tested ([DOCKER.md](DOCKER.md) §6).

## 5. Code-level observations (not changed: outside the infrastructure scope)

* No code path prints a key. However, `firms.transactions_used()` and the
  FIRMS request URLs contain `MAP_KEY` **in the URL path or query**. If a
  future change logs request URLs or full exception messages from
  `requests`, the key would appear in the logs. Keep error messages to the
  status code and response text. Logs are uploaded to Blob, which widens the
  exposure.
* `era5.py` uses `os.environ["CDSAPI_KEY"]`. A missing key raises `KeyError`
  with the variable **name** only, which is safe.

## 6. Container and cluster hardening (implemented, Phases 3 and 7)

* Image: non-root UID 10001, no compilers, no secrets, tini as PID 1, pinned dependencies.
* Pods: `runAsNonRoot`, `allowPrivilegeEscalation: false`, all capabilities
  dropped, read-only root filesystem, `seccompProfile: RuntimeDefault`,
  `automountServiceAccountToken: false`.
* Namespace `orbitcu` **enforces Pod Security `restricted`**. Kubernetes
  rejects any pod that breaks the rules above. Tested: a privileged pod is
  refused, and the OrbitCu pods are admitted ([KUBERNETES.md](KUBERNETES.md) §7).
* `NetworkPolicy deny-all-ingress`: nothing can connect to the jobs. This is
  enforced only by network plugins that support NetworkPolicies.
* The storage Secret is mounted read-only, and only in the containers that
  need it (`restore`, `upload`). The `pipeline` container receives only the
  data-provider keys. The upload container mounts `/work` read-only.
* Third-party images pinned to versions (`rclone/rclone:1.76.0`, Azurite `3.38.0` in tests); pin them by
  digest for stronger guarantees.
* CI: no `pull_request_target`, no secrets in PR runs, actions pinned (SHA
  pinning recommended), image provenance attestations (`provenance: true`).

## 7. Checks done on 27 November 2026

| Check | Result |
|---|---|
| Git history (48 commits, all branches) searched for key and token patterns | Nothing found |
| `.env`, `rclone.conf`, kubeconfig and key files ever committed | None |
| Satellite imagery or caches tracked (`*.tif`, `*.nc`, `*.parquet`) | None. Only small CSV/JSON tables in `data/` |
| Secrets in the test image (`env`) | None (only the base image's public `GPG_KEY` for Python release signatures) |

Recommended: enable GitHub **secret scanning** and **push protection**
(repository Settings → Code security). They are free for public repositories.
