#!/usr/bin/env python3
"""Download and verify the pinned build toolchains into .tools (Windows and Linux x86_64 hosts).

Everything is pinned in upstream.lock.json and checked (sha256, or sha1 where Google publishes only sha1 for the
NDK archive) before use. Safe to re-run: existing verified toolchains are reused.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (  # noqa: E402
    HOST_TAG,
    IS_WINDOWS,
    TOOLS,
    bun_exe,
    download,
    extract,
    log,
    load_lock,
    ndk_linker_wrapper,
    run,
    zig_exe,
)

DOWNLOADS = TOOLS / "downloads"


def ensure_bun(lock: dict) -> None:
    version = lock["bun"]["version"]
    try:
        existing = bun_exe()
        if run([str(existing), "--version"], capture=True, check=False).stdout.strip() == version:
            log(f"Bun {version} ready: {existing}")
            return
    except SystemExit:
        pass
    asset = lock["bun"]["assets"][HOST_TAG]
    archive = download(f"{lock['bun']['base_url']}/{asset['file']}", DOWNLOADS / asset["file"], sha256=asset["sha256"])
    tmp = TOOLS / "bun-extract"
    extract(archive, tmp)
    found = next(p for p in tmp.rglob("bun.exe" if IS_WINDOWS else "bun") if p.is_file())
    dest = TOOLS / "bun" / ("bun.exe" if IS_WINDOWS else "bun")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(found, dest)
    dest.chmod(0o755)
    shutil.rmtree(tmp, ignore_errors=True)
    log(f"Bun {version} installed: {dest}")


def ensure_zig(lock: dict, version: str) -> None:
    try:
        existing = zig_exe(version)
        if run([str(existing), "version"], capture=True, check=False).stdout.strip() == version:
            log(f"Zig {version} ready: {existing}")
            return
    except SystemExit:
        pass
    entry = lock["toolchains"]["zig"][version][HOST_TAG]
    archive = download(entry["url"], DOWNLOADS / Path(entry["url"]).name, sha256=entry["sha256"])
    tmp = TOOLS / f"zig-extract-{version}"
    extract(archive, tmp)
    roots = [p for p in tmp.iterdir() if p.is_dir()]
    src = roots[0] if len(roots) == 1 else tmp
    dest = TOOLS / f"zig-{version}"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.move(str(src), dest)
    shutil.rmtree(tmp, ignore_errors=True)
    zig = dest / ("zig.exe" if IS_WINDOWS else "zig")
    zig.chmod(0o755)
    log(f"Zig {version} installed: {zig}")


def ensure_ndk(lock: dict) -> None:
    dest = TOOLS / "android-ndk-r30"
    if (dest / "toolchains").is_dir():
        log(f"Android NDK r30 ready: {dest}")
    else:
        entry = lock["toolchains"]["android_ndk"]["assets"][HOST_TAG]
        archive = download(entry["url"], DOWNLOADS / Path(entry["url"]).name, sha1=entry.get("sha1"), sha256=entry.get("sha256"))
        tmp = TOOLS / "ndk-extract"
        extract(archive, tmp)
        roots = [p for p in tmp.iterdir() if p.is_dir()]
        src = roots[0] if len(roots) == 1 else tmp
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(src), dest)
        shutil.rmtree(tmp, ignore_errors=True)
        log(f"Android NDK r30 installed: {dest}")
    for target in ("aarch64-linux-android", "x86_64-linux-android"):
        ndk_linker_wrapper(target)


def ensure_mingw(lock: dict) -> None:
    if not IS_WINDOWS:
        return
    gcc = TOOLS / "mingw64" / "bin" / "gcc.exe"
    if gcc.exists():
        log(f"MinGW-w64 ready: {gcc}")
        return
    entry = lock["toolchains"]["mingw_windows"]
    archive = download(entry["url"], DOWNLOADS / "winlibs-mingw64.zip", sha256=entry["sha256"])
    tmp = TOOLS / "mingw-extract"
    extract(archive, tmp)
    found = next(p for p in tmp.rglob("gcc.exe") if p.is_file())
    root = found.parent.parent
    dest = TOOLS / "mingw64"
    if dest.exists():
        shutil.rmtree(dest)
    shutil.move(str(root), dest)
    shutil.rmtree(tmp, ignore_errors=True)
    log(f"MinGW-w64 installed: {dest}")


def ensure_rust(lock: dict) -> None:
    version = lock["toolchains"]["rust"]
    cargo_home = TOOLS / "cargo"
    rustup_home = TOOLS / "rustup"
    cargo = cargo_home / "bin" / ("cargo.exe" if IS_WINDOWS else "cargo")
    rustup = cargo_home / "bin" / ("rustup.exe" if IS_WINDOWS else "rustup")
    env = {"RUSTUP_HOME": str(rustup_home), "CARGO_HOME": str(cargo_home), "PATH": os.environ.get("PATH", "")}
    if not cargo.exists() and not IS_WINDOWS:
        # A host-wide rustup install is fine on Linux CI; use it through the same environment.
        system_rustup = shutil.which("rustup")
        system_cargo = shutil.which("cargo")
        if system_rustup and system_cargo:
            cargo, rustup = Path(system_cargo), Path(system_rustup)
            env = {"PATH": os.environ.get("PATH", "")}
    if rustup.exists():
        installed = run([str(rustup), "target", "list", "--installed"], capture=True, check=False, env=env).stdout.split()
        current = run([str(cargo), "--version"], capture=True, check=False, env=env).stdout
        if "aarch64-linux-android" in installed and "x86_64-linux-android" in installed and version in current:
            log(f"Rust {version} ready: {cargo}")
            return
    entry = lock["toolchains"]["rustup_init"][HOST_TAG]
    init = download(entry["url"], DOWNLOADS / ("rustup-init.exe" if IS_WINDOWS else "rustup-init"), sha256=entry["sha256"])
    if not IS_WINDOWS:
        init.chmod(0o755)
    args = [str(init), "-y", "--no-modify-path", "--profile", "minimal", "--default-toolchain", version,
            "--target", "aarch64-linux-android", "--target", "x86_64-linux-android"]
    if IS_WINDOWS and not shutil.which("cl.exe"):
        args += ["--default-host", "x86_64-pc-windows-gnu"]
    run(args, env={**env, "RUSTUP_HOME": str(rustup_home), "CARGO_HOME": str(cargo_home)})
    log(f"Rust {version} installed into {cargo_home}")


def main() -> int:
    lock = load_lock()
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    ensure_bun(lock)
    ensure_zig(lock, lock["opentui"]["zig"])
    ensure_zig(lock, lock["ghostty"]["zig"])
    ensure_ndk(lock)
    ensure_mingw(lock)
    ensure_rust(lock)
    log("toolchains ready")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
