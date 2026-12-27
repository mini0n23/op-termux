# Updating from upstream and making your own changes

This repository is a **thin, pinned Android port** of upstream OpenCode. Nothing is forked: the build fetches the
exact upstream commits listed in `upstream.lock.json`, applies the small patches in `patches/`, builds the native
Android libraries, compiles `opencode.bin` with Bun's official Android runtime, verifies everything and publishes a
GitHub Release. `opencode-termux update` on the phone pulls the latest published release of this repository.

Two different kinds of change are possible:

- **Track upstream** — a new official OpenCode release (`anomalyco/opencode`). Mostly automatic.
- **Customize** — your own change on top of the pinned upstream source (launcher, installer, Android patches, JS
  runtime patches, native helpers). This becomes a new `-termux.N` revision of this repository.

---

## 1. Updating to a new official OpenCode release

### Check what is available

```sh
python scripts/local_release.py --check     # upstream version vs lock, compatibility, release status
python scripts/check_upstream.py            # upstream tag vs lock only
python scripts/local_release.py --dry-run   # show what --update would do
```

Example of the "nothing to do" output:

```
[local-release] repository mini0n23/op-termux; lock v2.6.7 -> release 2.6.7-termux.1
[local-release] upstream latest: v2.6.7
[local-release] up to date with upstream; release v2.6.7-termux.1 is published
```

### Automatic (already active)

The Windows scheduled task `opencode-termux-local-release` runs `scripts/run_local_release.ps1` every 2 hours
while this PC is on and logs to `.tools/logs/local-release.log`. It runs `scripts/local_release.py --update`:

1. Requires a clean `main` checkout that is in sync with `origin/main`.
2. Asks GitHub for the latest stable `anomalyco/opencode` release.
3. Runs the **compatibility gate** (`scripts/check_upstream.py`): the new release is accepted only if upstream still
   uses the same Bun, OpenTUI, `@opencode/pty`, bun-pty and Ghostty pins this build's patches were written for.
4. If compatible: bumps `upstream.lock.json` (`upstream.tag/commit`, `release.version = <version>-termux.1`), runs the
   full build + verification + test pipeline, commits/pushes `upstream.lock.json` + `install.sh`, and creates the
   GitHub Release with the 5 assets.
5. If upstream moved a pinned component: exits with code **4**, changes nothing and prints what must be refreshed.

### Manual run (same thing, right now)

```sh
python scripts/local_release.py --update          # build/test/push/publish if a compatible update exists
python scripts/local_release.py --ensure-release  # verify or repair the current release assets
```

`--update` needs `GITHUB_TOKEN`/`GH_TOKEN` or the Git credential helper already stored for `mini0n23`, and a clean
`main` in sync with `origin/main`. On success it publishes the release using the GitHub API; it does not need
GitHub Actions.

After the release is published, update the phone:

```sh
opencode-termux update        # or: opencode-termux update --force
opencode-termux rollback      # restores the previous version if needed
```

### If the gate exits 4 (upstream changed a pinned component)

Nothing is changed automatically. Refresh the affected pins/patches, then rerun `--update`. Typical cases:

| Upstream change | What to refresh |
| --- | --- |
| OpenTUI version/tag | `upstream.lock.json` → `opentui.{tag,version,commit,zig}`; `patches/opentui-android.patch`; the anchors in `scripts/patch_deps.py` |
| Bun version | `upstream.lock.json` → `bun.{version,compile_release,base_url,assets.*.sha256}` (from Bun's `SHASUMS256.txt`) |
| Ghostty revision | `upstream.lock.json` → `ghostty.commit`; `patches/ghostty-android.patch` |
| bun-pty version/portable-pty | `upstream.lock.json` → `bun_pty.{tag,version,commit,portable_pty}`; `patches/bun-pty-android.patch` |
| `@opencode/pty` / `packages/process-daemon` version | `upstream.lock.json` → `opencode_pty.version`; `patches/opencode-android.patch` |
| Source files moved under our patch anchors | refresh the matching `patches/*.patch` (see §2) |

`scripts/prepare_sources.py` prints `patch does not apply cleanly: <patch> (upstream changed; refresh the patch)` when
a patch anchor needs updating. A quick rebase recipe for a patch:

```sh
# make upstream.lock.json point at the new commit first, then:
python scripts/prepare_sources.py                       # fails on the stale patch after checking out the new commit
git -C upstream apply --reject "$(pwd)/patches/opencode-android.patch"
# ...fix the *.rej files in upstream/, delete them, then regenerate the cumulative patch:
git -C upstream diff > patches/opencode-android.patch
git -C upstream checkout -f                             # validate a clean apply:
python scripts/prepare_sources.py
```

Rebuild and test locally before pushing:

```sh
python scripts/bootstrap.py
python scripts/prepare_sources.py
python scripts/build_native.py
python scripts/build_cli.py
python scripts/package_release.py --repo mini0n23/op-termux
python scripts/bake_installer.py mini0n23/op-termux
python tests/test_upstream.py
python tests/test_release.py
bash tests/test_installer.sh dist/release/<version>
```

---

## 2. Making your own changes

Pick the layer that matches the change:

| Kind of change | Where to edit | How it reaches the build |
| --- | --- | --- |
| OpenCode behavior (TypeScript) | `upstream/` working tree, then `patches/opencode-android.patch` | `scripts/prepare_sources.py` applies the patch to the pinned commit |
| Android native builds (OpenTUI, Ghostty, process-daemon, bun-pty) | `.tools/src/<component>/`, then its `patches/*.patch` | same |
| `node_modules`-time JS edit (e.g. module resolution on Android) | `scripts/patch_deps.py` (`replace_once` anchored edit) | `scripts/build_cli.py` runs it after installing deps |
| Launcher (`$PREFIX/bin/opencode`) | `installer/launcher.sh` | packaged directly into the release tarballs |
| Manager (`opencode-termux` update/rollback/doctor/uninstall) | `installer/opencode-termux.sh` | packaged directly into the release tarballs |
| Installer (`install.sh`) | `installer/install.sh`; root `install.sh` is generated | `scripts/bake_installer.py mini0n23/op-termux` |
| `LD_PRELOAD` pointer-tag fix | `native/tagfix/tagfix.c` | `scripts/build_native.py` builds `libtagfix.so` |

### Edit-and-patch workflow for upstream source

`upstream/` (OpenCode) and `.tools/src/{opentui,ghostty,bun-pty}` are **shallow checkouts at the pinned commits with
our patches already applied**. They are not forks; do not commit there. Make your edit, regenerate the patch, validate
it applies cleanly to the clean commit, then rebuild:

```sh
# 1. edit files in upstream/ (or .tools/src/opentui, .tools/src/ghostty, .tools/src/bun-pty)
# 2. regenerate the cumulative patch (diff vs the pinned commit, includes existing + new changes)
git -C upstream diff > patches/opencode-android.patch
#    components:
git -C .tools/src/opentui diff > patches/opentui-android.patch
git -C .tools/src/ghostty diff > patches/ghostty-android.patch
git -C .tools/src/bun-pty diff > patches/bun-pty-android.patch
# 3. prove the patch applies to a clean checkout
git -C upstream checkout -f
python scripts/prepare_sources.py
# 4. rebuild what changed
python scripts/build_native.py
python scripts/build_cli.py
```

Patch files are the source of truth: CI and any fresh rebuild start from the clean upstream commit and apply
`patches/*.patch`. Never rely on a hand-edited `upstream/` directory alone.

For edits that happen after `bun install` (inside `node_modules`), add an anchored replacement in
`scripts/patch_deps.py` with `replace_once(text, old, new, label)`. It fails loudly if the anchor is not found
exactly once, which is what you want on upstream bumps.

### Publishing a custom build of the same upstream version

Published releases are immutable by convention: existing phones compare version strings, so do **not** silently
overwrite `v2.6.7-termux.1` assets. Bump the Termux revision instead:

```sh
# edit upstream.lock.json: "release": { "version": "2.6.7-termux.2", ... }
git add -A
git -c user.name="opencode-termux" -c user.email="opencode-termux@users.noreply.github.com" \
    commit -m "feat: <your change> (2.6.7-termux.2)"
git push origin main

python scripts/local_release.py --update     # same-upstream branch: builds, tests, packages, publishes v2.6.7-termux.2
```

`local_release.py --update` detects that the lock's release version has no GitHub release yet, runs the full pipeline
and publishes the new release (tag `v2.6.7-termux.2`, marked latest). The scheduled 2-hour task would also pick it
up, but running it manually lets you see the output immediately. Then on the phone:

```sh
opencode-termux update
```

### Testing a change on your phone before publishing (optional)

```sh
python scripts/package_device_test.py --arch all --release-dir dist/release/2.6.7-termux.2
```

Copy the matching `dist/device-test/opencode-termux-device-test-<version>-<arch>.tar.gz` to the phone, extract it in
Termux and run `sh device-test.sh` (see [`DEVICE_TEST.md`](DEVICE_TEST.md)). Use `--cleanup` afterwards.

---

## 3. If GitHub Actions is restored (or the repo is moved to another account)

The workflows in `.github/workflows/` already implement the same flow on GitHub's runners:

- `upstream-watch.yml` — daily 04:23 UTC (and manual `workflow_dispatch`): runs `scripts/check_upstream.py --update`,
  then calls `build.yml` when compatible.
- `build.yml` — manual run or tag push (`v*`): builds, tests, packages and publishes the release.
- `sync-installer.yml` — on push to `main`: re-bakes `OWNER/REPO` into root `install.sh`.

Once billing is fixed (or the repo is transferred/forked to an account without the lock), enable Actions and run
**Upstream release watch** or push a version tag. The local `local_release.py` pipeline stays as a fallback; it and
the workflow use the same lock, patches, scripts and tests.

---

## Quick reference

```sh
python scripts/local_release.py --check          # is there a newer compatible upstream release?
python scripts/local_release.py --update         # update upstream / publish if needed
python scripts/local_release.py --dry-run        # preview
python scripts/local_release.py --ensure-release # verify/repair current release assets
python scripts/check_upstream.py                 # upstream tag check only
python scripts/check_upstream.py --update        # bump lock only (compatibility-gated)

# full local rebuild without publishing
python scripts/bootstrap.py && python scripts/prepare_sources.py && \
python scripts/build_native.py && python scripts/build_cli.py && \
python scripts/package_release.py --repo mini0n23/op-termux && \
python scripts/bake_installer.py mini0n23/op-termux && \
python tests/test_upstream.py && python tests/test_release.py
```

Exit codes of `local_release.py`: `0` up to date / published, `4` upstream moved a pinned component (nothing changed),
`1` error. The scheduled task log is `.tools/logs/local-release.log`.
