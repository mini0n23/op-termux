#!/data/data/com.termux/files/usr/bin/sh
# OpenCode for Termux launcher (installed by opencode-termux; do not edit).
set -u

SELF="$0"
if command -v readlink >/dev/null 2>&1; then
  RESOLVED=$(readlink -f -- "$SELF" 2>/dev/null) || RESOLVED=""
  [ -n "$RESOLVED" ] && SELF="$RESOLVED"
fi
BINDIR=$(CDPATH='' cd -- "$(dirname -- "$SELF")" && pwd)
PREFIX=$(CDPATH='' cd -- "$BINDIR/.." && pwd)
LIBEXEC="$PREFIX/libexec/opencode-termux"
BIN="$LIBEXEC/opencode.bin"

if [ ! -x "$BIN" ]; then
  echo "opencode: $BIN is missing or not executable. Reinstall with the opencode-termux installer." >&2
  exit 1
fi

# Upgrades and uninstalls are owned by opencode-termux: it fetches checksum-verified release artifacts built from
# pinned upstream sources. Upstream's own self-updater cannot run on Android and would pull glibc binaries.
case "${1:-}" in
  upgrade|update)
    shift
    exec sh "$BINDIR/opencode-termux" update "$@"
    ;;
  uninstall)
    shift
    exec sh "$BINDIR/opencode-termux" uninstall "$@"
    ;;
esac

# Termux is the only source of a writable temp directory; the persistent PTY daemon needs an absolute, short socket
# directory (its default /tmp is not writable on Android).
if [ -z "${TMPDIR:-}" ]; then
  TMPDIR="$PREFIX/tmp"
fi
case "$TMPDIR" in /*) ;; *) TMPDIR="$PREFIX/tmp" ;; esac
[ -d "$TMPDIR" ] || mkdir -p "$TMPDIR" 2>/dev/null || true
export TMPDIR

: "${OPENCODE_PTY_SOCKET_DIR:=}"
if [ -z "$OPENCODE_PTY_SOCKET_DIR" ]; then
  SOCKDIR="$TMPDIR"
  # opencode-pty appends /opencode-pty-<uid>/<32 hex>.sock (~57 bytes for a 5-digit uid). Keep the socket directory
  # at <= 45 characters so the full path fits Android's 108-byte sun_path limit; fall back to Termux's short tmp.
  if [ "${#SOCKDIR}" -gt 45 ] && [ -d /data/data/com.termux/files/usr/tmp ] && [ -w /data/data/com.termux/files/usr/tmp ]; then
    SOCKDIR=/data/data/com.termux/files/usr/tmp
  fi
  export OPENCODE_PTY_SOCKET_DIR="$SOCKDIR"
fi

# @parcel/watcher's Android binding links against libc++_shared.so, which Termux ships in $PREFIX/lib.
export LD_LIBRARY_PATH="$PREFIX/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"

# Disable Bionic software heap pointer tagging for this process (see native/tagfix/tagfix.c): Bun and OpenTUI assume
# user-space pointers fit in 53 bits, while Android 11+ tags heap pointers in the top byte.
TAGFIX="$LIBEXEC/libtagfix.so"
if [ -f "$TAGFIX" ]; then
  case ":${LD_PRELOAD:-}:" in
    *":$TAGFIX:"*) ;;
    *) export LD_PRELOAD="$TAGFIX${LD_PRELOAD:+:$LD_PRELOAD}" ;;
  esac
fi

# This build is updated through `opencode-termux update` (or `opencode upgrade`), never by upstream's self-updater.
export OPENCODE_DISABLE_AUTOUPDATE=1

# Standard XDG locations under Termux's home directory.
: "${XDG_CONFIG_HOME:=$HOME/.config}"
: "${XDG_DATA_HOME:=$HOME/.local/share}"
: "${XDG_CACHE_HOME:=$HOME/.cache}"
: "${XDG_STATE_HOME:=$HOME/.local/state}"
export XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME

exec "$BIN" "$@"
