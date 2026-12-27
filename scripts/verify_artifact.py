#!/usr/bin/env python3
"""Verify a compiled opencode Termux binary:

* it is an Android PIE executable for the expected architecture (/system/bin/linker64, bionic NEEDED entries, no
  glibc markers or RPATH);
* every native payload built by this project is embedded verbatim (OpenTUI renderer, PTY daemon, bun-pty inline
  PTY library, and the @parcel/watcher Android binding on arm64);
* every embedded ELF image targets the same architecture.

Usage: verify_artifact.py <binary> --arch arm64|x64 [--json]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import TOOLS  # noqa: E402
from elfcheck import ElfInfo, assert_android_binary  # noqa: E402

ARCH = {
    "arm64": {"elf": "aarch64", "rust_so": "librust_pty_arm64.so", "watcher": True},
    "x64": {"elf": "x86_64", "rust_so": "librust_pty.so", "watcher": False},
}


def embedded_elf_machines(data: bytes) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    offset = 0
    while True:
        offset = data.find(b"\x7fELF", offset)
        if offset == -1:
            break
        if offset + 24 <= len(data) and data[offset + 4] == 2 and data[offset + 5] == 1 and data[offset + 6] == 1:
            endian = "<" if data[offset + 5] == 1 else ">"
            machine_id = int.from_bytes(data[offset + 18 : offset + 20], "little" if endian == "<" else "big")
            machine = {62: "x86_64", 183: "aarch64"}.get(machine_id)
            if machine:
                found.append((offset, machine))
        offset += 4
    return found


def verify_binary(path: Path, arch: str, natives_dir: Path | None = None, vendor_dir: Path | None = None) -> dict:
    if arch not in ARCH:
        raise SystemExit(f"unknown arch {arch}")
    spec = ARCH[arch]
    natives_dir = (natives_dir or TOOLS / "natives") / f"android-{arch}"
    vendor_dir = vendor_dir or TOOLS / "vendor" / "watcher-android-arm64"
    data = path.read_bytes()
    # The Bun runtime itself mentions glibc library names in its JavaScript/error strings; glibc marker checks apply
    # to the native payloads (build_native.py), while the executable is checked structurally here.
    info = assert_android_binary(path, spec["elf"], expect_executable=True, check_glibc_markers=False)
    assert b"/system/bin/linker64" in data, "linker64 marker missing"
    # Bun replaces __filename with the build-host path (C:\... on Windows); bundled code passing that to
    # createRequire throws ERR_INVALID_ARG_VALUE on Android and prevents the server/TUI from starting.
    assert b"typeof __filename" not in data, f"{path.name}: bundled __filename reference found (use import.meta.url)"

    payloads = {
        "libopentui.so": natives_dir / "libopentui.so",
        "opencode-pty": natives_dir / "opencode-pty",
        spec["rust_so"]: natives_dir / spec["rust_so"],
    }
    if spec["watcher"]:
        payloads["watcher.node"] = vendor_dir / "watcher.node"

    embedded: dict[str, dict] = {}
    for name, payload_path in payloads.items():
        payload = payload_path.read_bytes()
        offset = data.find(payload)
        if offset < 0:
            raise AssertionError(f"{path.name}: embedded payload {name} not found verbatim (looked for {payload_path})")
        embedded[name] = {"offset": offset, "size": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}

    elfs = embedded_elf_machines(data)
    wrong = [(off, machine) for off, machine in elfs if machine != spec["elf"]]
    if wrong:
        raise AssertionError(f"{path.name}: embedded ELF images with unexpected architecture: {wrong}")
    required_offsets = {entry["offset"] for entry in embedded.values()}
    if not required_offsets.issubset({off for off, _ in elfs}):
        raise AssertionError(f"{path.name}: an embedded payload is not a valid ELF image")

    return {
        "file": path.name,
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "architecture": arch,
        "elf": info.summary(),
        "embedded": embedded,
        "embedded_elf_images": len(elfs),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--arch", required=True, choices=sorted(ARCH))
    parser.add_argument("--natives", type=Path, default=None)
    parser.add_argument("--vendor", type=Path, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = verify_binary(args.binary, args.arch, args.natives, args.vendor)
    except AssertionError as error:
        print(f"VERIFICATION FAILED: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"OK {report['file']}: {report['size']} bytes sha256={report['sha256']}")
        print(f"   {report['elf']}")
        for name, item in report["embedded"].items():
            print(f"   embedded {name}: offset={item['offset']} size={item['size']} sha256={item['sha256'][:16]}...")
        print(f"   embedded ELF images: {report['embedded_elf_images']} (all {ARCH[args.arch]['elf']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
