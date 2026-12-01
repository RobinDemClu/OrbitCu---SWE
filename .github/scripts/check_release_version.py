"""Check that a release tag matches the package version in pyproject.toml.

Used by .github/workflows/docker-publish.yml before publishing a release
image, so that `ghcr.io/<owner>/orbitcu:1.2.3` always contains orbitcu 1.2.3.

    python .github/scripts/check_release_version.py v0.1.0

Exit code 0 when the tag is `v<version>`, 1 otherwise. Python 3.11+
(tomllib), standard library only.
"""
from __future__ import annotations

import sys
import tomllib
from pathlib import Path


def package_version(pyproject: Path) -> str:
    with pyproject.open("rb") as fh:
        return tomllib.load(fh)["project"]["version"]


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: check_release_version.py <tag>", file=sys.stderr)
        return 2
    tag = argv[1]
    root = Path(__file__).resolve().parents[2]
    version = package_version(root / "pyproject.toml")
    if tag == f"v{version}":
        print(f"OK: tag {tag} matches pyproject.toml version {version}")
        return 0
    print(f"ERROR: tag {tag} does not match pyproject.toml version {version} "
          f"(expected tag v{version}). Bump [project].version first, or fix the tag.",
          file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
