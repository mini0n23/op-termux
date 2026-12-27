#!/usr/bin/env python3
"""Offline tests for packaging, artifact verification and release reproducibility.

Usage: python tests/test_release.py [release-dir]
If no release dir is given, scripts/package_release.py is run twice into temporary directories to verify that
packaging is deterministic and that the resulting archives verify.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from common import load_lock, sha256_file  # noqa: E402
from verify_artifact import verify_binary  # noqa: E402

REPO = "test-owner/test-repo"


def check_release(release_dir: Path, *, check_syntax: bool = True) -> None:
    files = sorted(p.name for p in release_dir.iterdir() if p.is_file())
    assert "SHA256SUMS" in files and "install.sh" in files and "release.json" in files, files
    # Generated release text must be LF-only so Termux awk/sha256sum never see a trailing CR in filenames.
    for name in ("SHA256SUMS", "install.sh", "release.json"):
        assert b"\r" not in (release_dir / name).read_bytes(), f"{name} contains CR bytes (must use LF)"
    sums = (release_dir / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
    listed = {}
    for line in sums:
        digest, name = line.split("  ", 1)
        listed[name] = digest
    assert set(listed) == set(files) - {"SHA256SUMS"}, (sorted(listed), files)
    for name, digest in listed.items():
        assert sha256_file(release_dir / name) == digest, f"SHA256SUMS mismatch for {name}"
    meta = json.loads((release_dir / "release.json").read_text(encoding="utf-8"))
    version = meta["version"]
    repo = meta["repo"]
    assert "__REPO__" not in repo and "/" in repo
    assert meta["artifacts"] == sorted(f"opencode-termux-{version}-{a}.tar.gz" for a in ("aarch64", "x86_64"))

    install_text = (release_dir / "install.sh").read_text(encoding="utf-8")
    assert "__REPO__" not in install_text and f'REPO="${{OPENCODE_TERMUX_REPO:-{repo}}}"' in install_text

    expected_common = {
        "bin/opencode", "bin/opencode-termux", "libexec/opencode-termux/opencode.bin", "libexec/opencode-termux/libtagfix.so",
        "share/opencode-termux/FILES.sha256", "share/opencode-termux/VERSION", "share/opencode-termux/manifest.json",
    }
    for archive_arch, elf_arch in (("aarch64", "arm64"), ("x86_64", "x64")):
        archive = release_dir / f"opencode-termux-{version}-{archive_arch}.tar.gz"
        with tarfile.open(archive) as tf:
            members = {m.name: m for m in tf.getmembers()}
            assert all(m.isfile() for m in members.values()), "archive must contain only regular files"
            names = set(members)
            assert expected_common.issubset(names), sorted(expected_common - names)
            assert any(n.startswith("share/opencode-termux/licenses/") for n in names)
            for name, member in members.items():
                assert member.uid == 0 and member.gid == 0 and member.uname == "" and member.gname == "", name
                expected_mode = 0o755 if (name.startswith("bin/") or name.startswith("libexec/")) else 0o644
                assert member.mode == expected_mode, f"{name}: mode {oct(member.mode)} != {oct(expected_mode)}"
                assert member.mtime == int(os.environ.get("SOURCE_DATE_EPOCH", "0")), name
            with tempfile.TemporaryDirectory() as tmp:
                tf.extractall(tmp, filter="tar")
                stage = Path(tmp)
                for rel in (
                    "bin/opencode", "bin/opencode-termux", "share/opencode-termux/FILES.sha256",
                    "share/opencode-termux/VERSION", "share/opencode-termux/manifest.json",
                ):
                    assert b"\r" not in (stage / rel).read_bytes(), f"{rel} contains CR bytes (must use LF)"
                # Internal checksum list must match the extracted files.
                for line in (stage / "share/opencode-termux/FILES.sha256").read_text(encoding="utf-8").splitlines():
                    digest, rel = line.split("  ", 1)
                    assert sha256_file(stage / rel) == digest, f"FILES.sha256 mismatch: {rel}"
                assert (stage / "share/opencode-termux/VERSION").read_text(encoding="utf-8").strip() == version
                manifest = json.loads((stage / "share/opencode-termux/manifest.json").read_text(encoding="utf-8"))
                assert manifest["version"] == version and manifest["arch"] == archive_arch
                assert manifest["upstream"] == load_lock()["upstream"]
                binary = stage / "libexec/opencode-termux/opencode.bin"
                report = verify_binary(binary, elf_arch)
                assert manifest["binary"]["sha256"] == report["sha256"], "manifest binary hash mismatch"
                for rel in ("bin/opencode", "bin/opencode-termux"):
                    text = (stage / rel).read_text(encoding="utf-8")
                    assert "__REPO__" not in text, f"{rel} still contains __REPO__"
                    if rel == "bin/opencode-termux":
                        assert repo in text, f"{rel} is not baked with the release repository {repo}"
                    if check_syntax:
                        compat = shutil_which("sh")
                        if compat:
                            subprocess.run([compat, "-n", str(stage / rel)], check=True)


def shutil_which(name: str) -> str | None:
    import shutil

    return shutil.which(name)


def check_device_kits(release_dir: Path) -> None:
    """Build and inspect the on-device pre-publish test kits for both architectures."""
    meta = json.loads((release_dir / "release.json").read_text(encoding="utf-8"))
    version = meta["version"]
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "device-test"
        subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "package_device_test.py"), "--release-dir", str(release_dir), "--arch", "all", "--out", str(out)],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        for arch in ("aarch64", "x86_64"):
            kit = out / f"opencode-termux-device-test-{version}-{arch}.tar.gz"
            assert kit.is_file(), f"missing device-test kit {kit.name}"
            top = f"opencode-termux-device-test-{version}-{arch}"
            with tarfile.open(kit) as tf:
                members = {m.name: m for m in tf.getmembers()}
                expected = {
                    f"{top}/VERSION",
                    f"{top}/ARCH",
                    f"{top}/device-test.sh",
                    f"{top}/install.sh",
                    f"{top}/mirror/v{version}/SHA256SUMS",
                    f"{top}/mirror/v{version}/opencode-termux-{version}-{arch}.tar.gz",
                }
                assert set(members) == expected, sorted(set(members) ^ expected)
                assert members[f"{top}/device-test.sh"].mode == 0o755
                assert members[f"{top}/install.sh"].mode == 0o755
                extract = Path(tmp) / f"extract-{arch}"
                tf.extractall(extract, filter="tar")
            kit_root = extract / top
            for rel in ("device-test.sh", "install.sh", "ARCH", "VERSION"):
                assert b"\r" not in (kit_root / rel).read_bytes(), f"kit {rel} contains CR bytes (must use LF)"
            kit_sums_path = kit_root / "mirror" / f"v{version}" / "SHA256SUMS"
            assert kit_sums_path.read_bytes() == (release_dir / "SHA256SUMS").read_bytes()
            # The bundled tarball must match the release SHA256SUMS and the kit's VERSION/ARCH must match.
            assert (kit_root / "VERSION").read_text(encoding="utf-8").strip() == version
            assert (kit_root / "ARCH").read_text(encoding="utf-8").strip() == arch
            sums = {name: digest for digest, name in (line.split("  ", 1) for line in (kit_root / "mirror" / f"v{version}" / "SHA256SUMS").read_text(encoding="utf-8").splitlines())}
            artifact = kit_root / "mirror" / f"v{version}" / f"opencode-termux-{version}-{arch}.tar.gz"
            assert sums[artifact.name] == sha256_file(artifact)
            shell = shutil_which("sh")
            if shell:
                subprocess.run([shell, "-n", str(kit_root / "device-test.sh")], check=True)
                subprocess.run([shell, str(kit_root / "device-test.sh"), "--help"], check=True, stdout=subprocess.DEVNULL)
    print("DEVICE-TEST KITS OK")


def check_root_installer() -> None:
    import re

    root_install = (ROOT / "install.sh").read_text(encoding="utf-8")
    template = (ROOT / "installer" / "install.sh").read_text(encoding="utf-8")
    assert "__REPO__" not in root_install, "root install.sh is still the unbaked template"
    match = re.search(r'REPO="\$\{OPENCODE_TERMUX_REPO:-([^}]+)\}"', root_install)
    assert match, "root install.sh has no baked repository"
    baked = match.group(1)
    assert re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", baked), baked
    assert root_install == template.replace("__REPO__", baked), "root install.sh is out of sync with installer/install.sh"
    sh = shutil_which("sh")
    if sh:
        subprocess.run([sh, "-n", str(ROOT / "install.sh")], check=True)


def check_toolchain_lock() -> None:
    """Every host tag used by scripts/bootstrap.py must have verified toolchain entries in upstream.lock.json."""
    lock = load_lock()
    bun_assets = lock["bun"]["assets"]
    ndk_assets = lock["toolchains"]["android_ndk"]["assets"]
    zig_versions = lock["toolchains"]["zig"]
    rustup = lock["toolchains"]["rustup_init"]
    assert lock["opentui"]["zig"] in zig_versions and lock["ghostty"]["zig"] in zig_versions
    for host in ("windows-x64", "linux-x64"):
        assert host in bun_assets and len(bun_assets[host].get("sha256", "")) == 64, f"Bun asset missing for {host}"
        assert host in ndk_assets and ndk_assets[host].get("url"), f"Android NDK asset missing for {host}"
        assert ndk_assets[host].get("sha1") or ndk_assets[host].get("sha256"), f"Android NDK checksum missing for {host}"
        assert host in rustup and len(rustup[host].get("sha256", "")) == 64, f"rustup-init missing for {host}"
        for version, entries in zig_versions.items():
            assert host in entries and len(entries[host].get("sha256", "")) == 64, f"Zig {version} missing for {host}"
    assert sorted(lock["patches"]) == sorted(p.name for p in (ROOT / "patches").glob("*.patch"))
    print("TOOLCHAIN LOCK OK")


def main() -> int:
    check_toolchain_lock()
    if len(sys.argv) > 1:
        release_dir = Path(sys.argv[1]).resolve()
        check_release(release_dir)
        check_device_kits(release_dir)
        print("RELEASE CHECKS PASSED")
        return 0
    check_root_installer()
    check_device_kits(ROOT / "dist" / "release" / json.loads((ROOT / "upstream.lock.json").read_text(encoding="utf-8"))["release"]["version"])
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp) / "a", Path(tmp) / "b"
        for out in (a, b):
            subprocess.run([sys.executable, str(ROOT / "scripts/package_release.py"), "--repo", REPO, "--out", str(out)], check=True)
        check_release(a)
        check_release(b)
        assert (a / "SHA256SUMS").read_bytes() == (b / "SHA256SUMS").read_bytes(), "packaging is not reproducible"
        # Sanity: manifest hashes equal between runs (timestamps are not part of the archives).
        print("REPRODUCIBLE PACKAGING OK")
    print("ALL RELEASE TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
