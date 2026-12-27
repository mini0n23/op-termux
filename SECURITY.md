# Security policy

## Reporting a vulnerability

Open an issue in this repository (or a private security advisory on GitHub if the repository has advisories enabled)
with the affected release version, your device/Android version, `opencode-termux doctor` output and reproduction
steps. Please redact API keys, tokens and personal paths/log content before posting logs.

If you believe a **published release artifact** does not match what this repository's workflow builds from the
pinned sources/checksums, treat it as a supply-chain incident: do not run it, compare the release's `SHA256SUMS`
against the workflow run logs, and report it immediately.

## What this project does to prevent malicious builds

Termux users have been targeted by unofficial "opencode for Termux" repositories that ship modified binaries, RATs
or malware. This repository's threat model is therefore: **do not trust any prebuilt Termux binary; build everything
from official pinned sources and verifiable toolchains, and make every step auditable.**

- **Upstream sources are pinned by commit** in `upstream.lock.json`:
  `anomalyco/opencode` (tag `v2.6.7`, commit `e78283a2…`), `anomalyco/opentui` (`v0.9.18`, `514532af…`),
  `ghostty-org/ghostty` (`ab0b9da…`), `sursaone/bun-pty` (`v0.4.11`, `a582ae17…`).
- **Toolchains and downloads are checksum-verified**: Bun release archives against Bun's `SHASUMS256.txt`
  (upstream's own build also re-verifies the zip before using it), Zig `.tar.xz`/`.zip` SHA-256 from ziglang.org,
  NDK r30 SHA-1 from Google's repository manifest (SHA-256 additionally pinned for the Windows archive), the official
  `@parcel/watcher-android-arm64` npm tarball by registry integrity (sha512) plus SHA-256, and rustup-init by SHA-256.
- **No third-party prebuilt binaries are used.** The only npm `watcher.node` is the official parcel-bundler
  package. `ripgrep` comes from Termux's own package repository, not from this project.
- **Patches are minimal and strict.** `patches/*.patch` are applied with `git apply --check`; every variation from
  upstream is visible in those files (build configuration, platform detection, Android PTY wrapper) and documented in
  the README. `scripts/patch_deps.py` performs anchored text replacements in installed `@opentui/core` JS and fails
  if an anchor does not match exactly once.
- **Every native artifact is verified before packaging**:
  - ELF class/machine/type and Android interpreter `/system/bin/linker64`;
  - only Bionic system libraries in `DT_NEEDED`, no `RPATH`/`RUNPATH`, no glibc markers;
  - every undefined dynamic symbol resolves against the NDK's API 28 Bionic stub libraries.
- **The final executable is verified**: the exact bytes of our `libopentui.so`, `opencode-pty`, `librust_pty*.so`
  and (arm64) `watcher.node` must be embedded in `opencode.bin`; all embedded ELF images must match the target
  architecture; `opencode.bin` must be an Android PIE linked against `/system/bin/linker64`.
- **Installer and updater fail closed**: they require a matching SHA-256 in the release `SHA256SUMS`, verify the
  archive's internal `FILES.sha256` and `VERSION`, and run the staged binary's `--version` as a smoke test before
  modifying the installed files. Any failure aborts without touching the installation. Updates keep one previous
  version for `opencode-termux rollback`.
- **Upstream auto-update is disabled** in the launcher (`OPENCODE_DISABLE_AUTOUPDATE=1`), and `opencode upgrade` /
  `opencode uninstall` are routed to the verified `opencode-termux` manager. The upstream updater would fetch glibc
  binaries that cannot run on Android, and an unverified self-update path is undesirable.
- **Upstream watching has a compatibility gate**: the scheduled workflow only auto-bumps and publishes when the new
  upstream release uses the exact component versions this build was reviewed against. Otherwise it stops and asks a
  human to refresh pins/patches; it never silently pulls new dependency versions.
- **CI uses pinned GitHub Actions** by full commit SHA and only `GITHUB_TOKEN` (no third-party actions, no external
  secrets). Releases are built on GitHub-hosted `ubuntu-24.04` runners from this repository's committed source.
- **Reproducible packaging**: tarballs are deterministic (fixed mtime/uid/gid, sorted entries, zeroed gzip
  timestamp); `tests/test_release.py` checks that two packaging runs produce identical `SHA256SUMS`.

## What is NOT protected / known caveats

- **Runtime dependencies from Termux** (`ripgrep`, `libc++`, `ca-certificates`) are installed with `pkg` from
  Termux's repositories; this project does not rebuild them. Termux itself, your model provider, MCP servers and
  OpenCode plugins are outside this project's trust boundary — configure plugins/MCP servers only from sources you
  trust, exactly as on any other platform.
- **`LD_PRELOAD=libtagfix.so`** is applied to the OpenCode process (and inherited by its children). It disables
  Bionic heap pointer tagging for that process tree as a compatibility workaround for Bun/OpenTUI; this slightly
  reduces a hardening feature inside those processes only. Source: `native/tagfix/tagfix.c`.
- **`opencode-termux update` trusts the repository it is configured with** (baked at release time or overridden by
  `OPENCODE_TERMUX_REPO` / `OPENCODE_TERMUX_BASE_URL`). Verify the repository name with `opencode-termux help` and
  only install releases from the repository you built yourself. `SHA256SUMS` is fetched from the same origin as the
  artifact, so the origin (HTTPS + your GitHub repository) is the trust anchor; the internal hashes protect against
  corruption and partial downloads, not against a compromised release origin.
- **Device coverage**: the aarch64 build passed the 32-check device-test suite on a Samsung SM-S928N (Android 17 /
  API 37, arm64-v8a, Termux isolated mode) on 2026-12-27, including server/API, persistent PTY, update/rollback and
  a 15 s TUI smoke test. The x86_64 build has structural, checksum and packaging test coverage but has not yet been
  exercised on an x86_64 Android device or emulator.
- **32-bit ARM / x86 and Play Store Termux are unsupported** (Bun has no 32-bit Android runtime; Play Store Termux
  is outdated and no longer maintained).
