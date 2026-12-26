#!/usr/bin/env python3
"""Fetch pinned upstream sources into .tools/src (and upstream/ for OpenCode), apply our patches, and stage the
official @parcel/watcher-android-arm64 npm package.

Run this before build_cli.py. Re-running is safe: checkouts are reused and patches are applied only once.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    ROOT,
    TOOLS,
    apply_patch_file,
    download,
    extract,
    git_checkout,
    load_lock,
    log,
    run,
)


def prepare_opencode(lock: dict) -> Path:
    upstream = lock["upstream"]
    dest = ROOT / "upstream"
    git_checkout(f"https://github.com/{upstream['repo']}.git", dest, upstream["commit"])
    apply_patch_file(dest, ROOT / "patches" / "opencode-android.patch")
    return dest


def prepare_component(lock: dict, key: str, patch_name: str, dest_name: str) -> Path:
    info = lock[key]
    dest = TOOLS / "src" / dest_name
    git_checkout(f"https://github.com/{info['repo']}.git", dest, info["commit"])
    apply_patch_file(dest, ROOT / "patches" / patch_name)
    return dest


def prepare_opentui_deps(opentui: Path) -> None:
    native = opentui / "packages" / "native"
    if (native / "zig-deps" / "ghostty").is_dir():
        return
    import tarfile

    archive = native / "src" / "vendor" / "zig-deps.tar.gz"
    deps = native / "zig-deps"
    deps.mkdir(parents=True, exist_ok=True)
    log(f"extracting {archive.name} -> {deps}")
    with tarfile.open(archive) as tf:
        tf.extractall(deps, filter="tar")


def prepare_watcher(lock: dict) -> None:
    info = lock["npm"]["@parcel/watcher-android-arm64"]
    vendor = TOOLS / "vendor" / "watcher-android-arm64"
    if (vendor / "watcher.node").is_file() and (vendor / "package.json").is_file():
        log("watcher package ready")
        return
    archive = download(
        info["url"],
        TOOLS / "vendor" / f"watcher-android-arm64-{info['version']}.tgz",
        sha256=info["sha256"],
        sha1=info["sha1"],
        integrity=info["integrity"],
    )
    tmp = TOOLS / "vendor" / "watcher-extract"
    extract(archive, tmp)
    roots = [p for p in tmp.iterdir() if p.is_dir()]
    src = roots[0] if len(roots) == 1 else tmp
    if vendor.exists():
        shutil.rmtree(vendor)
    shutil.move(str(src), vendor)
    shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    lock = load_lock()
    upstream = prepare_opencode(lock)
    log(f"opencode source ready at {upstream} ({lock['upstream']['tag']})")
    opentui = prepare_component(lock, "opentui", "opentui-android.patch", "opentui")
    prepare_opentui_deps(opentui)
    prepare_component(lock, "ghostty", "ghostty-android.patch", "ghostty")
    prepare_component(lock, "bun_pty", "bun-pty-android.patch", "bun-pty")
    prepare_watcher(lock)
    log("sources ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
