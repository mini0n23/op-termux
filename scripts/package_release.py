#!/usr/bin/env python3
"""Package verified Termux release artifacts.

For each architecture (arm64 -> aarch64, x64 -> x86_64) this writes a deterministic tar.gz that extracts directly
over $PREFIX:

  bin/opencode, bin/opencode-termux
  libexec/opencode-termux/opencode.bin, libexec/opencode-termux/libtagfix.so
  share/opencode-termux/VERSION, manifest.json, FILES.sha256, licenses/*

The release directory also gets install.sh (with the target GitHub repository baked in), release.json and
SHA256SUMS.
"""

from __future__ import annotations

import argparse
import gzip
import io
import json
import os
import shutil
import sys
import tarfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import DEFAULT_REPO, ROOT, TOOLS, load_lock, log, sha256_file  # noqa: E402
from verify_artifact import verify_binary  # noqa: E402

ARCHES = {
    "arm64": {"suffix": "aarch64"},
    "x64": {"suffix": "x86_64"},
}
SOURCE_DATE_EPOCH = int(os.environ.get("SOURCE_DATE_EPOCH", "0"))


def write_file(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    path.chmod(mode)


def deterministic_targz(stage: Path, out: Path) -> None:
    """Create a reproducible .tar.gz: sorted entries, fixed owner/mtime, zeroed gzip mtime."""
    entries: list[tuple[str, Path]] = []
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            entries.append((path.relative_to(stage).as_posix(), path))
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for name, path in entries:
            info = tarfile.TarInfo(name)
            data = path.read_bytes()
            info.size = len(data)
            info.mtime = SOURCE_DATE_EPOCH
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            executable = name.startswith("bin/") or name.startswith("libexec/")
            info.mode = 0o755 if executable or name.endswith(".sh") else 0o644
            tf.addfile(info, io.BytesIO(data))
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
        gz.write(buffer.getvalue())


def license_files() -> dict[str, Path]:
    candidates = {
        "LICENSE.opencode": ROOT / "upstream" / "LICENSE",
        "LICENSE.opentui": TOOLS / "src" / "opentui" / "LICENSE",
        "LICENSE.ghostty": TOOLS / "src" / "ghostty" / "LICENSE",
        "LICENSE.bun-pty": TOOLS / "src" / "bun-pty" / "LICENSE",
        "LICENSE.parcel-watcher": TOOLS / "vendor" / "watcher-android-arm64" / "LICENSE",
        "LICENSE.opencode-termux": ROOT / "LICENSE",
    }
    result = {}
    for name, path in candidates.items():
        if path.is_file():
            result[name] = path
        else:
            log(f"warning: license file not found, skipping: {path}")
    return result


def package_arch(arch: str, version: str, repo: str, lock: dict, build_dir: Path, natives_dir: Path, vendor_dir: Path, staging_root: Path) -> tuple[Path, dict]:
    suffix = ARCHES[arch]["suffix"]
    binary = build_dir / f"opencode-android-{arch}"
    if not binary.is_file():
        raise SystemExit(f"missing compiled binary {binary}; run scripts/build_cli.py")
    report = verify_binary(binary, arch, natives_dir, vendor_dir)
    tagfix = natives_dir / f"android-{arch}" / "libtagfix.so"
    if not tagfix.is_file():
        raise SystemExit(f"missing {tagfix}; run scripts/build_native.py")

    stage = staging_root / f"stage-{suffix}"
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)

    write_file(stage / "libexec" / "opencode-termux" / "opencode.bin", binary.read_bytes(), 0o755)
    write_file(stage / "libexec" / "opencode-termux" / "libtagfix.so", tagfix.read_bytes(), 0o755)

    launcher = (ROOT / "installer" / "launcher.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
    manager = (ROOT / "installer" / "opencode-termux.sh").read_text(encoding="utf-8").replace("\r\n", "\n").replace("__REPO__", repo)
    write_file(stage / "bin" / "opencode", launcher.encode(), 0o755)
    write_file(stage / "bin" / "opencode-termux", manager.encode(), 0o755)

    manifest = {
        "name": "opencode-termux",
        "version": version,
        "artifact": f"opencode-termux-{version}-{suffix}.tar.gz",
        "arch": suffix,
        "android_api": lock["release"]["android_api"],
        "upstream": lock["upstream"],
        "components": {
            "bun": lock["bun"]["version"],
            "opentui": lock["opentui"],
            "ghostty": lock["ghostty"],
            "opencode_pty": lock["opencode_pty"],
            "bun_pty": lock["bun_pty"],
            "parcel_watcher_android_arm64": {
                "version": lock["npm"]["@parcel/watcher-android-arm64"]["version"],
                "integrity": lock["npm"]["@parcel/watcher-android-arm64"]["integrity"],
            },
            "patches": lock["patches"],
        },
        "binary": {"file": "libexec/opencode-termux/opencode.bin", "size": report["size"], "sha256": report["sha256"], "elf": report["elf"]},
        "embedded_payloads": report["embedded"],
        "source": f"https://github.com/{repo}",
    }
    write_file(stage / "share" / "opencode-termux" / "manifest.json", (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode(), 0o644)
    write_file(stage / "share" / "opencode-termux" / "VERSION", (version + "\n").encode(), 0o644)
    for name, path in license_files().items():
        write_file(stage / "share" / "opencode-termux" / "licenses" / name, path.read_bytes(), 0o644)

    # sha256sum-compatible manifest of every installed file (relative to $PREFIX), excluding FILES.sha256 itself.
    lines = []
    for path in sorted(stage.rglob("*")):
        if path.is_file():
            rel = path.relative_to(stage).as_posix()
            lines.append(f"{sha256_file(path)}  {rel}")
    write_file(stage / "share" / "opencode-termux" / "FILES.sha256", ("\n".join(lines) + "\n").encode(), 0o644)

    out = staging_root / f"opencode-termux-{version}-{suffix}.tar.gz"
    deterministic_targz(stage, out)
    log(f"packaged {out.name}: {out.stat().st_size} bytes sha256={sha256_file(out)}")
    return out, manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", default=DEFAULT_REPO, help="GitHub owner/name that hosts the release")
    parser.add_argument("--version", default=None)
    parser.add_argument("--build-dir", type=Path, default=ROOT / "dist" / "build")
    parser.add_argument("--natives", type=Path, default=TOOLS / "natives")
    parser.add_argument("--vendor", type=Path, default=TOOLS / "vendor" / "watcher-android-arm64")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()

    lock = load_lock()
    version = args.version or lock["release"]["version"]
    out_dir = args.out or (ROOT / "dist" / "release" / version)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    staging = TOOLS / "package"
    if staging.exists():
        shutil.rmtree(staging)
    staging.mkdir(parents=True)

    artifacts = []
    for arch in ARCHES:
        artifact, _ = package_arch(arch, version, args.repo, lock, args.build_dir, args.natives, args.vendor, staging)
        target = out_dir / artifact.name
        shutil.copyfile(artifact, target)
        artifacts.append(target.name)

    installer = (ROOT / "installer" / "install.sh").read_text(encoding="utf-8").replace("\r\n", "\n").replace("__REPO__", args.repo)
    install_path = out_dir / "install.sh"
    write_file(install_path, installer.encode(), 0o755)

    release_meta = {
        "name": "opencode-termux",
        "version": version,
        "repo": args.repo,
        "artifacts": artifacts,
        "install_script": "install.sh",
        "upstream": lock["upstream"],
    }
    write_file(out_dir / "release.json", (json.dumps(release_meta, indent=2, sort_keys=True) + "\n").encode(), 0o644)

    sums = []
    for path in sorted(out_dir.iterdir()):
        if path.is_file() and path.name != "SHA256SUMS":
            sums.append(f"{sha256_file(path)}  {path.name}")
    # Always LF: sha256sum/awk on Termux (and `sha256sum -c`) treat a trailing CR as part of the filename.
    write_file(out_dir / "SHA256SUMS", ("\n".join(sums) + "\n").encode(), 0o644)
    log(f"release {version} ready in {out_dir}")
    for line in sums + [f"{sha256_file(out_dir / 'SHA256SUMS')}  SHA256SUMS"]:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
