#!/usr/bin/env python3
"""Shared helpers for the opencode-termux build scripts (stdlib only, Windows + Linux)."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCK_PATH = ROOT / "upstream.lock.json"
TOOLS = Path(os.environ.get("OPENCODE_TERMUX_TOOLS", ROOT / ".tools")).resolve()
IS_WINDOWS = os.name == "nt"
HOST_TAG = "windows-x64" if IS_WINDOWS else ("linux-x64" if platform.machine().lower() in ("x86_64", "amd64") else "linux-aarch64")

# GitHub repository used for releases/updates. Packaging replaces this with the repository that builds the release.
DEFAULT_REPO = os.environ.get("OPENCODE_TERMUX_REPO", "opencode-termux/opencode-termux")


def load_lock() -> dict:
    return json.loads(LOCK_PATH.read_text(encoding="utf-8"))


def log(message: str) -> None:
    print(f"[opencode-termux] {message}", flush=True)


def run(cmd: list[str], *, cwd: Path | str | None = None, env: dict[str, str] | None = None, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    printable = " ".join(str(c) for c in cmd)
    log(f"$ {printable}")
    merged_env = os.environ.copy()
    if env:
        merged_env.update({k: str(v) for k, v in env.items()})
    result = subprocess.run(
        [str(c) for c in cmd],
        cwd=str(cwd) if cwd else None,
        env=merged_env,
        text=True,
        capture_output=capture,
        encoding="utf-8",
        errors="replace",
    )
    if check and result.returncode != 0:
        if capture:
            sys.stderr.write(result.stdout or "")
            sys.stderr.write(result.stderr or "")
        raise SystemExit(f"command failed ({result.returncode}): {printable}")
    return result


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_hashes(path: Path, sha256: str | None = None, sha1: str | None = None, integrity: str | None = None) -> None:
    if sha256 is not None and sha256_file(path) != sha256.lower():
        raise SystemExit(f"sha256 mismatch for {path}: expected {sha256}, got {sha256_file(path)}")
    if sha1 is not None and sha1_file(path) != sha1.lower():
        raise SystemExit(f"sha1 mismatch for {path}: expected {sha1}, got {sha1_file(path)}")
    if integrity is not None:
        algo, expected = integrity.split("-", 1)
        digest = hashlib.new(algo, path.read_bytes()).digest()
        if base64.b64encode(digest).decode() != expected:
            raise SystemExit(f"{algo} integrity mismatch for {path}")


def download(url: str, dest: Path, *, sha256: str | None = None, sha1: str | None = None, integrity: str | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        try:
            verify_hashes(dest, sha256, sha1, integrity)
            return dest
        except SystemExit:
            log(f"existing {dest.name} failed verification; downloading again")
            dest.unlink()
    part = dest.with_name(dest.name + ".part")
    for attempt in range(1, 4):
        try:
            log(f"downloading {url}")
            req = urllib.request.Request(url, headers={"User-Agent": "opencode-termux-build"})
            with urllib.request.urlopen(req, timeout=120) as response, open(part, "wb") as out:
                shutil.copyfileobj(response, out, length=1024 * 1024)
            verify_hashes(part, sha256, sha1, integrity)
            part.replace(dest)
            return dest
        except Exception as error:  # noqa: BLE001 - retry network errors
            part.unlink(missing_ok=True)
            if attempt == 3:
                raise SystemExit(f"download failed for {url}: {error}") from error
            log(f"download attempt {attempt} failed ({error}); retrying")
            time.sleep(2 * attempt)
    raise AssertionError("unreachable")


def _extract_zip(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            target = dest / info.filename
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode) and not IS_WINDOWS:
                link_target = zf.read(info).decode()
                if target.exists() or target.is_symlink():
                    target.unlink()
                os.symlink(link_target, target)
                continue
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            if not IS_WINDOWS and mode:
                target.chmod(mode & 0o777)


def _extract_tar(archive: Path, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tf:
        tf.extractall(dest, filter="tar")


def extract(archive: Path, dest: Path) -> None:
    if dest.exists():
        shutil.rmtree(dest)
    if archive.suffix == ".zip":
        _extract_zip(archive, dest)
    elif archive.name.endswith((".tar.gz", ".tgz", ".tar.xz")):
        _extract_tar(archive, dest)
    else:
        raise SystemExit(f"unsupported archive: {archive}")


def ensure_single_root(dest: Path, expected_name: str | None = None) -> Path:
    entries = [p for p in dest.iterdir()]
    if len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest


def git_checkout(repo_url: str, dest: Path, commit: str, *, sparse: list[str] | None = None) -> None:
    """Fetch exactly `commit` into `dest` (shallow) and check it out detached. Keeps existing checkouts."""
    git = ["git", "-c", "core.longpaths=true", "-c", "core.autocrlf=false"]
    if (dest / ".git").is_dir():
        head = run(git + ["-C", str(dest), "rev-parse", "HEAD"], capture=True, check=False).stdout.strip()
        if head != commit:
            run(git + ["-C", str(dest), "fetch", "--depth", "1", "origin", commit])
            run(git + ["-C", str(dest), "checkout", "-f", "--detach", commit])
        return
    dest.mkdir(parents=True, exist_ok=True)
    run(git + ["-C", str(dest), "init", "-q"])
    run(git + ["-C", str(dest), "remote", "add", "origin", repo_url], check=False)
    if sparse:
        run(git + ["-C", str(dest), "config", "core.sparseCheckout", "true"])
        (dest / ".git" / "info").mkdir(parents=True, exist_ok=True)
        (dest / ".git" / "info" / "sparse-checkout").write_text("\n".join(sparse) + "\n", encoding="utf-8")
    run(git + ["-C", str(dest), "fetch", "--depth", "1", "origin", commit])
    run(git + ["-C", str(dest), "checkout", "-f", "--detach", commit])


def apply_patch_file(repo: Path, patch: Path) -> None:
    git = ["git", "-c", "core.autocrlf=false", "-C", str(repo)]
    data = patch.read_bytes()
    # Reverse-apply check tells us whether the patch is already applied.
    already = run(git + ["apply", "--reverse", "--check", str(patch)], check=False, capture=True).returncode == 0
    if already:
        log(f"patch already applied: {patch.name}")
        return
    check = run(git + ["apply", "--check", str(patch)], check=False, capture=True)
    if check.returncode != 0:
        sys.stderr.write(check.stderr)
        raise SystemExit(f"patch does not apply cleanly: {patch} (upstream changed; refresh the patch)")
    run(git + ["apply", str(patch)])
    log(f"applied patch: {patch.name}")
    _ = data


def zig_exe(version: str) -> Path:
    candidates = [TOOLS / f"zig-{version}" / ("zig.exe" if IS_WINDOWS else "zig")]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    found = shutil.which("zig")
    if found and version in run([found, "version"], capture=True, check=False).stdout:
        return Path(found)
    raise SystemExit(f"Zig {version} not found at {candidates[0]}; run scripts/bootstrap.py")


def bun_exe() -> Path:
    candidates = [
        TOOLS / "bun" / ("bun.exe" if IS_WINDOWS else "bun"),
        TOOLS / "bun" / "bun-windows-x64" / "bun.exe",
        TOOLS / "bun" / "bun-linux-x64" / "bun",
        TOOLS / "bun" / "bun-linux-aarch64" / "bun",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    found = shutil.which("bun")
    if found:
        return Path(found)
    raise SystemExit("Bun 1.4.4 not found; run scripts/bootstrap.py")


def ndk_root() -> Path:
    env = os.environ.get("ANDROID_NDK_HOME")
    if env and (Path(env) / "toolchains").is_dir():
        return Path(env)
    candidate = TOOLS / "android-ndk-r30"
    if (candidate / "toolchains").is_dir():
        return candidate
    raise SystemExit("Android NDK r30 not found; run scripts/bootstrap.py or set ANDROID_NDK_HOME")


def ndk_host_tag() -> str:
    if IS_WINDOWS:
        return "windows-x86_64"
    if sys.platform == "darwin":
        return "darwin-x86_64"
    return "linux-x86_64"


def ndk_bin() -> Path:
    return ndk_root() / "toolchains" / "llvm" / "prebuilt" / ndk_host_tag() / "bin"


def ndk_sysroot() -> Path:
    return ndk_root() / "toolchains" / "llvm" / "prebuilt" / ndk_host_tag() / "sysroot" / "usr"


def llvm_tool(name: str) -> Path:
    suffix = ".exe" if IS_WINDOWS else ""
    path = ndk_bin() / f"{name}{suffix}"
    if not path.exists():
        raise SystemExit(f"missing NDK tool {path}")
    return path


def cargo_env(target: str, *, extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for cross-compiling Rust (and Ghostty through opencode-pty's build.rs) for an Android target."""
    api = "28"
    triple = "aarch64-linux-android" if target.startswith("aarch64") else "x86_64-linux-android"
    ndk_bin_dir = ndk_bin()
    env: dict[str, str] = {}
    path_parts = [str(TOOLS / "cargo" / "bin"), str(ndk_bin_dir), str(TOOLS / "zig-0.16.0")]
    if IS_WINDOWS:
        path_parts.insert(1, str(TOOLS / "mingw64" / "bin"))
        env["CARGO_TARGET_X86_64_PC_WINDOWS_GNU_LINKER"] = str(TOOLS / "mingw64" / "bin" / "gcc.exe")
        env["CC_x86_64_pc_windows_gnu"] = "gcc"
    env["PATH"] = os.pathsep.join(path_parts + [os.environ.get("PATH", "")])
    env["RUSTUP_HOME"] = str(TOOLS / "rustup")
    env["CARGO_HOME"] = str(TOOLS / "cargo")
    env["ANDROID_NDK_HOME"] = str(ndk_root())
    env["OPENCODE_ZIG_CPU"] = "baseline"
    env["GHOSTTY_SOURCE_DIR"] = str(TOOLS / "src" / "ghostty")

    target_env = target.upper().replace("-", "_")
    clang_wrapper = ndk_linker_wrapper(target)
    env[f"CARGO_TARGET_{target_env}_LINKER"] = str(clang_wrapper)
    env[f"CC_{target.replace('-', '_')}"] = str(clang_wrapper)
    env[f"AR_{target.replace('-', '_')}"] = str(llvm_tool("llvm-ar"))
    if extra_env:
        env.update(extra_env)
    return env


def ndk_linker_wrapper(target: str) -> Path:
    arch = "aarch64" if target.startswith("aarch64") else "x86_64"
    if IS_WINDOWS:
        wrapper = TOOLS / "bin" / f"ndk-{arch}-clang.cmd"
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        clang = ndk_bin() / "clang.exe"
        wrapper.write_text(f'@echo off\r\n"{clang}" --target={arch}-linux-android28 %*\r\n', encoding="ascii")
    else:
        wrapper = TOOLS / "bin" / f"ndk-{arch}-clang"
        wrapper.parent.mkdir(parents=True, exist_ok=True)
        clang = ndk_bin() / "clang"
        wrapper.write_text(f'#!/bin/sh\nexec "{clang}" --target={arch}-linux-android28 "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return wrapper


def cargo_exe() -> Path:
    exe = TOOLS / "cargo" / "bin" / ("cargo.exe" if IS_WINDOWS else "cargo")
    if exe.exists():
        return exe
    found = shutil.which("cargo")
    if found:
        return Path(found)
    raise SystemExit("cargo 1.90.0 not found; run scripts/bootstrap.py")


def rustup_exe() -> Path:
    exe = TOOLS / "cargo" / "bin" / ("rustup.exe" if IS_WINDOWS else "rustup")
    if exe.exists():
        return exe
    found = shutil.which("rustup")
    if found:
        return Path(found)
    raise SystemExit("rustup not found; run scripts/bootstrap.py")
