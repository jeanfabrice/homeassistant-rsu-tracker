"""Prepare a release: set the manifest version, commit and tag. Push nothing.

Usage::

    python scripts/release.py 1.2.0          # or 1.2.0-beta1, 1.2.0-rc1
    python scripts/release.py 1.2.0 --dry-run

Then push the branch and the tag yourself::

    git push origin main v1.2.0

The tag push starts ``.github/workflows/release.yml``, which checks that the
tag matches ``manifest.json`` and creates the GitHub release that the Marketplace offers.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "custom_components" / "rsu_tracker" / "manifest.json"
BRANCH = "main"

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(-(alpha|beta|rc)\d+)?$")
MANIFEST_VERSION_RE = re.compile(r'("version"\s*:\s*")([^"]*)(")')


def git(*args: str) -> str:
    """Run a git command in the repository and return its output."""
    result = subprocess.run(
        ["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result.stdout.strip()


def fail(message: str) -> None:
    """Stop with an error message."""
    sys.exit(f"error: {message}")


def set_version(text: str, version: str) -> str:
    """Replace the version in the manifest text, keeping its formatting."""
    new_text, count = MANIFEST_VERSION_RE.subn(rf"\g<1>{version}\g<3>", text)
    if count != 1:
        fail(f"expected one version field in {MANIFEST.name}, found {count}")
    if json.loads(new_text)["version"] != version:
        fail("the version was not written as expected")
    return new_text


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("version", help="X.Y.Z, optionally -alphaN, -betaN or -rcN")
    parser.add_argument(
        "--dry-run", action="store_true", help="check only, change nothing"
    )
    args = parser.parse_args()
    version: str = args.version.removeprefix("v")
    tag = f"v{version}"

    if not VERSION_RE.match(version):
        fail(f"invalid version {version!r}: expected X.Y.Z or X.Y.Z-betaN")
    if (branch := git("branch", "--show-current")) != BRANCH:
        fail(f"releases are made from {BRANCH}, current branch is {branch!r}")
    if git("status", "--porcelain"):
        fail("the working tree has uncommitted changes")
    if git("tag", "--list", tag):
        fail(f"tag {tag} already exists")

    text = MANIFEST.read_text(encoding="utf-8")
    current = json.loads(text)["version"]
    if current == version:
        fail(f"{MANIFEST.name} is already at {version}")
    new_text = set_version(text, version)

    if args.dry_run:
        print(f"OK: would set {current} -> {version}, commit and tag {tag}")
        return

    MANIFEST.write_text(new_text, encoding="utf-8")
    git("add", str(MANIFEST))
    git("commit", "-m", f"Release {version}")
    git("tag", "-a", tag, "-m", f"Release {version}")
    print(f"{current} -> {version}, committed and tagged {tag} (nothing pushed).")
    print(f"To publish: git push origin {BRANCH} {tag}")


if __name__ == "__main__":
    main()
