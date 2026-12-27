# OpenCode for Termux (native Android / Bionic build)

A **fresh, reproducible, from-source build of [OpenCode](https://opencode.ai) v2 for Termux** — compiled from the
official upstream sources and official toolchains, with no third-party Termux binaries, no `proot`, no glibc shims,
no `patchelf`, and no prebuilt "community" packages.

Official OpenCode releases only ship Linux glibc/musl, macOS and Windows executables. Termux runs on **Bionic**
(Android's libc), so the official Linux binary cannot run there. Instead of trusting unofficial prebuilt binaries
(which is how Termux users end up with malware/RATs), this repository contains everything needed to build OpenCode
natively for Bionic and to keep rebuilding it from real upstream releases.

| Component | Version / source |
| --- | --- |
| OpenCode | `v2.6.7` (`anomalyco/opencode`, commit `e78283a2217c8c7501c5b45a4687ab1781f8e8c2`) |
| OpenTUI (TUI renderer) | `v0.9.18` (`anomalyco/opentui`, commit `514532af…`), native `libopentui.so` built for Bionic |
| opencode-pty (persistent PTY + Ghostty VT daemon) | `0.6.1` from OpenCode's `packages/process-daemon`, Ghostty `ab0b9da…` |
| bun-pty (inline PTY) | `v0.4.11` (`sursaone/bun-pty`) with `portable-pty` 0.9.0 |
| Runtime | Bun `1.4.4` official Android base (`bun-linux-aarch64-android` / `bun-linux-x64-android`) |
| `@parcel/watcher-android-arm64` | `2.5.1` official npm package (checksum pinned) |
| Build toolchains | Android NDK `r30`, Zig `0.17.1` (OpenTUI), Zig `0.16.0` (Ghostty), Rust `1.90.0` |
| Release | `2.6.7-termux.1` |

Every pin, URL and checksum lives in [`upstream.lock.json`](upstream.lock.json).

---

## What you get

- **Native Bionic binaries** — `opencode.bin` is an Android PIE executable with interpreter `/system/bin/linker64`
  and only `libc.so`, `libm.so`, `libdl.so` as dependencies. No glibc, no `LD_LIBRARY_PATH` hacks to fake glibc, no
  PRoot, no root.
- **Full TUI** — the OpenTUI native renderer (`libopentui.so`) is cross-compiled for Android from the official
  OpenTUI `v0.9.18` source.
- **Working shell/terminal** — `opencode-pty` (OpenCode's persistent PTY daemon with Ghostty VT) and bun-pty's
  `librust_pty` are compiled for Android, so the shell tool and terminals work natively.
- **Works on Termux from F-Droid / GitHub** — Termux from the Play Store is outdated and unsupported (as usual).
- **One command install, verified updates, rollback.**

### Supported devices

| | Status |
| --- | --- |
| Android 9+ (API 28+) on **aarch64** (arm64-v8a, nearly all phones/tablets) | ✅ Supported, primary target |
| Android 9+ (API 28+) on **x86_64** (emulators, Chromebooks, WSA) | ✅ Supported (see limitations) |
| 32-bit ARM (`armeabi-v7a`) / `i686` | ❌ Not supported — Bun has no 32-bit Android runtime |
| Android 7–8 (API 24–27) | ⚠️ Untested; binaries target API 28 |
| Play Store Termux | ❌ Not supported (install Termux from F-Droid or GitHub) |

Disk space: the installed `opencode.bin` is ~220 MB (arm64) / ~227 MB (x86_64); the compressed release tarball is
~93–96 MB. Allow **600,000 KiB (~586 MiB) free for a fresh install** and **850,000 KiB (~830 MiB) free for an
update** — the tarball, extracted stage, verified rollback backup and new copy coexist briefly; the installer and
updater preflight free space and abort cleanly before writing. After an update the previous release stays as the
rollback backup (~210–217 MiB), so steady usage is ~420–435 MiB until the next update or `opencode-termux rollback`.

---

## Install

> Releases, installers and on-device updates are served from this repository's (`mini0n23/op-termux`) GitHub Releases,
> built by GitHub Actions from this source.

1. The root `install.sh` is baked for `mini0n23/op-termux`. Every push to `main` also runs the **Sync root installer**
   workflow, which re-bakes `OWNER/REPO` automatically (forks re-bake on push; no secrets needed, `GITHUB_TOKEN`).
2. Build/publish a release: go to **Actions → Build Termux release → Run workflow**, set `publish` to `true`
   (or push a tag such as `v2.6.7-termux.1`). The workflow bootstraps pinned toolchains, builds everything from
   source, runs the verification/tests, and publishes a GitHub Release containing:
   - `opencode-termux-2.6.7-termux.1-aarch64.tar.gz`
   - `opencode-termux-2.6.7-termux.1-x86_64.tar.gz`
   - `SHA256SUMS`, `install.sh`, `release.json`

   > Note: if a workflow fails at startup with `The job was not started because your account is locked due to a
   > billing issue`, clear the billing/spending-limit issue in **GitHub Settings → Billing** first. GitHub Actions for
   > public repositories is free once the account is in good standing.
3. On your phone, in Termux (short command — installer lives in the repo root):

```sh
curl -fsSL https://github.com/mini0n23/op-termux/raw/main/install.sh | sh
```

The same installer is attached to every release, so
`curl -fsSL https://github.com/mini0n23/op-termux/releases/latest/download/install.sh | sh` also works (or download it
and run `sh install.sh` after reading it). The installer:

- checks that you are on Termux/Android 9+ with a supported architecture;
- installs missing Termux dependencies with `pkg` (`ripgrep`, `libc++`, `ca-certificates`);
- downloads the tarball and `SHA256SUMS`, **verifies SHA-256**, extracts into a temp dir, verifies the internal
  file checksums, runs `opencode.bin --version` as a smoke test, then installs into `$PREFIX`:
  - `$PREFIX/bin/opencode` (launcher) and `$PREFIX/bin/opencode-termux` (manager)
  - `$PREFIX/libexec/opencode-termux/{opencode.bin,libtagfix.so}`
  - `$PREFIX/share/opencode-termux/{VERSION,manifest.json,FILES.sha256,licenses/}`

Then:

```sh
opencode                 # start OpenCode in the current directory
opencode-termux doctor   # verify the installation and Termux dependencies
```

### Test on your device before publishing

You can verify the exact release on your own Termux device **before anything appears on the repository's main/releases
page**. See [`docs/DEVICE_TEST.md`](docs/DEVICE_TEST.md) for the full guide. Short version:

1. **Local pre-publish kit (no GitHub):** `python3 scripts/package_device_test.py --arch aarch64` builds
   `dist/device-test/opencode-termux-device-test-<version>-aarch64.tar.gz` (use `x86_64` for Intel/AMD Termux; run
   `uname -m` in Termux to pick the matching kit). Copy the kit to the phone (Wi-Fi `python -m http.server` or
   `adb push`), then in Termux:

   ```sh
   tar -xzf opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz -C ~
   cd ~/opencode-termux-device-test-2.6.7-termux.1-aarch64
   sh device-test.sh
   ```

   It installs into an isolated prefix with an isolated `HOME`/XDG/DB under `~/.opencode-termux-test/` (your
   `$PREFIX/bin/opencode`, config and database are untouched; if `ripgrep`, `libc++` or `ca-certificates` are missing,
   the installer runs `pkg install` into Termux as usual, and the PTY socket directory uses Termux's short
   `$PREFIX/tmp`). Allow ~1 GB free while the kit is extracted and tested. Add `--real-prefix` to test replacing the
   real `$PREFIX` instead. It runs the installer's checksum/smoke checks, `doctor`, CLI checks, private and managed
   server/API checks, a real persistent-PTY create/read/remove test, an update+rollback cycle with the real binary
   when ≥ ~900 MB is free, and a 15-second TUI startup capture, then writes `~/opencode-termux-device-report.txt`.
   Exit code 0 means every check passed; `sh device-test.sh --cleanup` removes the isolated copy afterwards.
2. **Via GitHub Actions without publishing:** run **Build Termux release** with `publish` unchecked; download the
   `device-test-<version>` artifact from the Actions run (two kits, one per architecture) and use it as above.
   Nothing is created on the releases page.
3. **Draft release:** run the workflow with `publish=true, draft=true`; review and press Publish in GitHub only after
   the device test passes.

---

## Day-to-day usage

```sh
opencode                     # TUI in the current project
opencode run "fix the tests" # non-interactive prompt
opencode --help              # all upstream OpenCode commands
opencode-termux version      # installed release + upstream version + arch
opencode-termux doctor       # checksum check + dependency/environment diagnostics
opencode-termux update       # download, verify, smoke-test and install the latest release
opencode-termux rollback     # restore the previous installed release
opencode-termux uninstall    # remove binaries (keeps config, sessions, cache; add --purge to remove them)
```

- `opencode upgrade [args]` and its upstream alias `opencode update [args]` are routed to `opencode-termux update`
  (positional `VERSION` or `--version VERSION`, `--method METHOD` accepted); `opencode uninstall` is routed to
  `opencode-termux uninstall` (`--dry-run`, `--force` honored). Upstream's own self-updater is disabled at launch
  (`OPENCODE_DISABLE_AUTOUPDATE=1`), because it would try to install glibc binaries that cannot run on Android.
- `OPENCODE_TERMUX_VERSION=2.6.7-termux.1 opencode-termux update` (or `opencode-termux update 2.6.7-termux.1`)
  installs a specific release; `opencode-termux uninstall --dry-run` prints what would be removed without changing
  anything; `opencode-termux rollback` verifies the backup's checksums before restoring it.
- `OPENCODE_TERMUX_REPO=owner/repo` or `OPENCODE_TERMUX_BASE_URL=https://mirror/...` can point the manager at a
  mirror/another repository (the default repository is baked into the installed manager at release time; see
  `opencode-termux help`).

### What the launcher sets

`$PREFIX/bin/opencode` prepares the runtime environment and `exec`s `opencode.bin`:

- `LD_PRELOAD=$PREFIX/libexec/opencode-termux/libtagfix.so` — disables Bionic software heap pointer tagging for the
  process (see [Native pieces](#native-pieces)). Without this, Bun/OpenTUI hit "pointer tag truncated" aborts on
  Android 11+ arm64.
- `LD_LIBRARY_PATH` includes `$PREFIX/lib` so `@parcel/watcher`'s Android binding can load Termux's
  `libc++_shared.so`.
- `TMPDIR` defaults to `$PREFIX/tmp` (relative values are replaced) and is created if missing. `OPENCODE_PTY_SOCKET_DIR`
  defaults to `$TMPDIR`, except a path longer than 45 characters falls back to Termux's
  `/data/data/com.termux/files/usr/tmp` when available: `opencode-pty` appends `/opencode-pty-<uid>/<32 hex>.sock`,
  which must fit Android's 108-byte `sun_path`. Set an explicit short absolute path if you use a custom prefix.
  Paths in `$PREFIX`, `TMPDIR` and the socket directory should not contain spaces or colons (Bionic splits
  `LD_PRELOAD`/`LD_LIBRARY_PATH` on those); both variables are prepended to any existing values and inherited by
  OpenCode's child processes (shell tool, terminals, background server).
- `OPENCODE_DISABLE_AUTOUPDATE=1`, and XDG directories default to `~/.config`, `~/.local/share`, `~/.cache`,
  `~/.local/state`.

---

## Staying up to date with real upstream releases

Two layers keep the build current without trusting unreviewed binaries:

1. **Automatic upstream tracking (in your GitHub repo).** The `Upstream release watch` workflow runs daily. It asks
   GitHub for the latest stable `anomalyco/opencode` release. A new release is only accepted when its component pins
   still match this build (same Bun, OpenTUI, `@opencode/pty`, bun-pty, Ghostty versions). If compatible, the
   workflow updates `upstream.lock.json` (new tag/commit and a new `<version>-termux.1` release version), commits it,
   and calls the same build workflow that compiles everything from the new pinned source, runs the tests, and
   publishes the GitHub release. If upstream changed a component, the workflow stops with a clear error listing what
   must be refreshed (patch anchors/version pins) — nothing unreviewed is published. You can also run
   `python3 scripts/check_upstream.py` locally (add `--update` to bump the lock).
2. **On-device update.** `opencode-termux update` (or `opencode upgrade`) fetches the latest release from your
   repo, verifies `SHA256SUMS` and the internal file checksums, smoke-tests the new binary, backs up the current
   version (one backup) and installs. `opencode-termux rollback` restores the backup.
3. **Local release fallback (no GitHub Actions needed).** If GitHub Actions is unavailable (for example an
   account-level billing lock), the same compatibility-gated pipeline can run on a machine that has the bootstrapped
   toolchains and a clean `main` checkout with push credentials:
   ```sh
   python scripts/local_release.py --check    # report whether a compatible upstream update exists
   python scripts/local_release.py --update   # rebuild, test, push the lockfile and publish the release
   python scripts/local_release.py --ensure-release  # verify or repair the current release assets
   ```
   It uses `GITHUB_TOKEN`/`GH_TOKEN` or the stored Git credential helper, stops without changes if upstream moved a
   pinned component, and pushes/publishes only after the build and test suite pass. On Windows,
   `scripts/run_local_release.ps1` wraps it for Task Scheduler and logs to `.tools/logs/local-release.log` (the PC
   must be on at the scheduled time).

Step-by-step instructions for updating upstream pins, refreshing patches when the compatibility gate stops, and
making/publishing your own changes are in [`docs/UPDATING.md`](docs/UPDATING.md).

---

## Security model

The concern that motivated this project: Termux builds of OpenCode circulating on GitHub have contained malware/RATs.
This project removes third-party prebuilt binaries from the trust chain:

- **Only official sources.** OpenCode (`anomalyco/opencode`), OpenTUI (`anomalyco/opentui`), Ghostty
  (`ghostty-org/ghostty`), bun-pty (`sursaone/bun-pty`), Bionic runtime (Bun from `oven-sh/bun`), NDK (Google),
  Zig (ziglang.org), Rust (rust-lang.org) and the official `@parcel/watcher-android-arm64` npm tarball. No binaries
  from unverified forks or "Termux opencode" repositories are downloaded or executed.
- **Everything is pinned and hash-verified** in `upstream.lock.json`: source commits, Bun release assets
  (SHA-256 from Bun's `SHASUMS256.txt`), Zig archives (SHA-256), NDK (Google's SHA-1 + SHA-256 for the Windows
  archive used locally), Rust toolchain, rustup-init and the npm tarball (`sha512` integrity + SHA-256). Upstream's
  build also verifies the Bun zip's checksum against Bun's release `SHASUMS256.txt`, and the release workflow
  re-verifies every file.
- **Minimal, auditable patches** (`patches/*.patch`, every hunk is ours and explained below). Patches must apply
  cleanly to the exact pinned commit; the build fails otherwise.
- **Artifacts are verified** (`scripts/verify_artifact.py`, `scripts/build_native.py`):
  - every native library is the expected Android ELF, has only Bionic system `NEEDED` libraries, no RPATH/RUNPATH,
    no glibc markers, and **every undefined symbol resolves against the NDK API 28 Bionic stubs**;
  - the final `opencode.bin` is an Android PIE with `/system/bin/linker64` and embeds the exact bytes of our
    `libopentui.so`, `opencode-pty`, `librust_pty*.so` and (arm64) `watcher.node` (hash-checked);
  - all embedded ELF images target the same architecture.
- **Installer/updater fail closed**: SHA-256 mismatch, missing checksum entry, failed internal checksum, or a failed
  `--version` smoke test abort before any installed file is touched. Transport is HTTPS from GitHub; checksums are
  additionally pinned in the release's `SHA256SUMS`.
- **Reproducible packaging** (`tests/test_release.py`): tarballs are deterministic (sorted entries, fixed mtime/uid/
  gid, zeroed gzip timestamp); running the packager twice yields identical `SHA256SUMS`.
- **No secrets, no telemetry, no extra network code.** The only additions on top of upstream OpenCode are the
  patches listed below and the launcher/manager shell scripts in `installer/`, which you can read in full. The
  workflow uses only GitHub's own `GITHUB_TOKEN` with `contents: write` (no third-party actions beyond pinned
  `actions/checkout`, `actions/cache`, `actions/upload-artifact`, `actions/download-artifact`).

### What we patch, and why

| Patch | File(s) | Purpose |
| --- | --- | --- |
| `opencode-android.patch` | `packages/cli/script/build.ts` | Adds Android targets (`opencode-linux-arm64-android`, `opencode-linux-x64-android`) compiled with Bun's official Android runtime; resolves `@opencode/pty`, OpenTUI and Bionic libraries from the musl slots we fill with Android builds; loads `@parcel/watcher-android-arm64` on arm64 (and a clean fallback on x64); disables Iroh's native binding on Android; defines `OPENTUI_LIBC=musl` so OpenTUI picks our library slot. |
| | `packages/core/src/filesystem/watcher.ts` | Treats `process.platform === "android"` as inotify for the file watcher backend. |
| | `packages/process-daemon/build.rs` | Passes `aarch64-linux-android.28` / `x86_64-linux-android.28` to Ghostty's build for Android; Ghostty's own `pkg/android-ndk` integration supplies the Bionic sysroot. |
| `opentui-android.patch` | `packages/native/build.zig`, `packages/native/src/android-shim.c` | Builds `libopentui.so` for Android: NDK sysroot via `--libc`, Bionic include paths and API macros for C/translate-c, no `libpthread`, no static archive/libc++ bundling on Android, skips FFmpeg video on Android, adds a `pthread_tryjoin_np` shim (Bionic lacks it). |
| `ghostty-android.patch` | `build.zig`, `src/build/GhosttyBench.zig` | Lib-VT-only Android builds skip the benchmark helpers (which would eagerly fetch fontconfig/libxml2) and skip the shared library (only the static `libghostty-vt.a` is needed; avoids versioned `.so` symlinks that fail on Windows build hosts). |
| `bun-pty-android.patch` | `rust-pty/Cargo.toml`, `rust-pty/Cargo.lock` | Moves `portable-pty` from 0.8.1 to 0.9.0 (`serial2`), which supports Android/Bionic, so `librust_pty` builds for Android. |
| `scripts/patch_deps.py` | installed `@opentui/core` JS (anchored replacement) | Teaches the bundled OpenTUI loader that `android` uses the Linux asset table and the musl package slot (where our Bionic `libopentui.so` is placed), and swaps the musl-slot `.so`/daemon/bun-pty library files for our Android builds. |

No other upstream code is modified. The launcher/manager/tagfix sources are in `installer/` and `native/`.

### Native pieces

- **`opencode.bin`** — OpenCode CLI+TUI compiled by `bun build --compile` using Bun 1.4.4's official Android base
  (`bun-linux-aarch64-android` / `bun-linux-x64-android`). Built with `--skip-web-ui` (headless) and
  `--skip-ripgrep` (ripgrep comes from Termux's `pkg install ripgrep` and is found on `PATH`).
- **`libopentui.so`** — OpenTUI's Zig renderer, compiled with Zig 0.17.1 against NDK r30 Bionic headers/stubs
  (API 28). Links only `libc.so`, `libm.so`, `libdl.so`; C++ standard library is linked statically.
- **`opencode-pty`** — OpenCode's Rust PTY/terminal daemon (`packages/process-daemon`) with Ghostty's VT library,
  compiled with Rust 1.90.0 + Zig 0.16.0 + NDK r30 for Android.
- **`librust_pty*.so`** — bun-pty's Rust PTY library, compiled with Rust 1.90.0 + NDK r30.
- **`libtagfix.so`** — 4 KB `LD_PRELOAD` library whose constructor disables Bionic heap pointer tagging for the
  process via `mallopt(M_BIONIC_SET_HEAP_TAGGING_LEVEL, 0)` (Android 12+) or `android_mallopt(8, …)` (Android 11).
  Bun/JavaScriptCore and OpenTUI assume pointers fit in 53 bits; tagged pointers (`0xb4…`) cause aborts/guard
  failures. Source: [`native/tagfix/tagfix.c`](native/tagfix/tagfix.c).

### Known limitations (honest list)

- **Device coverage**: both architectures passed the full 32-check device-test suite on Android:
  - **aarch64**: real phone (Samsung SM-S928N, Android 17 / API 37, arm64-v8a, Termux isolated mode, 2026-12-27).
  - **x86_64**: Android 11 / API 30 AOSP x86_64 emulator with official Termux v0.118.3 x86_64 (isolated mode,
    2026-12-27). On the same emulator, the real Termux prefix was also tested: live install from the GitHub release,
    `opencode-termux doctor` (all checks passed), TUI rendered in the Termux terminal, a real prompt to the bundled
    free `Big Pickle` model returned `X64_OK` (3.8 s), `opencode-termux update --force` against the live release,
    and `opencode-termux rollback`. Physical x86_64 hardware (Chromebooks/WSA) was not tested separately.
  If something fails on your device, run `opencode-termux doctor` and open an issue with the output and
  `~/.local/share/opencode/log/opencode.log`.
- **Web UI / `opencode serve` web client is not bundled**: the CLI is built with `--skip-web-ui` because the
  optional Rune Web UI requires an additional Rust/WASM build. The TUI, CLI, server API, shell tool and terminals are
  included.
- **x86_64 Android**: there is no official `@parcel/watcher-android-x64` binding, so recursive directory watching
  falls back to non-native watching; the arm64 build embeds the official watcher binding. Bun 1.4.4's
  `bun-linux-x64-android-baseline` archive ships byte-identical runtime to `bun-linux-x64-android`, so only one
  x86_64 artifact is produced.
- **Disabled on Android by design**: Iroh machine links (no Android native binding), FFmpeg video decoding in
  OpenTUI (no Android FFmpeg build; images still work), and fff native file finder (not bundled; ripgrep fallback is
  used).
- **32-bit ARM and i686 are unsupported** because Bun does not provide a 32-bit Android runtime.
- Termux dependencies: `ripgrep`, `libc++` and `ca-certificates` (the installer runs `pkg install` if missing).

---

## Build from source (developers / auditors)

Requirements: Python 3.12+, Git, ~6 GB free disk, internet access. Works on Linux (used by CI, `ubuntu-24.04`) and
Windows 10/11 (x64, **no admin rights or MSVC needed** — the bootstrap downloads MinGW-w64 + the GNU Rust host
toolchain and everything stays inside `.tools/`).

```sh
python3 scripts/bootstrap.py        # downloads + verifies NDK r30, Zig 0.17.1/0.16.0, Bun 1.4.4, Rust 1.90.0 (+ MinGW on Windows)
python3 scripts/prepare_sources.py  # shallow-fetches OpenCode/OpenTUI/Ghostty/bun-pty at pinned commits, applies patches, stages watcher npm package
python3 scripts/build_native.py     # builds + verifies libopentui.so, opencode-pty, librust_pty, libtagfix.so for arm64 + x64
python3 scripts/build_cli.py        # installs workspace deps, swaps Android natives into the musl slots, builds + verifies opencode.bin (arm64 + x64)
python3 scripts/package_release.py --repo <owner>/<repo>
python3 scripts/bake_installer.py <owner>/<repo>  # writes root install.sh (the sync workflow does this on push)
python3 scripts/package_device_test.py --arch all # builds per-arch device-test kits (also uploaded by CI)
python3 tests/test_release.py       # deterministic packaging, device kits + content/hash checks
python3 tests/test_upstream.py      # upstream-watch update gate (compatible bump vs incompatible reject)
bash tests/test_installer.sh dist/release/2.6.7-termux.1   # install/update/rollback/doctor/uninstall flows (needs bash)
```

Outputs: `dist/build/opencode-android-{arm64,x64}` and `dist/release/2.6.7-termux.1/` (tarballs, `install.sh`,
`release.json`, `SHA256SUMS`).

Useful individual checks:

```sh
python3 scripts/verify_artifact.py dist/build/opencode-android-arm64 --arch arm64
python3 scripts/check_upstream.py            # is there a newer upstream OpenCode release?
python3 scripts/check_upstream.py --update   # bump lock if compatible (same gate as the scheduled workflow)
```

### Repository layout

```
upstream.lock.json              every pin, URL and checksum
patches/                        minimal patches to upstream sources (see table above)
native/tagfix/tagfix.c          LD_PRELOAD helper disabling Bionic heap pointer tagging
install.sh                      ready-to-run installer at the repo root (OWNER/REPO baked by the sync workflow)
installer/launcher.sh           $PREFIX/bin/opencode template
installer/opencode-termux.sh    $PREFIX/bin/opencode-termux manager template
installer/install.sh            installer template (__REPO__ placeholder; baked into root/release copies)
installer/device-test.sh        on-device pre-publish test runner (shipped in the device-test kits)
scripts/                        bootstrap, source prep, native/CLI builds, verification, packaging, upstream check
scripts/bake_installer.py       bakes OWNER/REPO into the root install.sh
scripts/package_device_test.py  builds per-arch device-test kits from a packaged release
docs/DEVICE_TEST.md             how to verify a release on your Termux device before publishing
docs/UPDATING.md                how to update from upstream and make/publish your own changes
tests/                          release, device-kit & installer/updater tests
.github/workflows/build.yml     build + verify + publish release (tag push, manual run, reusable)
.github/workflows/upstream-watch.yml  daily upstream check -> lock bump -> build -> release
.github/workflows/sync-installer.yml  on push to main: bake OWNER/REPO into root install.sh
```

### Release verification data (this local build, 2026-12-27)

Built with the scripts above on Windows 11 x64 (GCC MinGW-w64 16.2, Rust 1.90.0, Zig 0.16.0/0.17.1, NDK r30,
Bun 1.4.4). `dist/release/2.6.7-termux.1/` was produced with `--repo mini0n23/op-termux`; GitHub CI builds bake
the same repository name (Linux-built binaries/archives can still differ in bytes because of toolchain build IDs).

```
opencode.bin (arm64)   220,078,456 bytes  sha256 8b48c4ea2ae39ca3a5f03ebdd1e9aa33b46bbd659e1b3f3740d7b4542cb451eb
  aarch64 PIE, interp /system/bin/linker64, NEEDED libc.so, libm.so, libdl.so
  embedded: libopentui.so (d5729f17a2f58b9e…), opencode-pty (5aa8b62e96176d1c…),
            librust_pty_arm64.so (68667934538415cd…), watcher.node (f65c985bfc145c7c…)
opencode.bin (x86_64)  227,154,544 bytes  sha256 5ebfe69cea64599a7a2aef8bd338897aa29cf9eeb78cc4a01e90a49696677337
  x86_64 PIE, interp /system/bin/linker64, NEEDED libc.so, libm.so, libdl.so
  embedded: libopentui.so (de8b22726736b00e…), opencode-pty (545cc5b4edeb6110…),
            librust_pty.so (1fc9780e82c93088…)
native libs: each verified to have zero unresolved symbols against the NDK API 28 Bionic stubs.
local release artifacts (repo baked as mini0n23/op-termux; rebuilt fresh from clean checkouts):
  opencode-termux-2.6.7-termux.1-aarch64.tar.gz  93,329,641 bytes  sha256 6a2efc4e642ae2bd500e955260f07aec84e749f14d5130fa5b26cdf4c683f898
  opencode-termux-2.6.7-termux.1-x86_64.tar.gz   95,966,438 bytes  sha256 5ff90ae51795974ef5c9e7f2d84be12feecbacaedf7181c9b52214ec4c847c29
  install.sh (release asset)                     9,296 bytes       sha256 9c3871b86b8173728d9d52fac8c456db55429259441b2b81f9e1e00aafe64b3f
  install.sh (repo root)                         9,296 bytes       sha256 9c3871b86b8173728d9d52fac8c456db55429259441b2b81f9e1e00aafe64b3f
  release.json                                   412 bytes         sha256 cf17a2520c5e1d414a302e37cce0d1958b0406b840d51b72559a1772febd98e1
  SHA256SUMS                                     379 bytes         sha256 b0d53f1be51436fb6291a43014cf28828ddbdd4f2767197e6fb9d10473823a00
device-test kits (for pre-publish checks on a real phone; also uploaded by the build workflow):
  opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz  93,062,675 bytes  sha256 78f3955b50f04062e1f8c9ce31d470557a7c7905029ea88c0898a28de67c47b2
  opencode-termux-device-test-2.6.7-termux.1-x86_64.tar.gz   95,703,110 bytes  sha256 1c577e9fceb12192ea3e80a71ba9a3bc019cf831186b1a5f41658436f637413b
```

On-device verification (2026-12-27):
- **aarch64** — Samsung SM-S928N, Android 17 / API 37, arm64-v8a, aarch64 kit in isolated mode: **32/32 checks
  passed** — environment/kit checks, install (`SHA256SUMS`, `FILES.sha256`, `--version` smoke test), `doctor`,
  CLI/help/debug paths, standalone `/api/info` (`version=2.6.7`, `persistentPty=true`), managed service
  start/status, bundled `models` catalog, persistent PTY create/exec/read/remove/shutdown, real-binary update and
  rollback, and a 15 s TUI PTY smoke test.
- **x86_64** — Android 11 / API 30 AOSP x86_64 emulator, official Termux v0.118.3 x86_64, x86_64 kit in isolated
  mode: **32/32 checks passed** (same suite). Real Termux prefix on the same emulator: live install from the GitHub
  release (`Checksum OK`, `File checksums OK`, `Smoke test OK`), `opencode-termux doctor` all checks passed, TUI
  rendered in the Termux terminal, a real prompt to the bundled free `Big Pickle` model returned `X64_OK` (3.8 s,
  8.2 tok/s), `opencode-termux update --force` succeeded against the live release, and `opencode-termux rollback`
  restored `2.6.7-termux.1`. Physical x86_64 hardware was not available for a separate test.

ShellCheck 0.10.0 (`-s sh`, no findings) passes on the launcher, manager, installer, root `install.sh` and
`device-test.sh`; actionlint 1.7.7 reports no issues on all four workflows. The test suite also installs through the
root `install.sh`, builds/validates both device-test kits, refuses a corrupted rollback backup, checks
`uninstall --dry-run`, and exercises positional update targets and the `opencode update` alias.

The release binaries are compiled from clean upstream checkouts (no forked or community Termux repository is used);
after deleting `upstream/`, `.tools/src/`, `.tools/natives/` and `dist/`, the full pipeline above was rerun end-to-end
and reproduced passing release/installer tests. Hashes can differ between rebuilds only because Zig/Rust build IDs
and embedded payload layout reflect the build host/toolchain cache; the verification and tests are part of every CI run.

(Local hashes depend on the baked repository name; CI runs `sha256sum -c SHA256SUMS` and the tests on every build.)

---

## Troubleshooting (Termux)

- **`opencode: command not found`** — `$PREFIX/bin` should be on `PATH` in Termux; open a new session or run
  `hash -r`.
- **Run `opencode-termux doctor`** — it checks installed file checksums, architecture vs `manifest.json`, required
  tools, `rg`/`libc++_shared.so`, `libtagfix.so`, `TMPDIR` writability, PTY socket directory length, and runs the
  installed launcher's `--version` as a smoke test. Fix hints are printed next to each failure.
- **TUI crashes immediately or shows pointer/tag errors** — make sure you launch through the installed
  `$PREFIX/bin/opencode` wrapper (it sets `LD_PRELOAD=…/libtagfix.so`); running `opencode.bin` directly bypasses the
  pointer-tagging fix and environment setup.
- **Shell tool / terminal fails to start** — `pkg install libc++ ripgrep`, ensure `$TMPDIR` is writable, and check
  the PTY socket path length: the socket is `$OPENCODE_PTY_SOCKET_DIR/opencode-pty-<uid>/<32 hex>.sock` and must be
  ≤ 107 bytes. With a custom/isolated prefix or long `TMPDIR`, export a short directory, e.g.
  `OPENCODE_PTY_SOCKET_DIR=/data/data/com.termux/files/usr/tmp opencode`, then run `opencode-termux doctor`.
- **File search finds nothing** — `pkg install ripgrep` (the launcher does not bundle `rg`).
- **Installer stops at `pkg install -y ripgrep failed`** — the Termux package mirror returned an error (for example
  HTTP 429 rate limit) or is unreachable. Run `termux-change-repo` (or switch mirrors and `pkg install -y ripgrep`),
  then re-run the installer. This is a Termux package-mirror issue, not an OpenCode download failure.
- **Update fails with checksum mismatch** — the download is corrupt or `SHA256SUMS` does not match the artifact;
  nothing was changed. Retry on a stable connection, or install a specific version with
  `opencode-termux update --version 2.6.7-termux.1`.
- **Update fails with "not enough free space" / ENOSPC** — free ~830 MiB and retry; the preflight refuses before
  downloading when less than 850,000 KiB (~830 MiB) is available. `rollback` verifies the backup's checksums and refuses a corrupt
  or incomplete backup without touching the current install. Note that re-running `install.sh` is a fresh install:
  it removes any stale rollback backup (use `opencode-termux update --force` to reinstall while keeping rollback).
- **Logs** — `~/.local/share/opencode/log/opencode.log` (add `OPENCODE_LOG_LEVEL=DEBUG` for more detail, and redact
  secrets before sharing).

## License

MIT (see [`LICENSE`](LICENSE)). Bundled third-party components retain their licenses; copies are included in each
release under `share/opencode-termux/licenses/`. See [`SECURITY.md`](SECURITY.md) for the security policy.
