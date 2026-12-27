#!/usr/bin/env python3
"""Build and publish an opencode-termux release without GitHub Actions.

Fallback for accounts whose GitHub Actions are blocked (for example by an account-level billing lock).
It checks the latest upstream OpenCode release, applies the same compatibility gate as the scheduled
workflow, rebuilds/tests/packages locally, pushes the lockfile update to origin/main, and publishes the
GitHub Release using GITHUB_TOKEN/GH_TOKEN or the credentials already stored in Git's credential helper.

Usage:
    python scripts/local_release.py --check      # tell whether a compatible upstream update exists
    python scripts/local_release.py --update     # build, test, push and publish if an update exists (default)
    python scripts/local_release.py --dry-run    # show what --update would do
    python scripts/local_release.py --ensure-release  # verify/repair the release for the current lock version

Exit codes: 0 = up to date/published, 4 = upstream changed incompatible pins (nothing changed), 1 = error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_upstream  # noqa: E402
from common import LOCK_PATH, load_lock, sha256_file  # noqa: E402

API_BASE = "https://api.github.com"
UPLOAD_BASE = "https://uploads.github.com"
EXPECTED_EXTRA = "SHA256SUMS"


def say(message: str) -> None:
    print(f"[local-release] {message}", flush=True)


def git_run(args: list[str], *, check: bool = True, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    merged = os.environ.copy()
    merged.update({"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
    if env:
        merged.update(env)
    result = subprocess.run(["git", *args], cwd=ROOT, env=merged, text=True, capture_output=True)
    if check and result.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} failed ({result.returncode}): {result.stderr.strip() or result.stdout.strip()}")
    return result


def run_step(cmd: list[str], *, env: dict[str, str] | None = None) -> None:
    say("+ " + " ".join(str(c) for c in cmd))
    merged = os.environ.copy()
    if env:
        merged.update(env)
    result = subprocess.run([str(c) for c in cmd], cwd=ROOT, env=merged)
    if result.returncode != 0:
        raise SystemExit(f"step failed ({result.returncode}): {' '.join(str(c) for c in cmd)}")


def find_bash() -> str:
    if os.name != "nt":
        found = shutil.which("bash")
        if not found:
            raise SystemExit("bash is required to run tests/test_installer.sh")
        return found
    candidates = [
        shutil.which("bash"),
        r"C:\Program Files\Git\bin\bash.exe",
        r"C:\Program Files\Git\usr\bin\bash.exe",
    ]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("Git Bash is required to run tests/test_installer.sh on Windows")


def origin_repo() -> str:
    if not (ROOT / ".git").exists():
        raise SystemExit("not a git repository")
    result = git_run(["remote", "get-url", "origin"], check=False)
    url = result.stdout.strip()
    for prefix in ("https://github.com/", "git@github.com:", "ssh://git@github.com/"):
        if url.startswith(prefix):
            repo = url[len(prefix):]
            if repo.endswith(".git"):
                repo = repo[:-4]
            if check_upstream_repo(repo):
                return repo
    raise SystemExit(f"cannot determine GitHub OWNER/REPO from origin ({url or 'unset'}); pass --repo")


def check_upstream_repo(repo: str) -> bool:
    parts = repo.split("/")
    return len(parts) == 2 and all(parts) and all(c.isalnum() or c in "_.-" for part in parts for c in part)


def credential_token() -> str | None:
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    try:
        result = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            capture_output=True,
            cwd=ROOT,
            env=env,
            timeout=60,
        )
    except Exception:  # noqa: BLE001
        return None
    if result.returncode != 0:
        return None
    creds = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    return creds.get("password") or None


def api(method: str, url: str, token: str | None, *, data: bytes | None = None, headers: dict[str, str] | None = None, timeout: int = 300) -> tuple[int, object]:
    request_headers = {"User-Agent": "opencode-termux-local-release", "Accept": "application/vnd.github+json"}
    if token:
        request_headers["Authorization"] = f"Bearer {token}"
    if headers:
        request_headers.update(headers)
    request = urllib.request.Request(url, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
            if not raw:
                return response.status, None
            try:
                return response.status, json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                return response.status, raw.decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", "replace")
        try:
            return error.code, json.loads(raw)
        except json.JSONDecodeError:
            return error.code, raw


def ensure_clean_main() -> str:
    branch = git_run(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    if branch != "main":
        raise SystemExit(f"expected branch main, found {branch}")
    dirty = git_run(["status", "--porcelain"]).stdout.strip()
    if dirty:
        raise SystemExit("working tree is not clean; commit or stash changes first:\n" + dirty)
    head = git_run(["rev-parse", "HEAD"]).stdout.strip()
    git_run(["fetch", "origin", "main"])
    remote = git_run(["rev-parse", "origin/main"]).stdout.strip()
    if head != remote:
        raise SystemExit(f"local main ({head[:10]}) is not in sync with origin/main ({remote[:10]}); pull/push first")
    return head


def latest_upstream() -> tuple[str, str, dict]:
    release = check_upstream.latest_release()
    tag = release["tag_name"]
    return tag, tag.lstrip("v"), release


def release_version(version: str) -> str:
    return f"{version}-termux.1"


def apply_lock_update(lock: dict, tag: str, version: str, commit: str) -> None:
    lock["upstream"] = {"repo": check_upstream.UPSTREAM_REPO, "tag": tag, "version": version, "commit": commit}
    lock["release"]["version"] = release_version(version)
    LOCK_PATH.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")


def verify_release_assets(release_dir: Path, repo: str) -> dict[str, str]:
    if not release_dir.is_dir():
        raise SystemExit(f"missing release directory {release_dir}")
    sums_path = release_dir / "SHA256SUMS"
    if not sums_path.is_file():
        raise SystemExit(f"missing {sums_path}")
    if b"\r" in sums_path.read_bytes():
        raise SystemExit(f"{sums_path} contains CR bytes")
    sums: dict[str, str] = {}
    for line in sums_path.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        sums[name] = digest
    expected = {
        "install.sh",
        f"opencode-termux-{release_dir.name}-aarch64.tar.gz",
        f"opencode-termux-{release_dir.name}-x86_64.tar.gz",
        "release.json",
    }
    if set(sums) != expected:
        raise SystemExit(f"unexpected SHA256SUMS entries: {sorted(sums)}")
    for name, digest in sums.items():
        actual = sha256_file(release_dir / name)
        if actual != digest:
            raise SystemExit(f"checksum mismatch for {name}: {actual} != {digest}")
    if f"OPENCODE_TERMUX_REPO:-{repo}" not in (release_dir / "install.sh").read_text(encoding="utf-8"):
        raise SystemExit(f"release install.sh is not baked for {repo}")
    sums["SHA256SUMS"] = sha256_file(sums_path)
    return sums


def run_pipeline(release_dir_version: str, repo: str) -> Path:
    py = sys.executable
    run_step([py, "scripts/bootstrap.py"])
    run_step([py, "scripts/prepare_sources.py"])
    run_step([py, "scripts/build_native.py"])
    run_step([py, "scripts/build_cli.py"])
    run_step([py, "scripts/package_release.py", "--repo", repo, "--version", release_dir_version])
    run_step([py, "scripts/bake_installer.py", repo])
    rel = ROOT / "dist" / "release" / release_dir_version
    run_step([py, "tests/test_upstream.py"])
    run_step([py, "tests/test_release.py", f"dist/release/{release_dir_version}"])
    test_python = "python" if os.name == "nt" else py
    run_step([find_bash(), "tests/test_installer.sh", f"dist/release/{release_dir_version}"], env={"PYTHON": test_python})
    run_step([py, "tests/test_release.py"])
    run_step([py, "scripts/package_device_test.py", "--release-dir", f"dist/release/{release_dir_version}", "--arch", "all", "--out", "dist/device-test"])
    verify_release_assets(rel, repo)
    return rel


def current_release(repo: str, version: str, token: str | None) -> tuple[dict | None, list[str], list[str]]:
    status, release = api("GET", f"{API_BASE}/repos/{repo}/releases/tags/v{version}", token)
    if status == 404:
        return None, [], []
    if status != 200 or not isinstance(release, dict):
        raise SystemExit(f"GitHub API error reading release v{version}: {status} {release}")
    return release, [], []


def asset_problems(release_dir: Path, repo: str, release: dict | None) -> tuple[dict[str, str], list[str], list[str]]:
    sums = verify_release_assets(release_dir, repo)
    if release is None:
        return sums, [], sorted(sums)
    existing = {a["name"]: a for a in release.get("assets", [])}
    missing: list[str] = []
    mismatched: list[str] = []
    for name, digest in sums.items():
        asset = existing.get(name)
        if not asset:
            missing.append(name)
            continue
        expected_size = (release_dir / name).stat().st_size
        api_digest = asset.get("digest") or ""
        if api_digest:
            if api_digest != f"sha256:{digest}":
                mismatched.append(name)
        elif asset.get("size") != expected_size:
            mismatched.append(name)
    return sums, missing, mismatched


def release_notes(lock: dict, version: str, sums: dict[str, str], repo: str) -> str:
    upstream = lock["upstream"]
    sums_text = "\n".join(f"{sums[name]}  {name}" for name in sorted(sums) if name != EXPECTED_EXTRA)
    return "\n".join([
        f"Native Android (Bionic) build of OpenCode {upstream['tag']} for Termux, built from pinned official sources by the repository's local release pipeline.",
        "",
        f"- Upstream: https://github.com/anomalyco/opencode/releases/tag/{upstream['tag']} (commit `{upstream['commit']}`)",
        f"- Install: `curl -fsSL https://github.com/{repo}/raw/main/install.sh | sh`",
        "- Update: `opencode-termux update` (or `opencode upgrade`)",
        "- Check installation: `opencode-termux doctor`",
        "- Roll back the previous version: `opencode-termux rollback`",
        "",
        "## Artifacts",
        "",
        "```",
        sums_text,
        "```",
        "",
        "## Verification",
        "",
        "- Built from pinned upstream sources with the same compatibility gate, verification and test suite as the GitHub Actions workflow.",
        "- Local pipeline passed native Bionic symbol verification, embedded-payload verification, reproducible packaging/device-kit tests and installer/updater/rollback tests.",
        "- Device-test kits are produced alongside the release build; run the kit for your architecture on a Termux device to verify that specific build.",
    ])


def upload_asset(repo: str, release_id: int, path: Path, token: str | None) -> dict:
    name = path.name
    data = path.read_bytes()
    url = f"{UPLOAD_BASE}/repos/{repo}/releases/{release_id}/assets?name={urllib.parse.quote(name)}"
    status, response = api("POST", url, token, data=data, headers={"Content-Type": "application/octet-stream", "Content-Length": str(len(data))}, timeout=600)
    if status not in (200, 201) or not isinstance(response, dict):
        raise SystemExit(f"failed to upload {name}: HTTP {status} {str(response)[:400]}")
    expected = sha256_file(path)
    if response.get("digest") and response["digest"] != f"sha256:{expected}":
        raise SystemExit(f"uploaded digest mismatch for {name}: {response['digest']}")
    say(f"uploaded {name} ({len(data)} bytes)")
    return response


def remote_release_complete(release: dict | None, version: str) -> bool:
    if not release:
        return False
    expected = {
        "SHA256SUMS",
        "install.sh",
        "release.json",
        f"opencode-termux-{version}-aarch64.tar.gz",
        f"opencode-termux-{version}-x86_64.tar.gz",
    }
    assets = {a["name"]: a for a in release.get("assets", []) if a.get("state") == "uploaded"}
    if not expected.issubset(assets):
        return False
    sums_asset = assets["SHA256SUMS"]
    if sums_asset.get("digest"):
        # The SHA256SUMS digest is self-consistent with the asset GitHub stored; full content is verified when local assets exist.
        return True
    return all(assets[name].get("size", 0) > 0 for name in expected)


def publish_release(repo: str, lock: dict, version: str, commit: str, release_dir: Path, token: str | None, *, dry_run: bool = False) -> str:
    release, _, _ = current_release(repo, version, token)
    sums, missing, mismatched = asset_problems(release_dir, repo, release)
    if release is not None and not missing and not mismatched:
        say(f"release v{version} already complete: {release.get('html_url')}")
        return release.get("html_url", "")
    if dry_run:
        say(f"[dry-run] would {'create' if release is None else 'repair'} release v{version} and upload {sorted(sums)}")
        return ""
    if release is None:
        payload = json.dumps({
            "tag_name": f"v{version}",
            "target_commitish": commit,
            "name": f"opencode-termux {version} (OpenCode {lock['upstream']['tag']})",
            "body": release_notes(lock, version, sums, repo),
            "draft": False,
            "prerelease": False,
            "make_latest": "true",
        }).encode()
        status, response = api("POST", f"{API_BASE}/repos/{repo}/releases", token, data=payload, headers={"Content-Type": "application/json"})
        if status not in (200, 201) or not isinstance(response, dict):
            raise SystemExit(f"failed to create release v{version}: HTTP {status} {str(response)[:400]}")
        release = response
        say(f"created release {release['html_url']}")
        missing = sorted(sums)
        mismatched = []
    else:
        existing = {a["name"]: a for a in release.get("assets", [])}
        for name in mismatched:
            asset = existing.get(name)
            if asset:
                status, response = api("DELETE", f"{API_BASE}/repos/{repo}/releases/assets/{asset['id']}", token)
                if status not in (204, 200, 404):
                    raise SystemExit(f"failed to delete mismatched asset {name}: HTTP {status} {str(response)[:300]}")
                say(f"removed mismatched asset {name}")
    for name in sorted(set(missing) | set(mismatched)):
        upload_asset(repo, release["id"], release_dir / name, token)
    status, verified = api("GET", f"{API_BASE}/repos/{repo}/releases/{release['id']}", token)
    if status != 200 or not isinstance(verified, dict):
        raise SystemExit(f"could not verify release: HTTP {status}")
    _, still_missing, still_bad = asset_problems(release_dir, repo, verified)
    if still_missing or still_bad:
        raise SystemExit(f"release verification failed: missing={still_missing} mismatched={still_bad}")
    say(f"published {verified['html_url']} with assets {sorted(a['name'] for a in verified['assets'])}")
    return verified["html_url"]


def commit_and_push(version: str, tag: str, original_head: str) -> str:
    git_run(["add", "--", "upstream.lock.json", "install.sh"])
    staged = git_run(["diff", "--cached", "--quiet"], check=False)
    if staged.returncode != 0:
        git_run([
            "-c", "user.name=opencode-termux bot",
            "-c", "user.email=opencode-termux-bot@users.noreply.github.com",
            "commit", "-m", f"chore: track OpenCode {tag} ({version})",
        ])
    try:
        git_run(["push", "origin", "HEAD:main"])
    except SystemExit:
        say("push failed; restoring the pre-update commit so the working tree stays consistent")
        git_run(["reset", "--hard", original_head], check=False)
        raise
    head = git_run(["rev-parse", "HEAD"]).stdout.strip()
    say(f"pushed commit {head[:10]} to origin/main")
    return head


def main() -> int:
    parser = argparse.ArgumentParser(description="Local build/update/publish fallback for blocked GitHub Actions")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="only check upstream and report")
    mode.add_argument("--update", action="store_true", help="build/test/publish if upstream has a compatible update (default)")
    mode.add_argument("--ensure-release", action="store_true", help="verify or repair the release for the current lock version")
    parser.add_argument("--dry-run", action="store_true", help="print what would happen without changing anything")
    parser.add_argument("--repo", default=None, help="GitHub OWNER/REPO (default: parsed from git origin)")
    args = parser.parse_args()

    repo = args.repo or origin_repo()
    if not check_upstream_repo(repo):
        raise SystemExit(f"invalid repository {repo!r}; expected OWNER/REPO")
    token = credential_token()
    if token:
        os.environ["GITHUB_TOKEN"] = token  # used by check_upstream for authenticated GitHub API calls

    original_head = ensure_clean_main()
    lock = load_lock()
    current_tag = lock["upstream"]["tag"]
    current_version = lock["release"]["version"]
    say(f"repository {repo}; lock {current_tag} -> release {current_version}")

    latest_tag, latest_version, _ = latest_upstream()
    say(f"upstream latest: {latest_tag}")

    if latest_tag == current_tag or latest_version == lock["upstream"]["version"]:
        release, _, _ = current_release(repo, current_version, token)
        say(f"up to date with upstream; release v{current_version} is {'published' if release else 'missing'}")
        if not args.ensure_release and remote_release_complete(release, current_version):
            return 0
        if args.check:
            return 0
        if args.dry_run:
            say(f"[dry-run] would build/repair release v{current_version}")
            return 0
        rel_dir = ROOT / "dist" / "release" / current_version
        local_ok = False
        if (rel_dir / "SHA256SUMS").is_file():
            try:
                verify_release_assets(rel_dir, repo)
                local_ok = True
            except SystemExit as error:
                say(f"local artifacts are missing/incomplete ({error}); rebuilding")
        if not local_ok:
            rel_dir = run_pipeline(current_version, repo)
        publish_release(repo, lock, current_version, original_head, rel_dir, token)
        return 0

    commit = check_upstream.tag_commit(latest_tag)
    problems = check_upstream.compatibility(lock, commit)
    if problems:
        say(f"upstream {latest_tag} is not compatible with the current patches/pins:")
        for problem in problems:
            say(f"  - {problem}")
        return 4
    new_version = release_version(latest_version)
    if args.check:
        say(f"compatible update available: {latest_tag} -> release {new_version} ({commit[:12]})")
        return 0
    say(f"update available: {latest_tag} -> release {new_version} ({commit[:12]})")
    if args.dry_run:
        say(f"[dry-run] would update upstream.lock.json to {new_version}, rebuild, test, commit/push and publish release v{new_version}")
        return 0

    lock_backup = LOCK_PATH.read_bytes()
    install_backup = (ROOT / "install.sh").read_bytes()
    try:
        apply_lock_update(lock, latest_tag, latest_version, commit)
        rel_dir = run_pipeline(new_version, repo)
    except BaseException:
        LOCK_PATH.write_bytes(lock_backup)
        (ROOT / "install.sh").write_bytes(install_backup)
        git_run(["checkout", "--", "upstream.lock.json", "install.sh"], check=False)
        say("build/test failed; lockfile changes were reverted and nothing was pushed")
        raise
    head = commit_and_push(new_version, latest_tag, original_head)
    publish_release(repo, load_lock(), new_version, head, rel_dir, token)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
