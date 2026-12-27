#!/usr/bin/env python3
"""Check whether a newer stable OpenCode release exists upstream and (optionally) bump upstream.lock.json.

`--update` only bumps the lock when the new upstream release still uses the exact component versions this build's
patches and pins were written for (Bun, OpenTUI, @opencode/pty, bun-pty, Ghostty). If any of those moved, the script
exits with code 4 and explains what must be refreshed, so automation never silently builds against unreviewed pins.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LOCK_PATH, load_lock, log  # noqa: E402

UPSTREAM_REPO = "anomalyco/opencode"


def http_get(url: str) -> bytes:
    headers = {"User-Agent": "opencode-termux-build", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and "api.github.com" in url:
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60).read()


def latest_release() -> dict:
    releases = json.loads(http_get(f"https://api.github.com/repos/{UPSTREAM_REPO}/releases?per_page=20"))
    for release in releases:
        if not release.get("draft") and not release.get("prerelease") and re.match(r"^v\d+\.\d+\.\d+$", release.get("tag_name", "")):
            return release
    raise SystemExit("no stable upstream release found")


def tag_commit(tag: str) -> str:
    out = subprocess.run(
        ["git", "ls-remote", f"https://github.com/{UPSTREAM_REPO}.git", f"refs/tags/{tag}^{{}}", f"refs/tags/{tag}"],
        capture_output=True, text=True, check=True,
    ).stdout
    peeled = None
    direct = None
    for line in out.splitlines():
        sha, ref = line.split()
        if ref.endswith("^{}"):
            peeled = sha
        else:
            direct = sha
    commit = peeled or direct
    if not commit:
        raise SystemExit(f"could not resolve tag {tag}")
    return commit


def compatibility(lock: dict, commit: str) -> list[str]:
    """Compare the component pins embedded in upstream's tree at `commit` against our lock."""
    problems: list[str] = []

    def raw(path: str) -> str:
        return http_get(f"https://raw.githubusercontent.com/{UPSTREAM_REPO}/{commit}/{path}").decode("utf-8")

    root_pkg = json.loads(raw("package.json"))
    bun = (root_pkg.get("packageManager") or "").split("@")[-1]
    if bun != lock["bun"]["version"]:
        problems.append(f"Bun: upstream uses {bun}, lock pins {lock['bun']['version']}")
    opentui = (root_pkg.get("workspaces", {}).get("catalog", {}) or {}).get("@opentui/core")
    if opentui != lock["opentui"]["version"]:
        problems.append(f"OpenTUI: upstream uses {opentui}, lock pins {lock['opentui']['version']} (refresh opentui patch + node_modules anchors)")
    cli_pkg = json.loads(raw("packages/cli/package.json"))
    pty = cli_pkg.get("dependencies", {}).get("@opencode/pty")
    if pty != lock["opencode_pty"]["version"]:
        problems.append(f"@opencode/pty: upstream uses {pty}, lock pins {lock['opencode_pty']['version']}")
    core_pkg = json.loads(raw("packages/core/package.json"))
    bun_pty = core_pkg.get("dependencies", {}).get("bun-pty")
    if bun_pty != lock["bun_pty"]["version"]:
        problems.append(f"bun-pty: upstream uses {bun_pty}, lock pins {lock['bun_pty']['version']}")
    cargo = raw("packages/process-daemon/Cargo.toml")
    crate_version = re.search(r'(?m)^version\s*=\s*"([^"]+)"', cargo)
    if not crate_version or crate_version.group(1) != lock["opencode_pty"]["version"]:
        problems.append(f"process-daemon crate version: upstream has {crate_version.group(1) if crate_version else '?'}, lock pins {lock['opencode_pty']['version']}")
    ghostty = raw("packages/process-daemon/ghostty-revision").strip()
    if ghostty != lock["ghostty"]["commit"]:
        problems.append(f"Ghostty: upstream uses {ghostty}, lock pins {lock['ghostty']['commit']} (refresh ghostty patch if needed)")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--update", action="store_true", help="bump upstream.lock.json when the new release is compatible")
    args = parser.parse_args()

    lock = load_lock()
    release = latest_release()
    tag = release["tag_name"]
    version = tag.lstrip("v")
    log(f"current lock: {lock['upstream']['tag']} ({lock['upstream']['commit'][:12]}) | upstream latest: {tag}")
    output = os.environ.get("GITHUB_OUTPUT")

    def emit(key: str, value: str) -> None:
        print(f"{key}={value}")
        if output:
            with open(output, "a", encoding="utf-8") as fh:
                fh.write(f"{key}={value}\n")

    if tag == lock["upstream"]["tag"] or version == lock["upstream"]["version"]:
        log("up to date")
        emit("update_available", "false")
        emit("changed", "false")
        return 0
    log(f"new upstream release available: {tag}")
    emit("update_available", "true")
    emit("upstream_tag", tag)
    if not args.update:
        emit("changed", "false")
        return 0

    commit = tag_commit(tag)
    problems = compatibility(lock, commit)
    if problems:
        print("cannot auto-update: upstream component pins changed:", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("Refresh the affected pins/patches in upstream.lock.json and patches/, then rerun.", file=sys.stderr)
        emit("changed", "false")
        return 4

    lock["upstream"] = {"repo": UPSTREAM_REPO, "tag": tag, "version": version, "commit": commit}
    lock["release"]["version"] = f"{version}-termux.1"
    LOCK_PATH.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
    log(f"updated lock to {tag} ({commit}); release version {lock['release']['version']}")
    emit("changed", "true")
    emit("release_version", lock["release"]["version"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
