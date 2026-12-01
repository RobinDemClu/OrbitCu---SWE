"""Check the security rules of the GitHub Actions workflows (docs/SECURITY.md, docs/CI_CD.md).

    python .github/scripts/check_workflow_policy.py .github/workflows/*.yml

Rules:
  1. a top-level `permissions:` block exists and is read-only (`contents: read` at most);
  2. no `write-all` / `read-all` anywhere;
  3. `packages: write` only in the job named `publish` of docker-publish.yml;
  4. no `pull_request_target` trigger (it runs PR code with write access and secrets);
  5. every third-party action is pinned to a full 40-character commit SHA
     (local reusable workflows `./...` are allowed);
  6. the only secret used is the built-in GITHUB_TOKEN, and only in the publish job;
  7. every `actions/checkout` sets `persist-credentials: false`.
Exit code 1 with one line per violation. Needs PyYAML.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

SHA = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def check(path: Path) -> list[str]:
    errs: list[str] = []
    text = path.read_text(encoding="utf-8")
    wf = yaml.safe_load(text)
    on = wf.get(True, wf.get("on")) or {}
    name = path.name

    top = wf.get("permissions")
    if not isinstance(top, dict):
        errs.append(f"{name}: no top-level permissions block (defaults may grant write access)")
    elif any(v != "read" for v in top.values()) or set(top) - {"contents"}:
        errs.append(f"{name}: top-level permissions must be at most 'contents: read', got {top}")
    if re.search(r"\b(write-all|read-all)\b", text):
        errs.append(f"{name}: uses write-all/read-all")
    if "pull_request_target" in (on if isinstance(on, dict) else {}) or "pull_request_target" in str(on):
        errs.append(f"{name}: pull_request_target trigger is not allowed")

    for job_id, job in (wf.get("jobs") or {}).items():
        perms = job.get("permissions") or {}
        if not isinstance(perms, dict):
            errs.append(f"{name}:{job_id}: permissions must be a mapping, got {perms!r}")
            perms = {}
        for scope, level in perms.items():
            if level == "write" and not (scope == "packages" and job_id == "publish" and name == "docker-publish.yml"):
                errs.append(f"{name}:{job_id}: '{scope}: write' is not allowed here")
        uses = job.get("uses")
        if uses and not uses.startswith("./"):
            if not SHA.match(uses):
                errs.append(f"{name}:{job_id}: reusable workflow not pinned to a SHA: {uses}")
        for i, step in enumerate(job.get("steps") or []):
            u = step.get("uses")
            if u:
                if not u.startswith("./") and not SHA.match(u):
                    errs.append(f"{name}:{job_id}: step {i} action not pinned to a full SHA: {u}")
                if u.startswith("actions/checkout@") and (step.get("with") or {}).get("persist-credentials") is not False:
                    errs.append(f"{name}:{job_id}: actions/checkout without persist-credentials: false")
        job_text = yaml.safe_dump(job)
        for secret in set(re.findall(r"secrets\.(\w+)", job_text)):
            if secret != "GITHUB_TOKEN" or not (job_id == "publish" and name == "docker-publish.yml"):
                errs.append(f"{name}:{job_id}: uses secrets.{secret} (only GITHUB_TOKEN, only in the publish job)")
    return errs


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv[1:]]
    if not files:
        print("usage: check_workflow_policy.py WORKFLOW.yml ...", file=sys.stderr)
        return 2
    errs = [e for f in files for e in check(f)]
    for e in errs:
        print("POLICY VIOLATION", e)
    if not errs:
        print(f"workflow policy OK ({len(files)} files)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
