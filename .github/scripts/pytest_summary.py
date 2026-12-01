"""Write a readable summary of a pytest JUnit XML report.

Used by .github/workflows/ci.yml so that failures are listed on the workflow
run page (GitHub "job summary") without opening the raw logs.

    python .github/scripts/pytest_summary.py pytest-report.xml "Python 3.12"

The summary is appended to $GITHUB_STEP_SUMMARY when it is set, and printed
otherwise. Standard library only. Exit code 0 in all cases: the pytest step
itself decides whether the job fails.
"""
from __future__ import annotations

import os
import sys
import xml.etree.ElementTree as ET


def summarise(path: str, title: str) -> str:
    if not os.path.exists(path):
        return f"### Tests: {title}\n\n:x: No report found (`{path}`): pytest did not run or crashed before writing it.\n"
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
    total = sum(int(s.get("tests", 0)) for s in suites)
    failures = sum(int(s.get("failures", 0)) for s in suites)
    errors = sum(int(s.get("errors", 0)) for s in suites)
    skipped = sum(int(s.get("skipped", 0)) for s in suites)
    seconds = sum(float(s.get("time", 0) or 0) for s in suites)
    passed = total - failures - errors - skipped
    icon = ":white_check_mark:" if failures + errors == 0 else ":x:"
    lines = [
        f"### {icon} Tests: {title}",
        "",
        "| Passed | Failed | Errors | Skipped | Total | Time |",
        "|---:|---:|---:|---:|---:|---:|",
        f"| {passed} | {failures} | {errors} | {skipped} | {total} | {seconds:.1f} s |",
        "",
    ]
    bad = []
    for case in root.iter("testcase"):
        for kind in ("failure", "error"):
            node = case.find(kind)
            if node is not None:
                name = f"{case.get('classname', '')}::{case.get('name', '')}"
                msg = (node.get("message") or "").strip().splitlines()
                bad.append((kind, name, msg[0][:200] if msg else ""))
    if bad:
        lines += ["| Kind | Test | Message |", "|---|---|---|"]
        for kind, name, msg in bad:
            msg = msg.replace("|", "\\|")
            lines.append(f"| {kind} | `{name}` | {msg} |")
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    path = argv[1] if len(argv) > 1 else "pytest-report.xml"
    title = argv[2] if len(argv) > 2 else "pytest"
    text = summarise(path, title)
    out = os.environ.get("GITHUB_STEP_SUMMARY")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(text)
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
