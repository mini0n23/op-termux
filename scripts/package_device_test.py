#!/usr/bin/env python3
"""Build a device-test kit used to verify a release on a real Termux device *before* publishing anything.

The kit contains only one architecture's verified release tarball, the installer under test, SHA256SUMS and
device-test.sh. On the phone, extracting the kit and running `sh device-test.sh` installs into an isolated prefix
(or the real Termux prefix with --real-prefix), runs runtime/doctor/TUI smoke checks and writes a report.

Usage: python3 scripts/package_device_test.py [--release-dir DIR] [--arch aarch64|x86_64|all] [--out DIR]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, log, sha256_file  # noqa: E402
from package_release import deterministic_targz, write_file  # noqa: E402


def build_kit(release_dir: Path, version: str, arch: str, out_dir: Path, staging: Path) -> Path:
    artifact = release_dir / f"opencode-termux-{version}-{arch}.tar.gz"
    for required in (release_dir / "SHA256SUMS", release_dir / "install.sh", artifact):
        if not required.is_file():
            raise SystemExit(f"missing release file: {required} (run scripts/package_release.py first)")
    sums_line = next((line for line in (release_dir / "SHA256SUMS").read_text(encoding="utf-8").splitlines() if line.endswith(f"  {artifact.name}")), None)
    if not sums_line:
        raise SystemExit(f"SHA256SUMS has no entry for {artifact.name}")
    if sha256_file(artifact) != sums_line.split()[0]:
        raise SystemExit(f"{artifact} does not match {release_dir / 'SHA256SUMS'}")

    top = f"opencode-termux-device-test-{version}-{arch}"
    stage = staging / f"{top}-root"
    if stage.exists():
        shutil.rmtree(stage)
    root = stage / top
    mirror = root / "mirror" / f"v{version}"
    mirror.mkdir(parents=True)

    write_file(root / "VERSION", (version + "\n").encode(), 0o644)
    write_file(root / "ARCH", (arch + "\n").encode(), 0o644)
    write_file(root / "device-test.sh", (ROOT / "installer" / "device-test.sh").read_bytes(), 0o755)
    write_file(root / "install.sh", (release_dir / "install.sh").read_bytes(), 0o755)
    write_file(mirror / "SHA256SUMS", (release_dir / "SHA256SUMS").read_bytes(), 0o644)
    shutil.copyfile(artifact, mirror / artifact.name)

    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{top}.tar.gz"
    deterministic_targz(stage, out)
    log(f"device-test kit {out.name}: {out.stat().st_size} bytes sha256={sha256_file(out)}")
    return out


def main() -> int:
    lock_version = json.loads((ROOT / "upstream.lock.json").read_text(encoding="utf-8"))["release"]["version"]
    parser = argparse.ArgumentParser()
    parser.add_argument("--release-dir", type=Path, default=ROOT / "dist" / "release" / lock_version)
    parser.add_argument("--version", default=None)
    parser.add_argument("--arch", choices=("aarch64", "x86_64", "all"), default="all")
    parser.add_argument("--out", type=Path, default=ROOT / "dist" / "device-test")
    args = parser.parse_args()

    release_dir = args.release_dir.resolve()
    version = args.version
    if version is None:
        release_meta = release_dir / "release.json"
        version = json.loads(release_meta.read_text(encoding="utf-8"))["version"] if release_meta.is_file() else lock_version
    staging = ROOT / ".tools" / "device-test-stage"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)
    archs = ("aarch64", "x86_64") if args.arch == "all" else (args.arch,)
    for arch in archs:
        build_kit(release_dir, version, arch, args.out.resolve(), staging)
    shutil.rmtree(staging, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
