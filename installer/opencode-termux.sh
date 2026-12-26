#!/data/data/com.termux/files/usr/bin/sh
# opencode-termux: installer/updater/rollback/doctor for the native Termux build of OpenCode.
set -u

REPO="__REPO__"
REPO="${OPENCODE_TERMUX_REPO:-$REPO}"

SELF="$0"
if command -v readlink >/dev/null 2>&1; then
  RESOLVED=$(readlink -f -- "$SELF" 2>/dev/null) || RESOLVED=""
  [ -n "$RESOLVED" ] && SELF="$RESOLVED"
fi
BINDIR=$(CDPATH='' cd -- "$(dirname -- "$SELF")" && pwd)
PREFIX=$(CDPATH='' cd -- "$BINDIR/.." && pwd)
LIBEXEC_DIR="$PREFIX/libexec/opencode-termux"
SHARE_DIR="$PREFIX/share/opencode-termux"
BACKUP_DIR="$PREFIX/libexec/opencode-termux-backup"
UPSTREAM_VERSION="2.6.7"
WORK=""

say() { printf '%s\n' "$*"; }
die() { printf 'opencode-termux: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

cleanup() {
  [ -n "$WORK" ] && [ -d "$WORK" ] && rm -rf "$WORK"
}
trap cleanup EXIT HUP INT TERM

http_get() { # url outfile
  if have curl; then
    curl -fsSL --retry 3 --connect-timeout 20 -o "$2" "$1"
  elif have wget; then
    wget -q -O "$2" "$1"
  else
    die "curl or wget is required (pkg install curl)"
  fi
}

http_cat() { # url
  if have curl; then
    curl -fsSL --retry 3 --connect-timeout 20 "$1"
  elif have wget; then
    wget -q -O - "$1"
  else
    die "curl or wget is required (pkg install curl)"
  fi
}

arch_name() {
  case "$(uname -m)" in
    aarch64|arm64) echo aarch64 ;;
    x86_64|amd64) echo x86_64 ;;
    *) die "unsupported architecture $(uname -m): this build supports aarch64 and x86_64 Termux only" ;;
  esac
}

current_version() {
  if [ -f "$SHARE_DIR/VERSION" ]; then
    tr -d ' \r\n' < "$SHARE_DIR/VERSION"
  else
    echo "not-installed"
  fi
}

latest_version() {
  tag=""
  body=""
  if have curl; then
    body=$(curl -fsSL --retry 3 --connect-timeout 20 "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null) || body=""
  elif have wget; then
    body=$(wget -q -O - "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null) || body=""
  fi
  tag=$(printf '%s\n' "$body" | sed -n 's/^[[:space:]]*"tag_name":[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1)
  if [ -z "$tag" ] && have curl; then
    # API rate limit fallback: follow the /releases/latest redirect and take the tag from the final URL.
    url=$(curl -fsSLI --retry 3 --connect-timeout 20 -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest" 2>/dev/null) || url=""
    tag=${url##*/}
    case "$tag" in v[0-9]*) ;; *) tag="" ;; esac
  fi
  [ -n "$tag" ] || die "could not determine the latest release of $REPO (set OPENCODE_TERMUX_VERSION to install a specific version)"
  printf '%s\n' "${tag#v}"
}

fetch_and_stage() { # version workdir -> sets STAGE
  version="$1"
  work="$2"
  STAGE=""
  arch=$(arch_name)
  tag="v$version"
  base="${OPENCODE_TERMUX_BASE_URL:-https://github.com/$REPO/releases/download}/$tag"
  artifact="opencode-termux-$version-$arch.tar.gz"
  say "Downloading $artifact"
  http_get "$base/SHA256SUMS" "$work/SHA256SUMS" || die "failed to download $base/SHA256SUMS"
  http_get "$base/$artifact" "$work/$artifact" || die "failed to download $base/$artifact"
  expected=$(awk -v f="$artifact" '$2 == f { print $1; exit }' "$work/SHA256SUMS")
  [ -n "$expected" ] || die "SHA256SUMS has no entry for $artifact"
  actual=$(sha256sum "$work/$artifact" | awk '{ print $1 }')
  [ "$actual" = "$expected" ] || die "checksum mismatch for $artifact: expected $expected, got $actual"
  say "Checksum OK ($actual)"
  stage="$work/stage"
  mkdir -p "$stage" || die "cannot create $stage"
  tar -xzf "$work/$artifact" -C "$stage" || die "failed to extract $artifact"
  for required in bin/opencode bin/opencode-termux libexec/opencode-termux/opencode.bin libexec/opencode-termux/libtagfix.so share/opencode-termux/VERSION share/opencode-termux/FILES.sha256; do
    [ -e "$stage/$required" ] || die "artifact is missing $required"
  done
  [ "$(tr -d ' \r\n' < "$stage/share/opencode-termux/VERSION")" = "$version" ] || die "artifact VERSION does not match $version"
  ( cd "$stage" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null 2>&1 ) || die "artifact failed its internal file checksum verification"
  say "File checksums OK"
  if [ "${OPENCODE_TERMUX_SKIP_SMOKE:-0}" != "1" ]; then
    mkdir -p "$work/xdg-config" "$work/xdg-data" "$work/xdg-cache" "$work/xdg-state" "$work/tmp"
    smoke=$(
      cd "$work" && \
      TMPDIR="$work/tmp" \
      LD_LIBRARY_PATH="$PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}" \
      LD_PRELOAD="$stage/libexec/opencode-termux/libtagfix.so" \
      OPENCODE_DISABLE_AUTOUPDATE=1 \
      XDG_CONFIG_HOME="$work/xdg-config" XDG_DATA_HOME="$work/xdg-data" \
      XDG_CACHE_HOME="$work/xdg-cache" XDG_STATE_HOME="$work/xdg-state" \
      "$stage/libexec/opencode-termux/opencode.bin" --version 2>&1
    ) || die "staged binary failed its --version smoke test: $smoke"
    case "$smoke" in
      *"$UPSTREAM_VERSION"*) ;;
      *) die "staged binary reported an unexpected version: $smoke" ;;
    esac
    say "Smoke test OK: $smoke"
  fi
  STAGE="$stage"
}

backup_current() {
  rm -rf "$BACKUP_DIR"
  mkdir -p "$BACKUP_DIR/bin" "$BACKUP_DIR/libexec" "$BACKUP_DIR/share" || die "cannot create backup directory"
  [ -f "$BINDIR/opencode" ] && cp -p "$BINDIR/opencode" "$BACKUP_DIR/bin/opencode"
  [ -f "$BINDIR/opencode-termux" ] && cp -p "$BINDIR/opencode-termux" "$BACKUP_DIR/bin/opencode-termux"
  [ -d "$LIBEXEC_DIR" ] && cp -a "$LIBEXEC_DIR" "$BACKUP_DIR/libexec/opencode-termux"
  [ -d "$SHARE_DIR" ] && cp -a "$SHARE_DIR" "$BACKUP_DIR/share/opencode-termux"
  current_version > "$BACKUP_DIR/VERSION"
}

install_stage() { # stage version
  stage="$1"
  say "Installing OpenCode $(cat "$stage/share/opencode-termux/VERSION") into $PREFIX"
  mkdir -p "$PREFIX/libexec" "$PREFIX/share" "$BINDIR" || die "cannot create install directories"
  rm -rf "$PREFIX/libexec/opencode-termux.new" "$PREFIX/share/opencode-termux.new"
  cp -a "$stage/libexec/opencode-termux" "$PREFIX/libexec/opencode-termux.new" || die "cannot stage libexec"
  cp -a "$stage/share/opencode-termux" "$PREFIX/share/opencode-termux.new" || die "cannot stage share files"
  rm -rf "$LIBEXEC_DIR" "$SHARE_DIR"
  mv "$PREFIX/libexec/opencode-termux.new" "$LIBEXEC_DIR" || die "cannot install libexec"
  mv "$PREFIX/share/opencode-termux.new" "$SHARE_DIR" || die "cannot install share files"
  for name in opencode opencode-termux; do
    cp "$stage/bin/$name" "$BINDIR/.$name.new" || die "cannot stage $name"
    chmod 755 "$BINDIR/.$name.new"
    mv -f "$BINDIR/.$name.new" "$BINDIR/$name" || die "cannot install $name"
  done
}

cmd_update() {
  want=""
  force=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --version) [ $# -ge 2 ] || die "--version needs a value"; want="${2#v}"; shift 2 ;;
      --version=*) want="${1#--version=}"; want="${want#v}"; shift ;;
      --force) force=1; shift ;;
      --help|-h) say "Usage: opencode-termux update [--version VERSION] [--force]"; return 0 ;;
      *) shift ;; # ignore flags forwarded by `opencode upgrade` (for example --method)
    esac
  done
  have sha256sum || die "sha256sum is required (pkg install coreutils)"
  have tar || die "tar is required (pkg install tar)"
  current=$(current_version)
  target="${want:-${OPENCODE_TERMUX_VERSION:-}}"
  if [ -z "$target" ]; then
    target=$(latest_version) || exit 1
  fi
  target="${target#v}"
  if [ "$target" = "$current" ] && [ "$force" != "1" ]; then
    say "opencode-termux $current is already installed (use --force to reinstall)"
    return 0
  fi
  WORK=$(mktemp -d "${TMPDIR:-$PREFIX/tmp}/opencode-termux.XXXXXX") || die "cannot create a temporary directory"
  fetch_and_stage "$target" "$WORK" || exit 1
  stage="$STAGE"
  if [ -d "$LIBEXEC_DIR" ]; then
    backup_current
  fi
  install_stage "$stage" "$target"
  say "Installed opencode-termux $target. Run 'opencode' to start."
}

cmd_rollback() {
  [ -d "$BACKUP_DIR" ] || die "no previous version is available to roll back to"
  old=$(tr -d ' \r\n' < "$BACKUP_DIR/VERSION" 2>/dev/null || true)
  [ -n "$old" ] || die "backup is incomplete"
  rm -rf "$PREFIX/libexec/opencode-termux.rollback"
  cp -a "$BACKUP_DIR/libexec/opencode-termux" "$PREFIX/libexec/opencode-termux.rollback" || die "cannot restore libexec"
  rm -rf "$LIBEXEC_DIR" "$SHARE_DIR"
  mv "$PREFIX/libexec/opencode-termux.rollback" "$LIBEXEC_DIR"
  cp -a "$BACKUP_DIR/share/opencode-termux" "$SHARE_DIR" || die "cannot restore share files"
  for name in opencode opencode-termux; do
    cp "$BACKUP_DIR/bin/$name" "$BINDIR/.$name.new" || die "cannot restore $name"
    chmod 755 "$BINDIR/.$name.new" || die "cannot restore $name"
    mv -f "$BINDIR/.$name.new" "$BINDIR/$name" || die "cannot restore $name"
  done
  rm -rf "$BACKUP_DIR"
  say "Rolled back to opencode-termux $old"
}

cmd_doctor() {
  failures=0
  fail() { say "FAIL: $*"; failures=$((failures + 1)); }
  ok() { say "ok:   $*"; }
  say "opencode-termux $(current_version) ($(uname -m), prefix $PREFIX)"
  if [ -f "$SHARE_DIR/FILES.sha256" ] && ( cd "$PREFIX" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null 2>&1 ); then
    ok "installed files match their checksums"
  else
    fail "installed files are missing or do not match share/opencode-termux/FILES.sha256 (reinstall with: opencode-termux update --force)"
  fi
  if [ -x "$LIBEXEC_DIR/opencode.bin" ]; then ok "opencode.bin is executable"; else fail "libexec/opencode-termux/opencode.bin is missing"; fi
  if [ -f "$LIBEXEC_DIR/libtagfix.so" ]; then ok "libtagfix.so present"; else fail "libexec/opencode-termux/libtagfix.so is missing"; fi
  if have rg; then ok "ripgrep found at $(command -v rg)"; else fail "ripgrep (rg) is not installed; run: pkg install ripgrep"; fi
  if [ -f "$PREFIX/lib/libc++_shared.so" ]; then ok "libc++_shared.so present"; else fail "libc++ is not installed; run: pkg install libc++"; fi
  if [ -d "${TMPDIR:-$PREFIX/tmp}" ] && [ -w "${TMPDIR:-$PREFIX/tmp}" ]; then ok "TMPDIR is writable (${TMPDIR:-$PREFIX/tmp})"; else fail "TMPDIR is not writable; run: mkdir -p \${TMPDIR:-$PREFIX/tmp}"; fi
  if [ "$failures" -eq 0 ]; then say "doctor: all checks passed"; return 0; fi
  say "doctor: $failures check(s) failed"
  return 1
}

cmd_uninstall() {
  purge=0
  if [ "${1:-}" = "--purge" ]; then purge=1; fi
  rm -f "$BINDIR/opencode" "$BINDIR/opencode-termux"
  rm -rf "$LIBEXEC_DIR" "$BACKUP_DIR" "$SHARE_DIR"
  if [ "$purge" = "1" ]; then
    rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/opencode" "${XDG_DATA_HOME:-$HOME/.local/share}/opencode" \
           "${XDG_STATE_HOME:-$HOME/.local/state}/opencode" "${XDG_CACHE_HOME:-$HOME/.cache}/opencode"
    say "Uninstalled opencode-termux and removed its config, sessions and cache."
  else
    say "Uninstalled opencode-termux. Config, sessions and cache under your XDG directories were kept."
  fi
}

cmd_version() {
  say "opencode-termux $(current_version) (OpenCode $UPSTREAM_VERSION, $(arch_name))"
}

cmd_help() {
  cat <<'EOF'
opencode-termux - native OpenCode for Termux

Usage: opencode-termux <command> [options]

Commands:
  update [--version VERSION] [--force]   Download, verify and install the latest release
  rollback                               Restore the previous installed version
  doctor                                 Check the installation and Termux dependencies
  version                                Show the installed version
  uninstall [--purge]                    Remove opencode-termux (--purge also removes config/sessions)
  help                                   Show this help

Environment:
  OPENCODE_TERMUX_VERSION     Version to install/update to (default: latest release)
  OPENCODE_TERMUX_REPO        GitHub repository that hosts releases (default: __REPO__)
  OPENCODE_TERMUX_BASE_URL    Override the download base URL (useful for mirrors)
EOF
}

cmd="${1:-help}"
[ $# -gt 0 ] && shift
case "$cmd" in
  update|upgrade) cmd_update "$@" ;;
  rollback) cmd_rollback "$@" ;;
  doctor) cmd_doctor "$@" ;;
  uninstall) cmd_uninstall "$@" ;;
  version|--version|-V) cmd_version ;;
  help|--help|-h) cmd_help ;;
  *) die "unknown command '$cmd' (try: opencode-termux help)" ;;
esac
