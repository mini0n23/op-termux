#!/usr/bin/env bash
# End-to-end test for the installer, updater, rollback, doctor and uninstall flows.
# Usage: bash tests/test_installer.sh <release-dir>
# Runs on Linux/macOS/Git-Bash without an Android device: the real Android binary is installed but never executed
# (smoke test disabled for the real artifact); update/rollback/upgrade-path tests use a synthetic release whose
# opencode.bin is a tiny shell script, so the real smoke-test code path is exercised.
set -euo pipefail

RELEASE_DIR="${1:?usage: test_installer.sh <release-dir>}"
RELEASE_DIR=$(cd "$RELEASE_DIR" && pwd)
PYTHON="${PYTHON:-python3}"
VERSION=$(tr -d ' \r\n' < <("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$RELEASE_DIR/release.json"))
case "$(uname -m)" in
  aarch64|arm64) ART_ARCH=aarch64 ;;
  x86_64|amd64) ART_ARCH=x86_64 ;;
  *) echo "unsupported test host architecture $(uname -m)" >&2; exit 1 ;;
esac
printf '== testing release %s (%s) ==\n' "$VERSION" "$ART_ARCH"
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) IS_WINDOWS_HOST=1 ;; *) IS_WINDOWS_HOST=0 ;; esac
assert_exec() { [ -f "$1" ] || return 1; [ "$IS_WINDOWS_HOST" = 1 ] && return 0; [ -x "$1" ]; }
# On Windows Git Bash, LD_PRELOAD of the Android libtagfix.so aborts every child process, so the smoke-test path is
# only exercised on Linux/macOS hosts (CI); Windows hosts still run update/rollback with smoke skipped.
RUN_SMOKE_TESTS=$((1 - IS_WINDOWS_HOST))
SKIP_SMOKE=$((1 - RUN_SMOKE_TESTS))

bash -n "$RELEASE_DIR/install.sh"
# POSIX syntax check with the system sh (dash on Ubuntu CI).
sh -n "$RELEASE_DIR/install.sh"

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
file_url() { # portability for Git Bash, where native curl needs a Windows path
  if command -v cygpath >/dev/null 2>&1; then printf 'file:///%s' "$(cygpath -m "$1")"; else printf 'file://%s' "$1"; fi
}
REMOTE="$WORK/remote"
mkdir -p "$REMOTE/v$VERSION"
cp "$RELEASE_DIR/SHA256SUMS" "$REMOTE/v$VERSION/"
cp "$RELEASE_DIR/opencode-termux-$VERSION-$ART_ARCH.tar.gz" "$REMOTE/v$VERSION/"
cp -r "$RELEASE_DIR" "$WORK/release-copy"

PREFIX_DIR="$WORK/prefix"
mkdir -p "$PREFIX_DIR/lib" "$WORK/tmp" "$WORK/bin"
: > "$PREFIX_DIR/lib/libc++_shared.so"
printf '#!/bin/sh\necho "ripgrep 16.0.0"\n' > "$WORK/bin/rg"
chmod +x "$WORK/bin/rg"

export PATH="$WORK/bin:$PATH"
export TMPDIR="$WORK/tmp"
export OPENCODE_TERMUX_TEST_MODE=1
BASE_URL_VALUE=$(file_url "$REMOTE")
export OPENCODE_TERMUX_BASE_URL="$BASE_URL_VALUE"
export OPENCODE_TERMUX_SKIP_SMOKE=1

echo "-- install real release (smoke skipped: Android ELF cannot run on this host) --"
PREFIX="$PREFIX_DIR" OPENCODE_TERMUX_VERSION="$VERSION" sh "$RELEASE_DIR/install.sh"
assert_exec "$PREFIX_DIR/bin/opencode"
assert_exec "$PREFIX_DIR/bin/opencode-termux"
assert_exec "$PREFIX_DIR/libexec/opencode-termux/opencode.bin"
test -f "$PREFIX_DIR/libexec/opencode-termux/libtagfix.so"
test -f "$PREFIX_DIR/share/opencode-termux/manifest.json"
grep -q "^$VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
(cd "$PREFIX_DIR" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null)
# Shell syntax of the installed scripts (POSIX sh parser).
sh -n "$PREFIX_DIR/bin/opencode"
sh -n "$PREFIX_DIR/bin/opencode-termux"

echo "-- version --"
VER_OUT=$(bash "$PREFIX_DIR/bin/opencode-termux" version)
echo "$VER_OUT"
case "$VER_OUT" in *"$VERSION"*) ;; *) echo "unexpected version output: $VER_OUT" >&2; exit 1 ;; esac

echo "-- doctor (with stub rg and libc++_shared.so) --"
if [ "$IS_WINDOWS_HOST" = 1 ]; then
  # Git Bash on NTFS has no POSIX executable bit for extension-less ELF files, so the doctor's [ -x ] check reports
  # that one line on Windows hosts; everything else must pass.
  DOCTOR_OUT=$(bash "$PREFIX_DIR/bin/opencode-termux" doctor || true)
  printf '%s\n' "$DOCTOR_OUT"
  printf '%s\n' "$DOCTOR_OUT" | grep -q "installed files match their checksums"
  printf '%s\n' "$DOCTOR_OUT" | grep -q "libtagfix.so present"
else
  bash "$PREFIX_DIR/bin/opencode-termux" doctor
fi

echo "-- root install.sh (short command path) installs the same release --"
ROOT_INSTALL="$(cd "$(dirname "$0")/.." && pwd)/install.sh"
ROOT_PREFIX="$WORK/root-prefix"
mkdir -p "$ROOT_PREFIX/lib"
: > "$ROOT_PREFIX/lib/libc++_shared.so"
PREFIX="$ROOT_PREFIX" OPENCODE_TERMUX_VERSION="$VERSION" sh "$ROOT_INSTALL"
grep -q "^$VERSION$" "$ROOT_PREFIX/share/opencode-termux/VERSION"
test -f "$ROOT_PREFIX/libexec/opencode-termux/opencode.bin"
grep -q '__REPO__' "$ROOT_INSTALL" && { echo "root install.sh contains __REPO__ placeholder" >&2; exit 1; }

echo "-- CRLF SHA256SUMS from a Windows-style mirror is accepted --"
CRLF_REMOTE="$WORK/crlf-remote"
mkdir -p "$CRLF_REMOTE/v$VERSION"
cp "$REMOTE/v$VERSION/opencode-termux-$VERSION-$ART_ARCH.tar.gz" "$CRLF_REMOTE/v$VERSION/"
sed 's/$/\r/' "$REMOTE/v$VERSION/SHA256SUMS" > "$CRLF_REMOTE/v$VERSION/SHA256SUMS"
CRLF_PREFIX="$WORK/crlf-prefix"
mkdir -p "$CRLF_PREFIX/lib"
: > "$CRLF_PREFIX/lib/libc++_shared.so"
if ! PREFIX="$CRLF_PREFIX" OPENCODE_TERMUX_VERSION="$VERSION" OPENCODE_TERMUX_BASE_URL="$(file_url "$CRLF_REMOTE")" sh "$RELEASE_DIR/install.sh" >"$WORK/crlf-install.log" 2>&1; then
  cat "$WORK/crlf-install.log" >&2; exit 1
fi
grep -q "^$VERSION$" "$CRLF_PREFIX/share/opencode-termux/VERSION"

echo "-- tampered SHA256SUMS is rejected and nothing is installed --"
BAD_REMOTE="$WORK/bad-remote"
mkdir -p "$BAD_REMOTE/v$VERSION"
sed 's/^./0/' "$REMOTE/v$VERSION/SHA256SUMS" > "$BAD_REMOTE/v$VERSION/SHA256SUMS"
cp "$REMOTE/v$VERSION/opencode-termux-$VERSION-$ART_ARCH.tar.gz" "$BAD_REMOTE/v$VERSION/"
BAD_PREFIX="$WORK/bad-prefix"
mkdir -p "$BAD_PREFIX"
if PREFIX="$BAD_PREFIX" OPENCODE_TERMUX_VERSION="$VERSION" OPENCODE_TERMUX_BASE_URL="$(file_url "$BAD_REMOTE")" sh "$RELEASE_DIR/install.sh" >"$WORK/bad-install.log" 2>&1; then
  echo "installer accepted a tampered checksum!" >&2; exit 1
fi
grep -q "checksum mismatch" "$WORK/bad-install.log"
test ! -e "$BAD_PREFIX/bin/opencode"

make_fake_release() { # version outdir
  local ver="$1" out="$2" stage
  stage="$out/stage"
  mkdir -p "$stage/bin" "$stage/libexec/opencode-termux" "$stage/share/opencode-termux" "$out/v$ver"
  cat > "$stage/libexec/opencode-termux/opencode.bin" <<EOF
#!/bin/sh
echo "$ver"
EOF
  chmod +x "$stage/libexec/opencode-termux/opencode.bin"
  cp "$PREFIX_DIR/libexec/opencode-termux/libtagfix.so" "$stage/libexec/opencode-termux/libtagfix.so"
  cp "$PREFIX_DIR/bin/opencode" "$stage/bin/opencode"
  cp "$PREFIX_DIR/bin/opencode-termux" "$stage/bin/opencode-termux"
  printf '%s\n' "$ver" > "$stage/share/opencode-termux/VERSION"
  printf '{"name":"opencode-termux","version":"%s"}\n' "$ver" > "$stage/share/opencode-termux/manifest.json"
  (cd "$stage" && find . -type f ! -path './share/opencode-termux/FILES.sha256' | sed 's|^\./||' | sort | while read -r f; do printf '%s  %s\n' "$(sha256sum "$f" | awk '{print $1}')" "$f"; done > share/opencode-termux/FILES.sha256)
  tar -C "$stage" -czf "$out/opencode-termux-$ver-$ART_ARCH.tar.gz" .
  (cd "$out" && sha256sum "opencode-termux-$ver-$ART_ARCH.tar.gz" | awk '{ sub(/^\*/, "", $2); print $1 "  " $2 }' > SHA256SUMS)
  mkdir -p "$REMOTE/v$ver"
  cp "$out/opencode-termux-$ver-$ART_ARCH.tar.gz" "$out/SHA256SUMS" "$REMOTE/v$ver/"
}

FAKE_VERSION="2.6.7-termux.99"
make_fake_release "$FAKE_VERSION" "$WORK/fake"
# A Windows-style CRLF checksum list must still be parsed by the updater.
sed 's/$/\r/' "$REMOTE/v$FAKE_VERSION/SHA256SUMS" > "$WORK/fake/SHA256SUMS.crlf"
cp "$WORK/fake/SHA256SUMS.crlf" "$REMOTE/v$FAKE_VERSION/SHA256SUMS"

echo "-- update to synthetic release $FAKE_VERSION (positional target argument) --"
OPENCODE_TERMUX_SKIP_SMOKE="$SKIP_SMOKE" bash "$PREFIX_DIR/bin/opencode-termux" update "$FAKE_VERSION"
grep -q "^$FAKE_VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
test -f "$PREFIX_DIR/libexec/opencode-termux-backup/VERSION"
grep -q "^$VERSION$" "$PREFIX_DIR/libexec/opencode-termux-backup/VERSION"
# Re-running without --force must be a no-op.
OPENCODE_TERMUX_SKIP_SMOKE="$SKIP_SMOKE" bash "$PREFIX_DIR/bin/opencode-termux" update --version "$FAKE_VERSION" | grep -q "already installed"

echo "-- rollback refuses a corrupted backup and leaves the install intact --"
cp -a "$PREFIX_DIR/libexec/opencode-termux-backup" "$WORK/backup-good"
printf 'corrupt' >> "$PREFIX_DIR/libexec/opencode-termux-backup/libexec/opencode-termux/opencode.bin"
if bash "$PREFIX_DIR/bin/opencode-termux" rollback >"$WORK/rollback-corrupt.log" 2>&1; then
  echo "rollback accepted a corrupted backup!" >&2; exit 1
fi
grep -q "backup failed checksum verification" "$WORK/rollback-corrupt.log" || { cat "$WORK/rollback-corrupt.log" >&2; exit 1; }
grep -q "^$FAKE_VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
test -f "$PREFIX_DIR/libexec/opencode-termux/opencode.bin"
rm -rf "$PREFIX_DIR/libexec/opencode-termux-backup"
cp -a "$WORK/backup-good" "$PREFIX_DIR/libexec/opencode-termux-backup"

echo "-- uninstall --dry-run changes nothing --"
DRY_OUT=$(bash "$PREFIX_DIR/bin/opencode-termux" uninstall --dry-run)
printf '%s\n' "$DRY_OUT" | grep -q "Would remove"
test -f "$PREFIX_DIR/bin/opencode-termux"
grep -q "^$FAKE_VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"

if [ "$RUN_SMOKE_TESTS" = 1 ]; then
  echo "-- smoke test rejects a release whose binary prints the wrong version --"
  WRONG_VERSION="2.6.7-termux.100"
  make_fake_release "$WRONG_VERSION" "$WORK/fake-wrong"
  sed -i "s/echo \"$WRONG_VERSION\"/echo \"0.0.0-wrong\"/" "$WORK/fake-wrong/stage/libexec/opencode-termux/opencode.bin"
  # recompute inner checksums and outer sum after editing the fake binary
  (cd "$WORK/fake-wrong/stage" && find . -type f ! -path './share/opencode-termux/FILES.sha256' | sed 's|^\./||' | sort | while read -r f; do printf '%s  %s\n' "$(sha256sum "$f" | awk '{print $1}')" "$f"; done > share/opencode-termux/FILES.sha256)
  tar -C "$WORK/fake-wrong/stage" -czf "$WORK/fake-wrong/opencode-termux-$WRONG_VERSION-$ART_ARCH.tar.gz" .
  (cd "$WORK/fake-wrong" && sha256sum "opencode-termux-$WRONG_VERSION-$ART_ARCH.tar.gz" | awk '{ sub(/^\*/, "", $2); print $1 "  " $2 }' > SHA256SUMS)
  mkdir -p "$REMOTE/v$WRONG_VERSION"
  cp "$WORK/fake-wrong/opencode-termux-$WRONG_VERSION-$ART_ARCH.tar.gz" "$WORK/fake-wrong/SHA256SUMS" "$REMOTE/v$WRONG_VERSION/"
  if OPENCODE_TERMUX_SKIP_SMOKE=0 bash "$PREFIX_DIR/bin/opencode-termux" update --version "$WRONG_VERSION" >"$WORK/wrong.log" 2>&1; then
    echo "update accepted a binary with the wrong version!" >&2; exit 1
  fi
  grep -q "unexpected version" "$WORK/wrong.log" || { cat "$WORK/wrong.log" >&2; exit 1; }
  grep -q "^$FAKE_VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
else
  echo "-- (skipping smoke-test rejection on Windows host; covered on Linux CI) --"
fi

echo "-- rollback restores $VERSION --"
bash "$PREFIX_DIR/bin/opencode-termux" rollback
grep -q "^$VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
test ! -d "$PREFIX_DIR/libexec/opencode-termux-backup"
(cd "$PREFIX_DIR" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null)

if [ "$RUN_SMOKE_TESTS" = 1 ]; then
  echo "-- launcher routes 'opencode upgrade' and 'opencode update' to the verified updater --"
  for subcommand in upgrade update; do
    OPENCODE_TERMUX_SKIP_SMOKE=0 bash "$PREFIX_DIR/bin/opencode" "$subcommand" --version "$FAKE_VERSION" >/dev/null
    grep -q "^$FAKE_VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
    bash "$PREFIX_DIR/bin/opencode-termux" rollback >/dev/null
    grep -q "^$VERSION$" "$PREFIX_DIR/share/opencode-termux/VERSION"
  done
fi

echo "-- uninstall keeps user data --"
mkdir -p "$WORK/home/.config/opencode" "$WORK/home/.local/share/opencode"
printf 'keep\n' > "$WORK/home/.config/opencode/keep.txt"
HOME="$WORK/home" bash "$PREFIX_DIR/bin/opencode-termux" uninstall
test ! -e "$PREFIX_DIR/bin/opencode"
test ! -e "$PREFIX_DIR/libexec/opencode-termux"
test -f "$WORK/home/.config/opencode/keep.txt"

echo "ALL INSTALLER/UPDATER TESTS PASSED"
