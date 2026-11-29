# OrbitCu — CI/CD with GitHub Actions

> **Status:**
> * **CI: implemented (Phase 4).** [`.github/workflows/ci.yml`](../.github/workflows/ci.yml),
>   with its helper scripts in [`.github/scripts/`](../.github/scripts/) and
>   Dependabot for action updates ([`.github/dependabot.yml`](../.github/dependabot.yml)).
>   Everything was validated locally (§7). **It has not run on GitHub yet:**
>   the first run happens when this branch's pull request is opened or
>   updated.
> * **Image publishing to GHCR: planned (Phase 5)**, §4. No image is published.
> * **Kubernetes manifest validation: planned (Phase 7)**, together with the
>   manifests themselves.

## 1. Overview

```
 PR → developpement / main          push → developpement / main       (Phase 5) push → main / tag v*.*.*
            │                                  │                                  │
            ▼                                  ▼                                  ▼
   ┌───────────────── ci.yml ──────────────────────────┐              docker-publish.yml
   │ tests   pytest on Python 3.10, 3.12, 3.14          │              build + push to GHCR
   │ docker  build image (no push) + smoke tests        │              ghcr.io/robindemclu/orbitcu:<sha>
   └────────────────────────────────────────────────────┘
```

| Trigger | Runs |
|---|---|
| Pull request into `developpement` or `main` (including from forks) | `ci.yml` |
| Push to `developpement` or `main` (including merges) | `ci.yml` |
| Manual run (Actions tab → CI → *Run workflow*) | `ci.yml` |
| Push to any other branch, without a PR | Nothing (open a PR to get CI) |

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
current figure in the GitHub billing settings). One CI run uses 4 jobs: 3
test jobs of a few minutes each, plus the Docker job, which is longer on a cold
cache. Runs cancelled by `concurrency` stop consuming minutes.

## 4. Image publishing (planned, Phase 5)

Planned file: `.github/workflows/docker-publish.yml`. The action versions
below were checked on 29 November 2026 (inputs verified against each
release's `action.yml`).

```yaml
name: Publish image

on:
  push:
    branches: [main]
    tags: ["v*.*.*"]
  workflow_dispatch:

permissions:
  contents: read

jobs:
  publish:
    # manual runs only from main or a release tag, never from other branches
    if: github.ref == 'refs/heads/main' || startsWith(github.ref, 'refs/tags/v')
    runs-on: ubuntu-24.04
    timeout-minutes: 30
    permissions:
      contents: read
      packages: write
    env:
      IMAGE: ghcr.io/robindemclu/orbitcu
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - uses: docker/setup-buildx-action@f87e5991a6d7451dcb8d9637bfbc97413f497069 # v4.4.1
      - uses: docker/login-action@8aa5831fb8d48d8f76594c7ddde61ae58019f550 # v4.8.0
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}
      - id: meta
        uses: docker/metadata-action@dc802804100637a589fabce1cb79ff13a1411302 # v6.2.0
        with:
          images: ${{ env.IMAGE }}
          tags: |
            type=sha,format=long,prefix=
            type=semver,pattern={{version}}
            type=semver,pattern={{major}}.{{minor}}
            type=raw,value=main,enable=${{ github.ref == 'refs/heads/main' }}
      - uses: docker/build-push-action@c3c9e263c25d99ce0380d002d59b67737d91b0dc # v7.4.0
        with:
          context: .
          push: true
          tags: ${{ steps.meta.outputs.tags }}
          labels: ${{ steps.meta.outputs.labels }}
          provenance: true
```

To be decided in Phase 5: whether to publish only after `ci.yml` has passed
on the same commit (for example with branch protection on `main`, so that
only tested commits reach it, or with a `workflow_run` trigger).

### Image naming convention

| Tag | When | Mutable? | Use |
|---|---|---|---|
| `ghcr.io/robindemclu/orbitcu:<40-char commit SHA>` | Every publish | No | **Deployments** (in `kustomization.yaml`) |
| `ghcr.io/robindemclu/orbitcu:1.2.3`, `:1.2` | Git tag `v1.2.3` | `1.2` moves | Releases |
| `ghcr.io/robindemclu/orbitcu:main` | Push to `main` | Yes | Manual testing only |

No `latest` tag, on purpose. GHCR names are lowercase (`robindemclu`). The
first publish creates a **private** package. A repository admin can make it
public (Packages → orbitcu → Package settings) so that Kubernetes pulls it
without credentials ([KUBERNETES.md](KUBERNETES.md) §5.4).

## 5. Action versions and updates

| Action | Version | Commit SHA |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | v7.1.0 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| `actions/upload-artifact` | v7.0.2 | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |
| `docker/setup-buildx-action` | v4.4.1 | `f87e5991a6d7451dcb8d9637bfbc97413f497069` |
| `docker/build-push-action` | v7.4.0 | `c3c9e263c25d99ce0380d002d59b67737d91b0dc` |
| `docker/login-action` (Phase 5) | v4.8.0 | `8aa5831fb8d48d8f76594c7ddde61ae58019f550` |
| `docker/metadata-action` (Phase 5) | v6.2.0 | `dc802804100637a589fabce1cb79ff13a1411302` |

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
  needed (Phase 5: `packages: write`).
* **Actions → General → Fork pull request workflows:** keep *Require approval
  for first-time contributors*.
* Do **not** add data-provider keys as GitHub Secrets. CI does not need them.
* Code security: enable secret scanning and push protection (free for public
  repositories).

## 7. Validation done before the first GitHub run (29 November 2026)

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
| A real run on GitHub's runners | **Not done yet.** It happens with this branch's PR. |

Not covered by CI (on purpose or not yet): real downloads from NASA FIRMS,
Planetary Computer and CDS (they need keys, network, and quota); Kubernetes
manifests (Phase 7); Windows runners (the team works on Windows 11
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
