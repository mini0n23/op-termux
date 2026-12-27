#!/data/data/com.termux/files/usr/bin/sh
# opencode-termux installer: downloads a checksum-verified release built from pinned upstream sources.
# Short install command (root install.sh; this repository name is baked by the Sync root installer workflow):
#   curl -fsSL https://github.com/OWNER/REPO/raw/main/install.sh | sh
# The same script is also attached to every GitHub release:
#   curl -fsSL https://github.com/OWNER/REPO/releases/latest/download/install.sh | sh
set -eu

say() { printf '%s\n' "$*"; }
die() { printf 'opencode-termux installer: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

REPO="${OPENCODE_TERMUX_REPO:-local/opencode-termux}"
case "$REPO" in
  */*) ;;
  *)
    # Unbaked template (source checkout, or before the sync workflow ran): derive OWNER/REPO from the git origin.
    if have git; then
      origin=$(git config --get remote.origin.url 2>/dev/null || true)
      case "$origin" in
        https://github.com/*) REPO="${origin#https://github.com/}" ;;
        git@github.com:*) REPO="${origin#git@github.com:}" ;;
        ssh://git@github.com/*) REPO="${origin#ssh://git@github.com:}" ;;
      esac
      REPO="${REPO%.git}"
    fi
    ;;
esac
case "$REPO" in
  */*/*) die "invalid repository '$REPO' (expected OWNER/REPO)" ;;
  ?*/?*) ;;
  *) die "repository is not configured; set OPENCODE_TERMUX_REPO=OWNER/REPO or run scripts/bake_installer.py OWNER/REPO" ;;
esac

PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
VERSION="${OPENCODE_TERMUX_VERSION:-latest}"
BASE_URL="${OPENCODE_TERMUX_BASE_URL:-https://github.com/$REPO/releases/download}"

TEST_MODE="${OPENCODE_TERMUX_TEST_MODE:-0}"

if [ "$TEST_MODE" != "1" ]; then
  if command -v getprop >/dev/null 2>&1; then
    sdk=$(getprop ro.build.version.sdk 2>/dev/null || true)
    case "$sdk" in
      ''|*[!0-9]*) say "Warning: could not read the Android API level via getprop; assuming Android 9+ and continuing." ;;
      *) [ "$sdk" -ge 28 ] || die "Android 9 (API 28) or newer is required (found API $sdk)" ;;
    esac
  else
    say "Warning: getprop not found; skipping the Android version check."
  fi
  [ -d "$PREFIX" ] || die "Termux prefix $PREFIX does not exist; run this inside Termux"
fi

case "$(uname -m)" in
  aarch64|arm64) ARCH=aarch64 ;;
  x86_64|amd64) ARCH=x86_64 ;;
  *) die "unsupported architecture $(uname -m): only aarch64 and x86_64 Termux are supported" ;;
esac

case "$BASE_URL" in
  file://*) ;;
  *) have curl || have wget || die "curl or wget is required (run: pkg install curl)" ;;
esac
have sha256sum || die "sha256sum is required (run: pkg install coreutils)"
have tar || die "tar is required (run: pkg install tar)"
for tool in awk sed head tr mktemp df; do
  have "$tool" || die "$tool is required (run: pkg install coreutils gawk tar)"
done

# Termux runtime dependencies: ripgrep (file search), libc++ (needed by @parcel/watcher's Android binding), CA certs.
if [ "$TEST_MODE" != "1" ] && have pkg; then
  missing=""
  have rg || missing="$missing ripgrep"
  [ -f "$PREFIX/lib/libc++_shared.so" ] || missing="$missing libc++"
  [ -f "$PREFIX/etc/tls/cert.pem" ] || missing="$missing ca-certificates"
  if [ -n "$missing" ]; then
    say "Installing Termux dependencies:$missing"
    # shellcheck disable=SC2086 # $missing is an intentional space-separated package list
    DEBIAN_FRONTEND=noninteractive pkg install -y $missing </dev/null \
      || die "pkg install -y$missing failed; run 'pkg install$missing' manually and re-run the installer"
  fi
fi

http_get() { # url outfile
  case "$1" in
    file://*)
      # Local kit mirror (including /storage/emulated/0 shared storage where Termux's curl cannot open file://).
      src="${1#file://}"
      case "$src" in /[A-Za-z]:/*) src="${src#/}" ;; esac
      case "$src" in /*|[A-Za-z]:/*) ;; *) die "unsupported local URL: $1" ;; esac
      cp -- "$src" "$2"
      ;;
    *)
      if have curl; then
        curl -fsSL --retry 3 --connect-timeout 20 -o "$2" "$1"
      elif have wget; then
        wget -q -O "$2" "$1"
      else
        die "curl or wget is required (pkg install curl)"
      fi
      ;;
  esac
}

if [ "$VERSION" = "latest" ]; then
  tag=""
  body=""
  if have curl; then
    body=$(curl -fsSL --retry 3 --connect-timeout 20 "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null) || body=""
  elif have wget; then
    body=$(wget -q -O - "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null) || body=""
  fi
  tag=$(printf '%s\n' "$body" | sed -n 's/^[[:space:]]*"tag_name":[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
  if [ -z "$tag" ] && have curl; then
    url=$(curl -fsSLI --retry 3 --connect-timeout 20 -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest" 2>/dev/null) || url=""
    tag=${url##*/}
    case "$tag" in v[0-9]*) ;; *) tag="" ;; esac
  fi
  [ -n "$tag" ] || die "could not find the latest release of $REPO; set OPENCODE_TERMUX_VERSION"
  VERSION="${tag#v}"
fi
VERSION="${VERSION#v}"

if [ "$TEST_MODE" != "1" ]; then
  avail_kb=$(df -Pk "$PREFIX" 2>/dev/null | awk 'NR==2 { print $(NF-2) }')
  case "$avail_kb" in
    ''|*[!0-9]*) ;;
    *)
      if [ "$avail_kb" -lt 600000 ]; then
        die "not enough free space under $PREFIX: ${avail_kb} KiB available, at least 600000 KiB (~586 MiB) is needed for a fresh install; free some space and retry"
      fi
      ;;
  esac
fi

TMPROOT="${TMPDIR:-$PREFIX/tmp}"
[ -d "$TMPROOT" ] || mkdir -p "$TMPROOT" 2>/dev/null || true
WORK=$(mktemp -d "$TMPROOT/opencode-termux-install.XXXXXX") || die "cannot create a temporary directory in $TMPROOT"
cleanup() { [ -n "$WORK" ] && [ -d "$WORK" ] && rm -rf "$WORK"; }
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

artifact="opencode-termux-$VERSION-$ARCH.tar.gz"
url="$BASE_URL/v$VERSION"
say "Downloading $artifact from $url"
http_get "$url/SHA256SUMS" "$WORK/SHA256SUMS" || die "failed to download $url/SHA256SUMS (does release v$VERSION exist?)"
http_get "$url/$artifact" "$WORK/$artifact" || die "failed to download $url/$artifact"
expected=$(tr -d '\r' < "$WORK/SHA256SUMS" | awk -v f="$artifact" '$2 == f { print $1; exit }')
[ -n "$expected" ] || die "SHA256SUMS has no entry for $artifact"
actual=$(sha256sum "$WORK/$artifact" | awk '{ print $1 }')
[ "$actual" = "$expected" ] || die "checksum mismatch for $artifact: expected $expected, got $actual"
say "Checksum OK ($actual)"

stage="$WORK/stage"
mkdir -p "$stage" || die "cannot create extraction directory"
tar -xzf "$WORK/$artifact" -C "$stage" || die "failed to extract $artifact"
for required in bin/opencode bin/opencode-termux libexec/opencode-termux/opencode.bin libexec/opencode-termux/libtagfix.so share/opencode-termux/VERSION share/opencode-termux/FILES.sha256; do
  [ -e "$stage/$required" ] || die "artifact is missing $required"
done
[ "$(tr -d ' \r\n' < "$stage/share/opencode-termux/VERSION")" = "$VERSION" ] || die "artifact VERSION does not match $VERSION"
( cd "$stage" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null 2>&1 ) || die "artifact failed its internal file checksum verification"
say "File checksums OK"

if [ "${OPENCODE_TERMUX_SKIP_SMOKE:-0}" != "1" ]; then
  mkdir -p "$WORK/xdg-config" "$WORK/xdg-data" "$WORK/xdg-cache" "$WORK/xdg-state" "$WORK/tmp"
  smoke=$(
    cd "$WORK" && \
    TMPDIR="$WORK/tmp" \
    LD_LIBRARY_PATH="$PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
    LD_PRELOAD="$stage/libexec/opencode-termux/libtagfix.so" \
    OPENCODE_DISABLE_AUTOUPDATE=1 \
    XDG_CONFIG_HOME="$WORK/xdg-config" XDG_DATA_HOME="$WORK/xdg-data" \
    XDG_CACHE_HOME="$WORK/xdg-cache" XDG_STATE_HOME="$WORK/xdg-state" \
    "$stage/libexec/opencode-termux/opencode.bin" --version 2>&1
  ) || die "downloaded binary failed its --version smoke test: $smoke"
  say "Smoke test OK: $smoke"
fi

mkdir -p "$PREFIX/libexec" "$PREFIX/share" "$PREFIX/bin" || die "cannot create install directories under $PREFIX"
rm -rf "$PREFIX/libexec/opencode-termux.new" "$PREFIX/share/opencode-termux.new"
cp -a "$stage/libexec/opencode-termux" "$PREFIX/libexec/opencode-termux.new" || die "cannot stage libexec files (free disk space and retry)"
cp -a "$stage/share/opencode-termux" "$PREFIX/share/opencode-termux.new" || die "cannot stage share files (free disk space and retry)"
# install.sh is the fresh-install path: a rollback backup from an earlier update would be stale after this install.
rm -rf "$PREFIX/libexec/opencode-termux-backup" || die "cannot remove stale rollback backup"
rm -rf "$PREFIX/libexec/opencode-termux" "$PREFIX/share/opencode-termux" || die "cannot replace existing files"
mv "$PREFIX/libexec/opencode-termux.new" "$PREFIX/libexec/opencode-termux" || die "cannot install libexec files"
mv "$PREFIX/share/opencode-termux.new" "$PREFIX/share/opencode-termux" || die "cannot install share files"
for name in opencode opencode-termux; do
  cp "$stage/bin/$name" "$PREFIX/bin/.$name.new" || die "cannot stage $name"
  chmod 755 "$PREFIX/bin/.$name.new" || die "cannot make $name executable"
  mv -f "$PREFIX/bin/.$name.new" "$PREFIX/bin/$name" || die "cannot install $name"
done
say "Installed opencode-termux $VERSION ($ARCH) into $PREFIX"
if [ "$TEST_MODE" != "1" ]; then
  say "Run 'opencode' to start, or 'opencode-termux doctor' to check the installation."
fi
