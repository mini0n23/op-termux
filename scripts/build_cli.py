#!/usr/bin/env python3
"""Build the OpenCode CLI executable for Termux (Android arm64 and x86_64) with Bun cross-compilation.

Prerequisites: scripts/bootstrap.py, scripts/prepare_sources.py and scripts/build_native.py have been run.
Outputs: dist/build/opencode-android-arm64, dist/build/opencode-android-x64 (verified).
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    IS_WINDOWS,
    ROOT,
    TOOLS,
    bun_exe,
    load_lock,
    log,
    run,
    sha256_file,
)
from verify_artifact import verify_binary  # noqa: E402

TARGETS = {"arm64": "linux-arm64-android", "x64": "linux-x64-android"}


def ensure_unzip_shim() -> None:
    bindir = TOOLS / "bin"
    bindir.mkdir(parents=True, exist_ok=True)
    shim = ROOT / "scripts" / "unzip_shim.py"
    python = sys.executable
    if IS_WINDOWS:
        (bindir / "unzip.cmd").write_text(f'@echo off\r\n"{python}" "{shim}" %*\r\n', encoding="ascii")
    elif shutil.which("unzip") is None and not (bindir / "unzip").exists():
        wrapper = bindir / "unzip"
        wrapper.write_text(f'#!/bin/sh\nexec "{python}" "{shim}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)


def bun_env(lock: dict, extra: dict[str, str] | None = None) -> dict[str, str]:
    bun = bun_exe()
    path = os.pathsep.join([str(bun.parent), str(TOOLS / "bin"), os.environ.get("PATH", "")])
    env = {
        "PATH": path,
        "OPENCODE_CHANNEL": "latest",
        "OPENCODE_VERSION": lock["upstream"]["version"],
        "BUN_COMPILE_RELEASE": lock["bun"]["compile_release"],
    }
    if extra:
        env.update(extra)
    return env


def ensure_node_modules(opencode: Path, lock: dict, env: dict[str, str]) -> None:
    bun = bun_exe()
    bun_dir = opencode / "node_modules" / ".bun"
    has_native_slots = all(
        any(bun_dir.glob(pattern))
        for pattern in ("@opentui+core-linux-arm64-musl@*", "@opentui+core-linux-x64-musl@*", "@opencode+pty-linux-arm64-musl@*", "@opencode+pty-linux-x64-musl@*")
    )
    if not (opencode / "packages" / "cli" / "node_modules").is_dir():
        log("installing OpenCode workspace dependencies (bun install --frozen-lockfile)")
        run([str(bun), "install", "--frozen-lockfile"], cwd=opencode, env=env)
        has_native_slots = False
    if not has_native_slots:
        log("fetching cross-platform native packages (OpenTUI and @opencode/pty for Linux glibc/musl slots)")
        run(
            [str(bun), "install", "--os=*", "--cpu=*", "--libc=*", f"@opentui/core@{lock['opentui']['version']}", f"@opencode/pty@{lock['opencode_pty']['version']}"],
            cwd=opencode,
            env=env,
        )
        # `bun install <pkg>` saves the packages to package.json and rewrites the lockfile; restore the pinned tree.
        run(["git", "-C", str(opencode), "checkout", "--", "bun.lock", "package.json"])


def build_target(arch: str, lock: dict, opencode: Path, env: dict[str, str], out_root: Path) -> Path:
    bun = bun_exe()
    target = TARGETS[arch]
    outdir = out_root / target
    if outdir.exists():
        shutil.rmtree(outdir)
    log(f"building OpenCode CLI for {arch} ({target})")
    run(
        [str(bun), "run", "script/build.ts", "--skip-install", "--skip-ripgrep", "--skip-web-ui", f"--outdir={outdir}"],
        cwd=opencode / "packages" / "cli",
        env=bun_env(lock, {**env, "OPENCODE_TARGET": target}),
    )
    built = outdir / f"cli-{target}" / "bin" / "opencode"
    if not built.is_file():
        raise SystemExit(f"build did not produce {built}")
    final = out_root / f"opencode-android-{arch}"
    shutil.copyfile(built, final)
    final.chmod(0o755)
    report = verify_binary(final, arch)
    log(f"verified {final.name}: {report['size']} bytes sha256={report['sha256']}")
    return final


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=sorted(TARGETS), action="append", help="build only the given architecture")
    args = parser.parse_args()
    lock = load_lock()
    opencode = ROOT / "upstream"
    if not (opencode / "packages" / "cli").is_dir():
        raise SystemExit("upstream OpenCode checkout missing; run scripts/prepare_sources.py first")
    ensure_unzip_shim()
    env = bun_env(lock)
    ensure_node_modules(opencode, lock, env)
    run([
        sys.executable, str(ROOT / "scripts" / "patch_deps.py"), "--upstream", str(opencode),
        "--natives", str(TOOLS / "natives"), "--vendor", str(TOOLS / "vendor"),
    ])
    out_root = ROOT / "dist" / "build"
    out_root.mkdir(parents=True, exist_ok=True)
    for arch in args.only or list(TARGETS):
        final = build_target(arch, lock, opencode, env, out_root)
        log(f"built {final}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
