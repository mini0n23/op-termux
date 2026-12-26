#!/usr/bin/env python3
"""Verify that every undefined dynamic symbol of an Android ELF resolves against the NDK's bionic stubs.

Usage: check_bionic.py <elf> <ndk_api_lib_dir> <ndk_llvm_bin_dir>
The stub directory is e.g. .../sysroot/usr/lib/aarch64-linux-android/28 (libc.so, libm.so, libdl.so).
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

BIONIC_STUB_LIBS = ("libc.so", "libm.so", "libdl.so", "liblog.so")


def _tool(llvm_bin: Path, name: str) -> str:
    suffix = ".exe" if os.name == "nt" else ""
    candidate = llvm_bin / f"{name}{suffix}"
    if candidate.exists():
        return str(candidate)
    return name


def nm(llvm_bin: Path, *args: str) -> list[str]:
    result = subprocess.run([_tool(llvm_bin, "llvm-nm"), *args], capture_output=True, text=True)
    if result.returncode != 0 and not result.stdout:
        raise SystemExit(f"llvm-nm failed: {result.stderr.strip()}")
    return result.stdout.splitlines()


def unresolved_symbols(elf: Path, lib_dir: Path, llvm_bin: Path) -> tuple[set[str], set[str]]:
    undefined: set[str] = set()
    for line in nm(llvm_bin, "-D", "--undefined-only", str(elf)):
        parts = line.split()
        if len(parts) >= 2 and parts[0] in ("U", "w"):
            undefined.add(parts[1].split("@")[0])
    exported: set[str] = set()
    for lib in BIONIC_STUB_LIBS:
        path = lib_dir / lib
        if not path.exists():
            continue
        for line in nm(llvm_bin, "-D", "--defined-only", str(path)):
            parts = line.split()
            if len(parts) >= 3 and parts[1] not in ("U",):
                exported.add(parts[2].split("@")[0])
    return undefined, set(sorted(s for s in undefined if s not in exported))


def main() -> int:
    if len(sys.argv) != 4:
        print(__doc__, file=sys.stderr)
        return 2
    elf, lib_dir, llvm_bin = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
    undefined, missing = unresolved_symbols(elf, lib_dir, llvm_bin)
    print(f"{elf.name}: {len(undefined)} undefined symbols, unresolved against bionic: {sorted(missing) or 'none'}")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
