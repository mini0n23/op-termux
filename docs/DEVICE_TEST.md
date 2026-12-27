# Test on your Termux device before publishing

You do not need to publish anything publicly to check a build on your phone. Three pre-publish paths are supported,
from least to most visible:

| Path | What becomes visible | Use when |
| --- | --- | --- |
| **A. Local device-test kit** (recommended) | Nothing (files transferred directly to the phone) | First check of a new build; no GitHub involved |
| **B. GitHub Actions run, `publish=false`** | Nothing on the main page; only the Actions run + artifact (visible to repo collaborators/you) | You already pushed the repo and want CI to produce the exact kit |
| **C. Draft release (`publish=true`, `draft=true`)** | A draft release visible to repo writers only; not on the public releases page | Final review of release notes/assets before pressing Publish |

> The kit is architecture-specific: in Termux run `uname -m` — `aarch64` uses the `aarch64` kit, `x86_64` uses the
> `x86_64` kit. The default test install goes to an **isolated prefix** (`$HOME/.opencode-termux-test/prefix`) with
> isolated `HOME`/XDG/database, so an existing OpenCode setup is untouched. If `ripgrep`, `libc++` or
> `ca-certificates` are missing from Termux, the bundled installer still runs `pkg install` into Termux as usual.
> Allow **~1 GB free** for the kit, its extraction, the isolated install and the update/rollback test. `--real-prefix`
> tests installing into `$PREFIX` itself.

## A. Local device-test kit (no GitHub, nothing published)

On the build machine (Windows/macOS/Linux):

```sh
python3 scripts/package_device_test.py --arch aarch64     # or x86_64, or --arch all
# -> dist/device-test/opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz
```

Transfer the kit for your phone's architecture to the phone. Pick whichever is convenient:

**Same Wi-Fi (simplest, no cable)**

```sh
# on the PC, in the project folder:
cd dist/device-test
python3 -m http.server 8080 --bind 0.0.0.0        # allow Python through the firewall if prompted
```

```sh
# in Termux on the phone (replace <PC-IP> and the file name):
pkg install -y curl tar
cd ~
curl -fLO http://<PC-IP>:8080/opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz
```

**USB / adb**

```sh
adb push dist/device-test/opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz /sdcard/Download/
```

```sh
# in Termux:
termux-setup-storage
cd ~
cp /sdcard/Download/opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz .
```

**Then, in Termux (for either transfer method):**

```sh
tar -xzf opencode-termux-device-test-2.6.7-termux.1-aarch64.tar.gz -C ~
cd ~/opencode-termux-device-test-2.6.7-termux.1-aarch64
sh device-test.sh
```

> The extracted folder name includes the architecture (`-aarch64` or `-x86_64`). Run `device-test.sh` from the
> folder matching `uname -m`; the script reads the kit's `ARCH` file and tells you explicitly if you extracted the
> other architecture's kit. If your file manager already extracted the archive in shared storage, running it from
> there also works (the local mirror is copied directly, without `curl file://`):
>
> ```sh
> cd /sdcard/Download/opencode-termux-device-test-2.6.7-termux.1-aarch64
> sh device-test.sh
> ```

`device-test.sh` performs, in order:

1. **Environment** — Android API ≥ 28, architecture, Termux prefix, required tools, kit contains the right-arch
   release tarball.
2. **Install from the kit** — runs the bundled `install.sh` against a local `file://` mirror of the real release
   artifacts (`SHA256SUMS` + tarball), so transport is local and the installer's checksum verification, internal
   `FILES.sha256` check, staged `--version` smoke test and file installation are all exercised. In isolated mode,
   known-good `libc++_shared.so` and `ca-certificates` are seeded from your real Termux prefix first.
3. **CLI/runtime without credentials** — `opencode-termux version`, `opencode-termux doctor`, `opencode --version`,
   `opencode --help`, `opencode debug paths`.
4. **Server, API and persistent PTY** — checks a one-shot private server (`opencode api --standalone get /api/info`),
   sets a non-default port in the isolated config, starts the managed background server
   (`opencode service start/status`), verifies `opencode api get /api/info` reports the expected version with
   `"persistentPty": true`, lists the bundled model catalog (`opencode models`) with network fetch disabled, then
   creates a real terminal through the embedded `opencode-pty` daemon
   (`POST /api/experimental/session/ses_devicetest/terminal`), polls its snapshot until `DEVICE_TEST_PTY_OK` appears,
   removes it and shuts the daemon down. No model/API key, no provider network call; the isolated mode redirects
   `HOME`, `XDG_*`, `OPENCODE_TEST_HOME` and `OPENCODE_DB` under `~/.opencode-termux-test/` (the PTY socket directory
   stays in Termux's short `$PREFIX/tmp` to respect Android's 108-byte `sun_path` limit).
5. **Update + rollback with the real binary** — when at least ~900 MB is free, runs
   `opencode-termux update --force` against the local kit mirror (checksums, real `--version` smoke test, verified
   backup, install) and then `opencode-termux rollback` (backup checksum verification and restore). Skipped with a
   note if free space is lower.
6. **TUI under a PTY** — runs `opencode` inside `script` for 15 seconds with `timeout`, confirms the process stays
   alive and renders output with no crash/loader errors. (Skip with `--skip-tui`; if `script`/`timeout` are missing,
   install with `pkg install -y util-linux coreutils` or test manually by running the printed binary path.)
7. **Cleanup + log tail** — stops any background service this test started, prints the application log tail and a
   final summary.

Output: exit code 0 only if every check passed, and a report file at:

```
~/opencode-termux-device-report.txt
```

Share that report (redact any personal info you do not want to share) if anything fails.

### After the test

```sh
# Try the installed test copy yourself (run inside your own project directory):
~/.opencode-termux-test/prefix/bin/opencode

# Remove the isolated test installation when done:
cd ~/opencode-termux-device-test-2.6.7-termux.1-aarch64
sh device-test.sh --cleanup
```

If you want to validate the real Termux prefix install path as well (this replaces `$PREFIX/bin/opencode` and
`$PREFIX/bin/opencode-termux`):

```sh
sh device-test.sh --real-prefix
```

On a real device the model providers are not called by this test. After it passes, start `opencode`, authenticate /
configure your provider as usual and send one prompt to confirm end-to-end model access.

## B. GitHub Actions run with `publish=false` (CI-built kit, nothing published)

1. Push the repository to GitHub. The **Sync root installer** workflow bakes your `OWNER/REPO` into `install.sh`.
2. Go to **Actions → Build Termux release → Run workflow** and leave **Publish** unchecked (`publish=false`).
3. When the run finishes, download the **`device-test-<version>`** artifact from the run summary (a zip containing
   both architecture kits). Only people with access to the repository/Actions can see it; no release is created.
4. Extract the kit for your phone's architecture and run `sh device-test.sh` as in path A.
5. After the report passes, run the workflow again with **Publish** checked (optionally **Draft** checked) or push a
   tag such as `v2.6.7-termux.1`.

## C. Draft release (final check before the public main page)

Run **Build Termux release** with `publish=true` and `draft=true`. This creates a **draft** GitHub release (not shown
on the public releases page). Review the notes and assets, and publish the draft from the GitHub UI once you are
satisfied. Draft assets require GitHub authentication to download, so use path A or B for the phone test itself.

## What is verified where

| Check | Automated here | Needs your phone |
| --- | --- | --- |
| Patches apply to pinned upstream commits | ✅ CI + local | |
| Both Android binaries: ELF arch, `/system/bin/linker64`, Bionic-only `NEEDED`, embedded payload hashes, embedded ELF images | ✅ `verify_artifact.py` | |
| Native libraries: zero unresolved symbols against NDK API 28 Bionic stubs | ✅ `build_native.py` | |
| Installer/updater/rollback/uninstall flows (with synthetic releases) | ✅ `tests/test_installer.sh` | |
| Reproducible packaging, kit layout, SHA256SUMS | ✅ `tests/test_release.py` | |
| Real device install + `doctor` + binary `--version` + server `/api/info` + `models` + persistent PTY create/read/remove + TUI PTY render + app log | | ✅ `device-test.sh` |
| Model/provider calls with your credentials | | ✅ manual after install |

There is no substitute for the last two rows: an Android ELF cannot execute on the Windows/Linux build host, so the
device test is the step that verifies the TUI, terminal/PTY and runtime behavior on actual Android/Bionic.

### Verified results (2026-12-27)

- **aarch64**: full `device-test.sh` suite passed 32/32 on a Samsung SM-S928N (Android 17 / API 37), isolated mode.
- **x86_64**: full `device-test.sh` suite passed 32/32 on an Android 11 / API 30 AOSP x86_64 emulator with official
  Termux v0.118.3 x86_64, isolated mode. In the real Termux prefix on the same emulator: live GitHub install,
  `opencode-termux doctor` (all checks passed), TUI render in the Termux terminal, a real `Big Pickle` model prompt
  returning `X64_OK`, `opencode-termux update --force`, and `opencode-termux rollback`.
- **Still worth a manual check on your own device**: signing in with your own provider/account credentials, and
  physical x86_64 hardware (Chromebooks/WSA). Run `opencode-termux doctor` and the device-test kit if in doubt.
