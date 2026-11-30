# OrbitCu — CI/CD with GitHub Actions

> **Status:**
> * **CI: implemented (Phase 4) and running on GitHub.** [`.github/workflows/ci.yml`](../.github/workflows/ci.yml),
>   with its helper scripts in [`.github/scripts/`](../.github/scripts/) and
>   Dependabot for action updates ([`.github/dependabot.yml`](../.github/dependabot.yml)).
>   First run on PR #15 (29 November 2026): **all 4 checks passed** (§7).
> * **Image publishing to GHCR: implemented (Phase 5)**,
>   [`.github/workflows/docker-publish.yml`](../.github/workflows/docker-publish.yml), §4.
>   **No image is published yet:** the first push happens when the workflow
>   reaches `main` (or a `v*.*.*` tag is pushed). The PR runs only a dry run.
> * **Kubernetes validation: implemented (Phase 7)**, as the `kubernetes` job
>   of `ci.yml`: kubeconform, a Kind cluster, a server dry run and the
>   end-to-end cluster test ([KUBERNETES.md](KUBERNETES.md) §8).

## 1. Overview

```
 PR → developpement / main        push → developpement        push → main  /  tag vX.Y.Z
          │                                │                           │
          ▼                                ▼                           ▼
       ci.yml                           ci.yml              docker-publish.yml
   (+ publish dry run if the                                  ├─ ci  (calls ci.yml: same tests)
    Dockerfile/docker/ changed)                               └─ publish  (only if ci passed)
                                                                   build → push → pull by digest
                                                                   → smoke tests → public?
                                                                   ghcr.io/robindemclu/orbitcu:<sha>
```

| Trigger | `ci.yml` | `docker-publish.yml` |
|---|---|---|
| Pull request into `developpement` or `main` (including from forks) | Runs | Dry run (build, no push) **only** if the PR changes `docker-publish.yml`, `Dockerfile`, `.dockerignore` or `docker/` |
| Push to `developpement` | Runs | – |
| Push to `main` (including merges) | Runs | **Publishes** `:<sha>` and `:main`, after its own CI pass |
| Push of a tag `vX.Y.Z` | – (runs inside the publish workflow) | **Publishes** `:<sha>`, `:X.Y.Z`, `:X.Y` |
| Manual run (Actions tab) | Runs | Runs CI; publishes only when started on `main` or a tag |
| Push to any other branch, without a PR | – | – |

## 2. `ci.yml` (implemented)

### Job `tests`: pytest (Python 3.10, 3.12, 3.14)

| Step | What it does |
|---|---|
| Checkout | `persist-credentials: false`, so the token is not left in `.git/config` |
| Set up Python | Matrix version, with a pip download cache keyed on `pyproject.toml` |
| Install | `pip install -e ".[dev,era5,s5p,emissions]"`, exactly as in the README. All extras are needed: `tests/test_emissions.py` imports scipy. |
| Record versions | `pip freeze` → `resolved-requirements.txt`. `pyproject.toml` pins nothing, so this shows which versions a run actually tested. |
| Run tests | `pytest -ra --junitxml=pytest-report.xml`: the full suite, nothing skipped or deselected. `-ra` lists every failure, error and skip at the end of the log. |
| Test summary | [`pytest_summary.py`](../.github/scripts/pytest_summary.py) writes a table (passed, failed, errors, skipped, time) and the name and first message line of each failing test on the run page. It runs even when the tests fail. |
| Upload | Artifact `tests-py<version>`: the JUnit report and the resolved versions, kept 14 days |

Why these versions:

* **3.10** is the minimum declared in `pyproject.toml`. It reached end of
  life in October 2026, but as long as the project claims it, CI checks it.
  On 3.10, pip resolves older libraries (numpy 2.2, pandas 2.3, rasterio 1.4),
  so this job also covers the older end of the dependency range.
* **3.12** is the version inside the Docker image.
* **3.14** is the latest stable release (numpy 2.5, pandas 3.1, rasterio 1.5).

`fail-fast: false`: one failing version does not cancel the others, so you see
whether a failure depends on the Python version.

### Job `docker`: build and smoke tests

1. Build the image from the [`Dockerfile`](../Dockerfile) with Buildx. The
   image is **not pushed** (`push: false`, `load: true`). Layers are cached in
   the GitHub Actions cache (`type=gha`), so a code-only change rebuilds in
   seconds.
2. Run [`docker_smoke_test.sh`](../.github/scripts/docker_smoke_test.sh) on
   the image:

| # | Check | Catches |
|---|---|---|
| 1 | Default command prints `usage: orbitcu` | Broken entrypoint |
| 2 | `-h` of all 9 commands (`firms`, `optical`, `s5p`, `s5p-batch`, `era5`, `statusmap`, `sitemap`, `image-scores`, `so2-copper`) | Missing system libraries (for example libexpat) or Python dependencies |
| 3 | Runs as UID 10001 | Image running as root |
| 4 | Registry loads from `/app/data/registry` | Broken editable install (`REPO_ROOT`) |
| 5 | `firms` without a key exits non-zero | Silent misconfiguration |
| 6 | PID 1 is tini, and `docker stop` gives exit 143 | Lost SIGTERM handling (exit 137) |
| 7 | `statusmap --no-download` with a read-only root filesystem writes to `/work` | Writes outside `/work` |
| 8 | No `*.tif`, `*.nc`, `*.parquet`, `.env*` or `rclone.conf` in the image | Data or secrets in the image |
| 9 | The full pytest suite inside the image (pytest is installed in a throwaway container) | Breakage with the pinned versions of `docker/requirements.lock` |

3. Run [`test_storage_roundtrip.sh`](../infra/storage/test_storage_roundtrip.sh)
   (Phase 6). It starts Azurite, the local Azure Blob emulator, and checks the
   durable-storage adapter end to end: upload, loss of the local copy and
   restore, no duplicates, kept versions, nothing deleted, damaged files
   excluded, a no-delete SAS, the first run on empty storage and the run lock
   never stored, and the backup to a second storage followed by the loss of
   the whole primary (Phase 10). 37 checks, no cloud account, no secret
   ([STORAGE.md](STORAGE.md) §10). Because `docker-publish.yml` calls
   `ci.yml`, an image is never published if the storage test fails.
4. Run [`test_scripts.sh`](../infra/scripts/test_scripts.sh) (Phase 8): the
   daily and backfill scripts with a fake `orbitcu` command. It covers dates,
   independent steps, partial failures, the empty-month guard, the lock,
   SIGTERM, the webhook and log redaction: 29 checks
   ([OPERATIONS.md](OPERATIONS.md) §2.5).

### Job `security` (Phase 9)

| Step | What it checks |
|---|---|
| gitleaks v8.30.1 (pinned, SHA-256 verified) on the **whole history** (`fetch-depth: 0`) | No secret in any commit; findings are printed redacted ([`.gitleaks.toml`](../.gitleaks.toml) allows only the known fake test values) |
| Tracked-file check | No `.env`, `rclone.conf`, kubeconfig, private key or service-account file is tracked |
| [`check_workflow_policy.py`](../.github/scripts/check_workflow_policy.py) | The workflows' own security rules: read-only permissions, `packages: write` only for publishing, no `pull_request_target`, SHA-pinned actions, `GITHUB_TOKEN` only, `persist-credentials: false` |

Details and test results: [SECURITY.md](SECURITY.md) §4.

This job also checks, on a normal network, the `apt-get install libexpat1
tini` line that could not run in the authoring sandbox
([DOCKER.md](DOCKER.md) §6).

### Security of the workflow

| Rule | How |
|---|---|
| Least privilege | `permissions: contents: read` for the whole workflow; no job asks for more |
| No secrets in PR workflows | The workflow uses **no secret at all**: the tests are offline, and the image is neither pushed nor signed here. Fork PRs get a read-only token anyway. |
| No `pull_request_target` | Not used, so code from a PR never runs with write access |
| Pinned actions | Every third-party action is pinned to a **full commit SHA**, with the version in a comment (§5) |
| Token not persisted | `persist-credentials: false` on every checkout |
| Bounded runs | `timeout-minutes` on every job (20 and 30 min); a newer push cancels the outdated run of the same PR or branch (`concurrency`) |

### If CI fails

1. Open the run: **Actions → CI → the failed run**. The **Summary** page shows
   the test table for each Python version and lists the failing tests.
2. Open the failed step's log for the full traceback. `pytest -ra` repeats
   the short failure list at the end.
3. Download the `tests-py<version>` artifact to see the exact library versions
   of that run (`resolved-requirements.txt`). Compare it with a run that
   passed to spot a dependency upgrade.
4. Decide whether the failure is **pre-existing** (it also fails on
   `developpement` without your change) or **caused by the change**. Run the
   same command locally: `pip install -e ".[dev,era5,s5p,emissions]"` and
   `pytest -ra`.
5. Never skip, delete or weaken a test to make CI green. Fix the code, or pin
   the dependency that broke and report it to the team.

To reproduce the Docker job locally:

```bash
docker build -t orbitcu:ci .
```

```bash
bash .github/scripts/docker_smoke_test.sh orbitcu:ci
```

## 3. Cost

GitHub-hosted runners are **free for public repositories**. For a private
repository, GitHub Free includes a monthly quota of Linux minutes (check the
current figure in the GitHub billing settings). **The repository is public**,
so Actions minutes cost nothing. The first run took about 1 minute per test
job and 2 minutes for the Docker job. A push to `main` runs the CI twice
(once on its own, once inside the publish workflow). That costs only time,
and it guarantees that the published commit itself was tested. GHCR storage
and bandwidth are free for public packages.

## 4. Image publishing to GHCR (implemented, Phase 5)

File: [`.github/workflows/docker-publish.yml`](../.github/workflows/docker-publish.yml).

### Jobs

| Job | When | Permissions | What it does |
|---|---|---|---|
| `ci` | Push to `main`, tag, manual run | `contents: read` | Calls `ci.yml` (`workflow_call`): the **same** tests on Python 3.10/3.12/3.14 and the same Docker smoke tests |
| `publish` | Only if `ci` passed **and** the ref is `main` or a `v*` tag | `contents: read`, **`packages: write`** (this job only) | See the steps below |
| `dry-run` | Pull requests that touch the image or this workflow | `contents: read` | Same build settings and tag calculation, **nothing pushed, no login**; checks that the version guard works and that no `latest` tag would be created |

`publish` steps:

1. Image name `ghcr.io/<owner, lowercase>/orbitcu`. For this repository that
   is `ghcr.io/robindemclu/orbitcu`. A fork publishes into its own owner's
   namespace, never into this one.
2. **Tag guard** (releases only):
   [`check_release_version.py`](../.github/scripts/check_release_version.py)
   refuses a tag `vX.Y.Z` unless `pyproject.toml` says `version = "X.Y.Z"`.
3. Tags from `docker/metadata-action` (table below), with `latest=false`. The
   action's default `latest=auto` would add `latest` to every release.
4. Log in to `ghcr.io` with the built-in **`GITHUB_TOKEN`**. No personal
   token and no stored secret are involved.
5. Build `linux/amd64` and push, with a **provenance attestation**
   (`mode=max`) and an **SBOM** attached to the image. The layer cache is
   shared with `ci.yml`.
6. **Verify what was pushed:** pull it back **by digest** and run the smoke
   tests on it (checks 1–8; the test suite already ran in the `ci` job).
7. **Kubernetes pull check:** log out and try an anonymous manifest read. If
   the package is private, the run shows a **warning** that explains how to
   make it public. It does not fail.
8. Job summary: the digest, all tags, whether anonymous pull works, and the
   immutable reference to deploy.

Protection against publishing untrusted or untested code:

* Pull requests **never** push. Fork PRs get a read-only token, and the
  `dry-run` job never logs in.
* `publish` runs only on `main` and on `v*` tags. A manual run from another
  branch runs the CI and skips publishing.
* `publish` `needs: ci`. A failing test on any Python version, or a failing
  smoke test, means no image.
* `concurrency: cancel-in-progress: false`. A publish is never cut off
  halfway; a newer push waits for it.

### Image naming convention

| Tag | Created by | Mutable? | Use |
|---|---|---|---|
| `ghcr.io/robindemclu/orbitcu:<40-char commit SHA>` | Every publish | **No** | **Deployments.** Kubernetes manifests and `kustomization.yaml` use this tag. |
| `ghcr.io/robindemclu/orbitcu:X.Y.Z` | Tag `vX.Y.Z` | No (by convention) | Releases |
| `ghcr.io/robindemclu/orbitcu:X.Y` | Tag `vX.Y.Z` | Moves to the newest patch release | Following a release line |
| `ghcr.io/robindemclu/orbitcu:main` | Push to `main` | Yes | Manual testing only, never in manifests |
| `latest` | **Never** | – | Not published, on purpose |

The digest (`sha256:...`) shown in the run summary identifies the image
content exactly. `image@sha256:...` can be used anywhere a tag can.

### How to make a release

1. On `developpement`, set `version = "X.Y.Z"` in `pyproject.toml`, merge into
   `main` through a PR, and wait for CI to pass.
2. Tag the merge commit on `main` and push the tag:

```bash
git tag -a v0.1.0 -m "OrbitCu 0.1.0"
```

```bash
git push origin v0.1.0
```

The publish workflow then creates `:<sha>`, `:0.1.0` and `:0.1`. A wrong tag
(for example `v0.2.0` while `pyproject.toml` says `0.1.0`) fails the guard
step, and nothing is published.

### After the first publish (once, by the repository owner `RobinDemClu`)

The first push creates the package `orbitcu` under the `RobinDemClu`
account, linked to this repository through the
`org.opencontainers.image.source` label, and **private by default**. Then:

1. Go to github.com/RobinDemClu → **Packages** → `orbitcu` → **Package
   settings** → **Change visibility** → **Public**. Only the owner can do
   this. The image contains only open-source code and the public registry
   CSVs, and the build already checks that no data or secret is inside.
2. The next publish run should report "Anonymous pull: yes". Or check it from
   any machine, with no login:

```bash
docker pull ghcr.io/robindemclu/orbitcu:<commit-sha>
```

If the package must stay private, Kubernetes needs a pull secret
([KUBERNETES.md](KUBERNETES.md#private-image) §4).

### Pull and run a published image

```bash
docker pull ghcr.io/robindemclu/orbitcu:<commit-sha>
```

```bash
docker run --rm --env-file .env -v "$PWD/work:/work" ghcr.io/robindemclu/orbitcu:<commit-sha> statusmap --months 3
```

Find the available tags under the repository's **Packages** sidebar, or in
the summary of each "Publish image" run.

### Inspect provenance and SBOM (optional)

```bash
docker buildx imagetools inspect ghcr.io/robindemclu/orbitcu:<commit-sha> --format "{{ json .Provenance }}"
```

```bash
docker buildx imagetools inspect ghcr.io/robindemclu/orbitcu:<commit-sha> --format "{{ json .SBOM }}"
```

### Retention

Every push to `main` adds one image version (about 1.2 GB uncompressed,
less in the registry because layers are stored compressed). Most layers are
shared between versions: a code-only change adds only the small top layers. GHCR keeps all versions; nothing is deleted
automatically. If cleanup is ever needed, delete **untagged** versions only,
from the package settings, and keep every SHA tag that a cluster has run.

### Limitations

* `linux/amd64` only. The team laptops and GitHub runners are x86-64. An ARM
  build (for example Apple Silicon or ARM cloud nodes) would need QEMU or ARM
  runners, and a check that every wheel exists for ARM.
* Not yet exercised for real: the first push to GHCR, the package link, and
  making it public. That happens when this workflow reaches `main` (§7).

## 5. Action versions and updates

| Action | Version | Commit SHA |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | v7.1.0 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| `actions/upload-artifact` | v7.0.2 | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |
| `docker/setup-buildx-action` | v4.4.1 | `f87e5991a6d7451dcb8d9637bfbc97413f497069` |
| `docker/build-push-action` | v7.4.0 | `c3c9e263c25d99ce0380d002d59b67737d91b0dc` |
| `docker/login-action` | v4.8.0 | `8aa5831fb8d48d8f76594c7ddde61ae58019f550` |
| `docker/metadata-action` | v6.2.0 | `dc802804100637a589fabce1cb79ff13a1411302` |

These were the latest releases on 29 November 2026. Each SHA was resolved
from the release tag with `git ls-remote` and matches the checked-out
release. All of them run on Node 24, which GitHub-hosted runners support.

A SHA pin cannot change behind the project's back, unlike a `@v7` tag, which
can be moved. In exchange, the pins have to be updated:
[`.github/dependabot.yml`](../.github/dependabot.yml) checks **monthly** and
opens **one grouped PR** into `developpement` (at most 3 open), with commit
prefix `CI`. That PR runs CI like any other; review the release notes and
merge it.

## 6. Recommended repository settings (manual, by a repo admin)

These are not stored in Git and have **not been changed**:

* **Branch protection on `main`** (and optionally `developpement`): Settings
  → Branches → add a rule → *Require status checks to pass*, then select
  `pytest (Python 3.10)`, `pytest (Python 3.12)`, `pytest (Python 3.14)` and
  `Docker build and smoke tests`. These names appear in the list only after
  the first CI run. Optionally also *Require a pull request before merging*.
* **Actions → General → Workflow permissions:** *Read repository contents
  and packages permissions*. Each workflow asks for more explicitly when
  needed (only the `publish` job: `packages: write`).
* **Package visibility:** after the first publish, the owner makes the
  `orbitcu` package public (§4).
* **Branch protection on `main` matters for publishing:** every push to
  `main` publishes an image, so require PRs with passing checks before
  merging into `main`.
* **Actions → General → Fork pull request workflows:** keep *Require approval
  for first-time contributors*.
* Do **not** add data-provider keys as GitHub Secrets. CI does not need them.
* Code security: enable secret scanning and push protection (free for public
  repositories).

## 7. Validation (29 November 2026)

### `ci.yml`: before the first GitHub run

| Check | Result |
|---|---|
| `ci.yml` against GitHub's workflow JSON schema (SchemaStore, Draft 7, `jsonschema`) | 0 errors. A deliberately broken copy (invalid permission value, misspelled `timeout-minutes`) was rejected with 2 errors, which shows the check works. |
| `dependabot.yml` against SchemaStore's `dependabot-2.0` schema | 0 errors |
| Every `uses:` pinned to a 40-character SHA | Yes (6 of 6) |
| Inputs used by each action exist in that release's `action.yml` | Yes, none deprecated |
| Permissions / secrets / `pull_request_target` | `contents: read` only / no secret referenced / not used |
| Test suite on Python **3.10.22** (official `python:3.10-bookworm` image) | **55 passed** (numpy 2.2.6, pandas 2.3.3, rasterio 1.4.4) |
| Test suite on Python **3.14.10** (`python:3.14-bookworm`) | **55 passed** (numpy 2.5.5, pandas 3.1.1, rasterio 1.5.2) |
| Test suite on Python 3.13.18 (authoring machine) | 55 passed |
| `pytest_summary.py` on the real report, on a report with 1 failure and 1 error, and on a missing report | Correct table, failing tests listed (with `\|` escaped), clear message when there is no report; always exit 0 |
| `docker_smoke_test.sh` on the current image | All checks passed, exit 0 (check 9 was run with the sandbox proxy: 55 passed) |
| `docker_smoke_test.sh` on a deliberately broken image (Phase 2 draft without libexpat and tini) | Failed as expected, exit 1: 3 commands crash on `-h`, PID 1 is python, SIGTERM gives exit 137 |
| **First real run on GitHub** (PR #15, run 46269577432, `ubuntu24` runner image 20261122) | **All 4 checks passed:** `pytest (Python 3.10)`, `(3.12)`, `(3.14)` and `Docker build and smoke tests`. The Docker log shows the image built with the real `apt-get install libexpat1 tini` line (the part the sandbox could not run), all smoke checks PASS, and **55 passed** inside the image. |

### `docker-publish.yml` (Phase 5)

| Check | Result |
|---|---|
| Against GitHub's workflow JSON schema | 0 errors; `ci.yml` still 0 errors with the new `workflow_call` trigger |
| Pinned actions | All 9 third-party `uses:` pinned to a full SHA. The 10th is the local `./.github/workflows/ci.yml` (same repository, cannot be pinned). |
| Inputs and outputs used (`flavor`, `platforms`, `provenance`, `sbom`, `digest`, `tags`, `labels`) | Exist in the pinned releases' `action.yml` |
| Permissions | Workflow `contents: read`; `packages: write` on `publish` only; the only secret is the built-in `GITHUB_TOKEN`, used only by `publish` |
| Which jobs run for each event | PR: dry run only. Push to `main` / tag: CI, then publish. Manual run on another branch: CI only, no publish. |
| `check_release_version.py` | `v0.1.0`: exit 0; `v0.2.0`: exit 1 with a clear message; no argument: exit 2 |
| Verify step, against a local registry (`registry:2`) | Push, pull by digest, smoke tests on `image@sha256:...`: all passed. The anonymous-read probe answers "public" for an existing image and takes the warning branch otherwise. |
| A bug found while reviewing | `! cmd` under `bash -e` never fails a step; replaced by an explicit `if ...; then exit 1; fi` |
| Real push to GHCR, package creation, visibility | **Not done.** It happens on the first push to `main` after merge, and cannot be tested from a PR. |

Not covered by CI (on purpose or not yet): real downloads from NASA FIRMS,
Planetary Computer and CDS (they need keys, network, and quota); Kubernetes
Windows runners (the team works on Windows 11
laptops, but the image and the cluster are Linux).

## 8. Continuous deployment

There is **no automatic deployment to a cluster**, on purpose. The cluster is
a laptop (Kind) or a student VM that GitHub cannot reach safely. Deployment
is a manual, reviewed step, done after Phase 5 and Phase 7:

```bash
cd infra/kubernetes
```

```bash
kustomize edit set image ghcr.io/robindemclu/orbitcu=ghcr.io/robindemclu/orbitcu:<commit-sha>
```

```bash
kubectl apply -k .
```

Commit the changed `kustomization.yaml`, so that Git always records which
image runs.
