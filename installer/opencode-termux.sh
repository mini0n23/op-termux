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
WORK=""

say() { printf '%s\n' "$*"; }
die() { printf 'opencode-termux: %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

cleanup() {
  [ -n "$WORK" ] && [ -d "$WORK" ] && rm -rf "$WORK"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

http_get() { # url outfile
  case "$1" in
    file://*)
      # Local mirror: Termux's curl cannot open file:// URLs on shared storage (/storage/emulated/0); copy directly.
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
  expected=$(tr -d '\r' < "$work/SHA256SUMS" | awk -v f="$artifact" '$2 == f { print $1; exit }')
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
    upstream="${version%-termux.*}"
    case "$smoke" in
      *"$upstream"*) ;;
      *) die "staged binary reported an unexpected version: $smoke" ;;
    esac
    say "Smoke test OK: $smoke"
  fi
  STAGE="$stage"
}

backup_current() {
  rm -rf "$BACKUP_DIR" || die "cannot remove old rollback backup"
  mkdir -p "$BACKUP_DIR/bin" "$BACKUP_DIR/libexec" "$BACKUP_DIR/share" || die "cannot create backup directory"
  for name in opencode opencode-termux; do
    if [ -f "$BINDIR/$name" ]; then
      cp -p "$BINDIR/$name" "$BACKUP_DIR/bin/$name" || die "cannot back up $name (free disk space and retry)"
    fi
  done
  if [ -d "$LIBEXEC_DIR" ]; then
    cp -a "$LIBEXEC_DIR" "$BACKUP_DIR/libexec/opencode-termux" || die "cannot back up libexec files (free disk space and retry)"
  fi
  if [ -d "$SHARE_DIR" ]; then
    cp -a "$SHARE_DIR" "$BACKUP_DIR/share/opencode-termux" || die "cannot back up share files (free disk space and retry)"
  fi
  current_version > "$BACKUP_DIR/VERSION" || die "cannot write backup VERSION"
  if [ ! -f "$BACKUP_DIR/bin/opencode" ] || [ ! -f "$BACKUP_DIR/bin/opencode-termux" ] \
    || [ ! -f "$BACKUP_DIR/libexec/opencode-termux/opencode.bin" ] \
    || [ ! -f "$BACKUP_DIR/share/opencode-termux/FILES.sha256" ]; then
    die "rollback backup is incomplete; aborting before changing the installation"
  fi
  ( cd "$BACKUP_DIR" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null 2>&1 ) \
    || die "rollback backup failed checksum verification; aborting before changing the installation"
}

install_stage() { # stage version
  stage="$1"
  say "Installing OpenCode $(cat "$stage/share/opencode-termux/VERSION") into $PREFIX"
  mkdir -p "$PREFIX/libexec" "$PREFIX/share" "$BINDIR" || die "cannot create install directories"
  rm -rf "$PREFIX/libexec/opencode-termux.new" "$PREFIX/share/opencode-termux.new"
  cp -a "$stage/libexec/opencode-termux" "$PREFIX/libexec/opencode-termux.new" || die "cannot stage libexec (free disk space and retry)"
  cp -a "$stage/share/opencode-termux" "$PREFIX/share/opencode-termux.new" || die "cannot stage share files (free disk space and retry)"
  rm -rf "$LIBEXEC_DIR" "$SHARE_DIR" || die "cannot replace existing files"
  mv "$PREFIX/libexec/opencode-termux.new" "$LIBEXEC_DIR" || die "cannot install libexec"
  mv "$PREFIX/share/opencode-termux.new" "$SHARE_DIR" || die "cannot install share files"
  for name in opencode opencode-termux; do
    cp "$stage/bin/$name" "$BINDIR/.$name.new" || die "cannot stage $name"
    chmod 755 "$BINDIR/.$name.new" || die "cannot make $name executable"
    mv -f "$BINDIR/.$name.new" "$BINDIR/$name" || die "cannot install $name"
  done
}

cmd_update() {
  want=""
  force=0
  while [ $# -gt 0 ]; do
    case "$1" in
      --version|--target)
        [ $# -ge 2 ] || die "$1 needs a value"
        want="${2#v}"
        shift 2
        ;;
      --version=*|--target=*)
        want="${1#*=}"
        want="${want#v}"
        shift
        ;;
      --method|-m)
        [ $# -ge 2 ] || die "$1 needs a value"
        shift 2
        ;;
      --method=*|-m=*)
        shift
        ;;
      --force) force=1; shift ;;
      --help|-h) say "Usage: opencode-termux update [VERSION | --version VERSION] [--method METHOD] [--force]"; return 0 ;;
      -*) shift ;;
      *)
        if [ -z "$want" ]; then want="${1#v}"; fi
        shift
        ;;
    esac
  done
  have sha256sum || die "sha256sum is required (pkg install coreutils)"
  have tar || die "tar is required (pkg install tar)"
  for tool in awk sed head tr mktemp wc df; do
    have "$tool" || die "$tool is required (pkg install coreutils gawk)"
  done
  have curl || have wget || die "curl or wget is required (pkg install curl)"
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
  # Update peak = downloaded tarball + extracted stage + verified rollback backup + new copy.
  avail_kb=$(df -Pk "$PREFIX" 2>/dev/null | awk 'NR==2 { print $(NF-2) }')
  case "$avail_kb" in
    ''|*[!0-9]*) ;;
    *)
      if [ "$avail_kb" -lt 850000 ]; then
        die "not enough free space under $PREFIX: ${avail_kb} KiB available, at least 850000 KiB (~830 MiB) is needed for an update; free some space and retry"
      fi
      ;;
  esac
  TMPROOT="${TMPDIR:-$PREFIX/tmp}"
  [ -d "$TMPROOT" ] || mkdir -p "$TMPROOT" 2>/dev/null || true
  WORK=$(mktemp -d "$TMPROOT/opencode-termux.XXXXXX") || die "cannot create a temporary directory in $TMPROOT"
  fetch_and_stage "$target" "$WORK" || exit 1
  stage="$STAGE"
  if [ -d "$LIBEXEC_DIR" ]; then
    backup_current
  fi
  if ! ( install_stage "$stage" "$target" ); then
    if [ -d "$BACKUP_DIR" ]; then
      say "Install failed; restoring the previous version from the verified backup" >&2
      cmd_rollback
    fi
    die "failed to install opencode-termux $target"
  fi
  say "Installed opencode-termux $target. Run 'opencode' to start."
}

cmd_rollback() {
  [ -d "$BACKUP_DIR" ] || die "no previous version is available to roll back to"
  old=$(tr -d ' \r\n' < "$BACKUP_DIR/VERSION" 2>/dev/null || true)
  [ -n "$old" ] || die "backup is incomplete; not rolling back"
  have sha256sum || die "sha256sum is required (pkg install coreutils)"
  if [ ! -f "$BACKUP_DIR/bin/opencode" ] || [ ! -f "$BACKUP_DIR/bin/opencode-termux" ] \
    || [ ! -f "$BACKUP_DIR/libexec/opencode-termux/opencode.bin" ] \
    || [ ! -f "$BACKUP_DIR/share/opencode-termux/FILES.sha256" ]; then
    die "backup is incomplete; not rolling back"
  fi
  ( cd "$BACKUP_DIR" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null 2>&1 ) \
    || die "backup failed checksum verification; not rolling back (run: opencode-termux update --force)"
  rm -rf "$PREFIX/libexec/opencode-termux.rollback" || die "cannot prepare rollback staging directory"
  cp -a "$BACKUP_DIR/libexec/opencode-termux" "$PREFIX/libexec/opencode-termux.rollback" || die "cannot restore libexec"
  rm -rf "$LIBEXEC_DIR" "$SHARE_DIR" || die "cannot replace existing files"
  mv "$PREFIX/libexec/opencode-termux.rollback" "$LIBEXEC_DIR" || die "cannot restore libexec"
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
  cv=$(current_version)
  upstream="${cv%-termux.*}"
  say "opencode-termux $cv ($(uname -m), prefix $PREFIX)"
  for tool in sha256sum awk sed head tr mktemp wc tar df; do
    if ! have "$tool"; then fail "missing required tool: $tool (pkg install coreutils gawk tar)"; fi
  done
  if ! have curl && ! have wget; then fail "curl or wget is missing (pkg install curl)"; fi
  if ! have sha256sum; then
    fail "cannot verify installed files: sha256sum is missing (pkg install coreutils)"
  elif [ -f "$SHARE_DIR/FILES.sha256" ] && ( cd "$PREFIX" && sha256sum -c share/opencode-termux/FILES.sha256 >/dev/null 2>&1 ); then
    ok "installed files match their checksums"
  else
    fail "installed files are missing or do not match share/opencode-termux/FILES.sha256 (reinstall with: opencode-termux update --force)"
  fi
  if [ -x "$LIBEXEC_DIR/opencode.bin" ]; then ok "opencode.bin is executable"; else fail "libexec/opencode-termux/opencode.bin is missing"; fi
  if [ -f "$LIBEXEC_DIR/libtagfix.so" ]; then ok "libtagfix.so present"; else fail "libexec/opencode-termux/libtagfix.so is missing"; fi
  case "$(uname -m)" in
    aarch64|arm64) inst_arch=aarch64 ;;
    x86_64|amd64) inst_arch=x86_64 ;;
    *) inst_arch=$(uname -m) ;;
  esac
  if [ -f "$SHARE_DIR/manifest.json" ] && grep -q "\"arch\": \"$inst_arch\"" "$SHARE_DIR/manifest.json"; then
    ok "installation architecture matches $(uname -m) ($inst_arch)"
  else
    fail "manifest.json architecture does not match $(uname -m) ($inst_arch); reinstall with the kit/tarball for this device"
  fi
  if have rg; then ok "ripgrep found at $(command -v rg)"; else fail "ripgrep (rg) is not installed; run: pkg install ripgrep"; fi
  if [ -f "$PREFIX/lib/libc++_shared.so" ]; then ok "libc++_shared.so present"; else fail "libc++ is not installed; run: pkg install libc++"; fi
  if [ -d "${TMPDIR:-$PREFIX/tmp}" ] && [ -w "${TMPDIR:-$PREFIX/tmp}" ]; then ok "TMPDIR is writable (${TMPDIR:-$PREFIX/tmp})"; else fail "TMPDIR is not writable; run: mkdir -p \${TMPDIR:-$PREFIX/tmp}"; fi
  sockdir="${OPENCODE_PTY_SOCKET_DIR:-${TMPDIR:-$PREFIX/tmp}}"
  socklen=$(printf '%s' "$sockdir" | wc -c | tr -d ' ')
  case "$sockdir" in
    /*)
      if [ "$socklen" -le 45 ]; then
        ok "PTY socket directory is absolute and short ($sockdir)"
      else
        fail "PTY socket directory '$sockdir' is too long for Android's 108-byte Unix socket limit (${socklen} > 45 chars); export a short OPENCODE_PTY_SOCKET_DIR such as /data/data/com.termux/files/usr/tmp"
      fi
      ;;
    *) fail "PTY socket directory '$sockdir' must be an absolute path (set OPENCODE_PTY_SOCKET_DIR or TMPDIR)" ;;
  esac
  if [ "${OPENCODE_TERMUX_TEST_MODE:-0}" = "1" ]; then
    ok "launcher smoke test skipped (OPENCODE_TERMUX_TEST_MODE=1)"
  elif [ ! -x "$BINDIR/opencode" ]; then
    fail "launcher $BINDIR/opencode is missing or not executable"
  else
    out=$("$BINDIR/opencode" --version 2>&1)
    rc=$?
    if [ "$rc" -eq 0 ] && printf '%s' "$out" | grep -qF "$upstream"; then
      ok "launcher smoke test: $out"
    else
      fail "launcher smoke test failed (exit $rc): $out"
    fi
  fi
  if [ "$failures" -eq 0 ]; then say "doctor: all checks passed"; return 0; fi
  say "doctor: $failures check(s) failed"
  return 1
}

cmd_uninstall() {
  purge=0
  dry=0
  for arg in "$@"; do
    case "$arg" in
      --purge) purge=1 ;;
      --dry-run) dry=1 ;;
      --force|-f) ;;
      *) die "unknown uninstall option '$arg' (usage: opencode-termux uninstall [--dry-run] [--purge])" ;;
    esac
  done
  if [ "$dry" = "1" ]; then
    say "Would remove $BINDIR/opencode, $BINDIR/opencode-termux, $LIBEXEC_DIR, $BACKUP_DIR and $SHARE_DIR$( [ "$purge" = "1" ] && printf ' plus OpenCode config, sessions and cache under XDG directories' )."
    return 0
  fi
  rm -f "$BINDIR/opencode" "$BINDIR/opencode-termux" || die "cannot remove launchers"
  rm -rf "$LIBEXEC_DIR" "$BACKUP_DIR" "$SHARE_DIR" || die "cannot remove installed files"
  if [ "$purge" = "1" ]; then
    rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/opencode" "${XDG_DATA_HOME:-$HOME/.local/share}/opencode" \
           "${XDG_STATE_HOME:-$HOME/.local/state}/opencode" "${XDG_CACHE_HOME:-$HOME/.cache}/opencode"
    say "Uninstalled opencode-termux and removed its config, sessions and cache."
  else
    say "Uninstalled opencode-termux. Config, sessions and cache under your XDG directories were kept."
  fi
}

cmd_version() {
  cv=$(current_version)
  say "opencode-termux $cv (OpenCode ${cv%-termux.*}, $(arch_name))"
}

cmd_help() {
  cat <<'EOF'
opencode-termux - native OpenCode for Termux

Usage: opencode-termux <command> [options]

Commands:
  update [VERSION | --version VERSION] [--method METHOD] [--force]
                                         Download, verify and install a release (default: latest)
  rollback                               Restore the previous installed version (verified backup)
  doctor                                 Check the installation, architecture and Termux dependencies
  version                                Show the installed version
  uninstall [--dry-run] [--purge]        Remove opencode-termux (--purge also removes config/sessions)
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
