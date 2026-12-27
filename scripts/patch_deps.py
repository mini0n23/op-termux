#!/usr/bin/env python3
"""Patch OpenCode's installed node_modules for a native Android (Termux) build.

Upstream OpenCode only knows glibc and musl Linux builds. For Android we:

1. Teach the bundled @opentui/core runtime that `process.platform === "android"`
   uses the Linux asset table and resolves the musl package slot. Our own
   bionic `libopentui.so` is placed in that slot.
2. Swap @opentui/core's Linux musl `libopentui.so` for our bionic build.
3. Swap @opencode/pty's Linux musl `opencode-pty` daemon for our bionic build.
4. Swap bun-pty's `librust_pty*.so` for our bionic build (embedded via require).
5. Install @parcel/watcher-android-arm64 (official parcel-bundler npm package)
   where the Bun resolver looks for it.
6. Make @effect/platform-node create its `node:http` require from `import.meta.url` instead of `__filename`: Bun's
   bundler substitutes the build-host path (e.g. `C:\\...` on Windows), which Android's POSIX `createRequire`
   rejects, crashing the server/TUI at startup.

Every text edit is anchored and must match exactly once, so an upstream bump
that changes these files fails the build loudly instead of silently shipping a
broken or partially patched runtime.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

NATIVE_FILES = {
    "arm64": {
        "opentui": "libopentui.so",
        "pty": "opencode-pty",
        "rust_pty": "librust_pty_arm64.so",
    },
    "x64": {
        "opentui": "libopentui.so",
        "pty": "opencode-pty",
        "rust_pty": "librust_pty.so",
    },
}


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"patch_deps: {label}: expected exactly 1 match, found {count}")
    return text.replace(old, new, 1)


def patch_opentui_loader(files: list[Path]) -> None:
    target_old = """function getCurrentNodeAssetTarget() {
  const libc = process.env.OPENTUI_LIBC;
  if (process.platform === "linux" && libc !== undefined && libc !== "" && libc !== "glibc" && libc !== "musl") {
    throw new Error(`On Linux, OPENTUI_LIBC must be unset, empty, "glibc", or "musl", got ${JSON.stringify(libc)}`);
  }
  return {
    platform: process.platform,
    arch: process.arch,
    ...process.platform === "linux" && libc === "musl" ? { libc } : {}
  };
}"""
    target_new = """function getCurrentNodeAssetTarget() {
  const libc = process.env.OPENTUI_LIBC;
  // OpenCode Termux: Android is not in OpenTUI's asset table. Its bionic libraries are installed in the Linux musl
  // package slot, so resolve as linux + musl there.
  const platform = process.platform === "android" ? "linux" : process.platform;
  if (platform === "linux" && libc !== undefined && libc !== "" && libc !== "glibc" && libc !== "musl") {
    throw new Error(`On Linux, OPENTUI_LIBC must be unset, empty, "glibc", or "musl", got ${JSON.stringify(libc)}`);
  }
  return {
    platform,
    arch: process.arch,
    ...platform === "linux" && libc === "musl" ? { libc } : {}
  };
}"""
    resolve_old = """  if (process.platform === "linux") {
    if (process.arch === "x64") {
      if (process.env.OPENTUI_LIBC === "musl") {
        return (await import("@opentui/core-linux-x64-musl")).default;"""
    resolve_new = """  if (process.platform === "linux" || process.platform === "android") {
    if (process.arch === "x64") {
      if (process.env.OPENTUI_LIBC === "musl") {
        return (await import("@opentui/core-linux-x64-musl")).default;"""
    changed = 0
    already = 0
    for path in files:
        text = path.read_text(encoding="utf-8")
        if "function getCurrentNodeAssetTarget()" not in text:
            continue
        if "OpenCode Termux: Android is not in OpenTUI's asset table" in text:
            already += 1
            continue
        text = replace_once(text, target_old, target_new, f"{path.name}: getCurrentNodeAssetTarget")
        if path.name.startswith("chunk-bun-"):
            text = replace_once(text, resolve_old, resolve_new, f"{path.name}: resolveNativeLibraryPath")
        path.write_text(text, encoding="utf-8", newline="\n")
        changed += 1
    if changed == 0 and already == 0:
        raise SystemExit("patch_deps: no @opentui/core loader file was patched")


def find_store_package(node_modules: Path, prefix: str) -> Path:
    bun_dir = node_modules / ".bun"
    matches = sorted(p for p in bun_dir.glob(prefix) if p.is_dir())
    if len(matches) != 1:
        raise SystemExit(f"patch_deps: expected one .bun package matching {prefix!r}, found {[m.name for m in matches]}")
    return matches[0]


def copy_native(src: Path, dest: Path) -> None:
    if not src.is_file():
        raise SystemExit(f"patch_deps: missing native artifact {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Overwrite through junctions/symlinks without replacing the link itself.
    if dest.exists():
        dest.chmod(0o755)
    shutil.copyfile(src, dest)
    dest.chmod(0o755)
    print(f"  installed {dest.name} <- {src} ({dest.stat().st_size} bytes)")


def patch_effect_platform_node(upstream: Path) -> None:
    pkg = find_store_package(upstream / "node_modules", "@effect+platform-node@*") / "node_modules" / "@effect" / "platform-node"
    http = pkg / "dist" / "internal" / "http.js"
    text = http.read_text(encoding="utf-8")
    if "OpenCode Termux: createRequire from import.meta.url" in text:
        print(f"  already patched {http.relative_to(upstream)}")
        return
    old = 'const require = /*#__PURE__*/createRequire(typeof __filename === "string" ? __filename : import.meta.url);'
    new = (
        "// OpenCode Termux: createRequire from import.meta.url. Bun's bundler replaces __filename with the build-host\n"
        "// path (C:\\... on Windows), which POSIX createRequire on Android rejects at runtime.\n"
        "const require = /*#__PURE__*/createRequire(import.meta.url);"
    )
    text = replace_once(text, old, new, f"{http.name}: createRequire")
    http.write_text(text, encoding="utf-8", newline="\n")
    print(f"  patched {http.relative_to(upstream)}")


def install_parcel_watcher(upstream: Path, vendor_dir: Path) -> None:
    src = vendor_dir / "watcher-android-arm64"
    if not src.is_dir():
        raise SystemExit(f"patch_deps: missing {src} (official @parcel/watcher-android-arm64 package)")
    dest_root = upstream / "packages" / "core" / "node_modules" / "@parcel"
    dest = dest_root / "watcher-android-arm64"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    shutil.copyfile(src / "watcher.node", dest / "watcher.node")
    manifest = json.loads((src / "package.json").read_text(encoding="utf-8"))
    # Bun's bundler filters packages by their os/cpu fields. This copy is only used as an explicit bundle input for
    # the Android target, so drop those fields from the staged copy (the upstream tarball stays untouched).
    manifest.pop("os", None)
    manifest.pop("cpu", None)
    (dest / "package.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (dest / "LICENSE").write_text((src / "LICENSE").read_text(encoding="utf-8"), encoding="utf-8")
    print(f"  staged {dest.relative_to(upstream)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--natives", required=True, type=Path)
    parser.add_argument("--vendor", required=True, type=Path)
    parser.add_argument("--arch", action="append", choices=sorted(NATIVE_FILES), default=None)
    args = parser.parse_args()

    upstream = args.upstream.resolve()
    natives = args.natives.resolve()
    vendor = args.vendor.resolve()
    archs = args.arch or ["arm64", "x64"]
    node_modules = upstream / "node_modules"

    patch_effect_platform_node(upstream)

    print("Patching @opentui/core loader")
    core = upstream / "packages" / "cli" / "node_modules" / "@opentui" / "core"
    patch_opentui_loader(sorted(core.glob("chunk-bun-*.js")) + [core / "node-assets.js"])

    for arch in archs:
        files = NATIVE_FILES[arch]
        native_dir = natives / f"android-{arch}"
        print(f"Installing Android/{arch} native artifacts")

        opentui_pkg = find_store_package(node_modules, f"@opentui+core-linux-{arch}-musl@*") / "node_modules" / "@opentui" / f"core-linux-{arch}-musl"
        copy_native(native_dir / files["opentui"], opentui_pkg / "libopentui.so")

        pty_pkg = find_store_package(node_modules, f"@opencode+pty-linux-{arch}-musl@*") / "node_modules" / "@opencode" / f"pty-linux-{arch}-musl"
        copy_native(native_dir / files["pty"], pty_pkg / "bin" / "opencode-pty")

        bun_pty = find_store_package(node_modules, "bun-pty@*") / "node_modules" / "bun-pty" / "rust-pty" / "target" / "release"
        copy_native(native_dir / files["rust_pty"], bun_pty / files["rust_pty"])

    install_parcel_watcher(upstream, vendor)
    return 0


if __name__ == "__main__":
    sys.exit(main())
