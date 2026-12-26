#!/usr/bin/env python3
"""Build every native Android (bionic) component from pinned sources into .tools/natives/android-<arch>/.

Outputs for arm64 (aarch64-linux-android, API 28) and x64 (x86_64-linux-android, API 28):
  libopentui.so       OpenTUI native renderer (Zig 0.17.1, NDK r30 sysroot)
  opencode-pty        OpenCode's persistent PTY + Ghostty VT daemon (Rust 1.90, Zig 0.16.0, NDK r30)
  librust_pty*.so     bun-pty inline PTY library (Rust 1.90, portable-pty 0.9)
  libtagfix.so        LD_PRELOAD helper that disables Bionic heap pointer tagging for the Bun/OpenTUI process

Each artifact is verified to be the expected Android ELF and to resolve every undefined symbol against the
API 28 bionic stubs in the NDK.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_bionic import unresolved_symbols  # noqa: E402
from common import (  # noqa: E402
    IS_WINDOWS,
    ROOT,
    TOOLS,
    bun_exe,  # noqa: F401 - imported so missing toolchains fail early with a clear message
    cargo_env,
    cargo_exe,
    llvm_tool,
    load_lock,
    log,
    ndk_bin,
    ndk_root,
    ndk_sysroot,
    run,
    sha256_file,
    zig_exe,
)
from elfcheck import assert_android_binary  # noqa: E402

TARGETS = {
    "arm64": {"triple": "aarch64-linux-android", "zig": "aarch64-linux-android.28", "arch": "aarch64", "rust_so": "librust_pty_arm64.so"},
    "x64": {"triple": "x86_64-linux-android", "zig": "x86_64-linux-android.28", "arch": "x86_64", "rust_so": "librust_pty.so"},
}
NATIVES = TOOLS / "natives"


def verify(path: Path, arch_key: str, *, executable: bool) -> None:
    info = TARGETS[arch_key]
    elf = assert_android_binary(path, info["arch"], expect_executable=executable)
    lib_dir = ndk_sysroot() / "lib" / info["triple"] / "28"
    _, missing = unresolved_symbols(path, lib_dir, ndk_bin())
    if missing:
        raise SystemExit(f"{path}: unresolved symbols against bionic API 28: {sorted(missing)}")
    log(f"verified {path.name} [{elf.summary()}] {sha256_file(path)[:16]}...")


def build_tagfix() -> None:
    log("== building libtagfix.so ==")
    src = ROOT / "native" / "tagfix" / "tagfix.c"
    clang = llvm_tool("clang")
    strip = llvm_tool("llvm-strip")
    for arch_key, info in TARGETS.items():
        out = NATIVES / f"android-{arch_key}" / "libtagfix.so"
        out.parent.mkdir(parents=True, exist_ok=True)
        run([
            str(clang), f"--target={info['triple']}28", "-shared", "-fPIC", "-O2", "-Wall", "-Wextra", "-Werror",
            "-fvisibility=hidden", "-Wl,-soname,libtagfix.so", "-Wl,--build-id=sha1", "-o", str(out), str(src),
        ])
        run([str(strip), "--strip-unneeded", str(out)])
        verify(out, arch_key, executable=False)


def build_opentui(lock: dict) -> None:
    log("== building libopentui.so ==")
    native = TOOLS / "src" / "opentui" / "packages" / "native"
    zig = zig_exe(lock["opentui"]["zig"])
    strip = llvm_tool("llvm-strip")
    for arch_key, info in TARGETS.items():
        env = {
            "PATH": os.pathsep.join([str(zig.parent), os.environ.get("PATH", "")]),
            "ZIG_GLOBAL_CACHE_DIR": str(TOOLS / "zig-cache" / "0.17.1"),
        }
        run([
            str(zig), "build", "-Doptimize=ReleaseFast", f"-Dlibrary-target={info['zig']}", "-Dvideo=false",
            f"-Dandroid-ndk={ndk_root().as_posix()}",
        ], cwd=native, env=env)
        built = native / "lib" / info["triple"] / "libopentui.so"
        if not built.is_file():
            raise SystemExit(f"OpenTUI build did not produce {built}")
        out = NATIVES / f"android-{arch_key}" / "libopentui.so"
        run([str(strip), "--strip-unneeded", "-o", str(out), str(built)])
        verify(out, arch_key, executable=False)


def build_process_daemon(lock: dict, opencode: Path) -> None:
    log("== building opencode-pty (process daemon) ==")
    crate = opencode / "packages" / "process-daemon"
    cargo = cargo_exe()
    target_dir = TOOLS / "target" / "process-daemon"
    for arch_key, info in TARGETS.items():
        triple = info["triple"]
        run(
            [str(cargo), "build", "--release", "--locked", "--target", triple, "--target-dir", str(target_dir)],
            cwd=crate,
            env=cargo_env(triple),
        )
        built = target_dir / triple / "release" / "opencode-pty"
        out = NATIVES / f"android-{arch_key}" / "opencode-pty"
        shutil.copyfile(built, out)
        out.chmod(0o755)
        verify(out, arch_key, executable=True)


def build_rust_pty(lock: dict) -> None:
    log("== building bun-pty librust_pty ==")
    crate = TOOLS / "src" / "bun-pty" / "rust-pty"
    cargo = cargo_exe()
    target_dir = TOOLS / "target" / "bun-pty"
    for arch_key, info in TARGETS.items():
        triple = info["triple"]
        run(
            [str(cargo), "build", "--release", "--locked", "--target", triple, "--target-dir", str(target_dir)],
            cwd=crate,
            env=cargo_env(triple),
        )
        built = target_dir / triple / "release" / "librust_pty.so"
        out = NATIVES / f"android-{arch_key}" / info["rust_so"]
        shutil.copyfile(built, out)
        out.chmod(0o755)
        verify(out, arch_key, executable=False)


def main() -> int:
    lock = load_lock()
    opencode = ROOT / "upstream"
    if not (opencode / "packages" / "process-daemon").is_dir():
        raise SystemExit("upstream OpenCode checkout missing; run scripts/prepare_sources.py first")
    NATIVES.mkdir(parents=True, exist_ok=True)
    build_tagfix()
    build_opentui(lock)
    build_process_daemon(lock, opencode)
    build_rust_pty(lock)
    log("all native components built and verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
