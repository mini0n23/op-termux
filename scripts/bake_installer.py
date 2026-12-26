#!/usr/bin/env python3
"""Bake the GitHub repository name into ./install.sh (repository root) so the install command is short:

    curl -fsSL https://github.com/OWNER/REPO/raw/main/install.sh | sh

The Sync root installer workflow runs this on every push to main with the real repository name. Locally you can run:

    python scripts/bake_installer.py OWNER/REPO

The installer itself is maintained in installer/install.sh (with __REPO__ as the placeholder).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "installer" / "install.sh"
OUTPUT = ROOT / "install.sh"
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def git_origin_repo() -> str | None:
    result = subprocess.run(["git", "-C", str(ROOT), "config", "--get", "remote.origin.url"], capture_output=True, text=True)
    url = result.stdout.strip()
    for prefix in ("https://github.com/", "git@github.com:", "ssh://git@github.com/"):
        if url.startswith(prefix):
            repo = url[len(prefix) :]
            return repo[:-4] if repo.endswith(".git") else repo
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repo", nargs="?", help="GitHub repository as OWNER/REPO (default: OPENCODE_TERMUX_REPO or git origin)")
    args = parser.parse_args()

    repo = args.repo or os.environ.get("OPENCODE_TERMUX_REPO") or git_origin_repo()
    if not repo or not REPO_RE.match(repo):
        print("usage: python3 scripts/bake_installer.py OWNER/REPO", file=sys.stderr)
        return 2

    template = TEMPLATE.read_text(encoding="utf-8").replace("\r\n", "\n")
    baked = template.replace("__REPO__", repo)
    if "__REPO__" in baked:
        print("internal error: placeholder left in installer", file=sys.stderr)
        return 1
    OUTPUT.write_text(baked, encoding="utf-8", newline="\n")
    OUTPUT.chmod(0o755)
    print(f"baked {OUTPUT} for {repo}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
