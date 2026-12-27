#!/data/data/com.termux/files/usr/bin/sh
# OpenCode for Termux - on-device pre-publish verification.
#
# Run inside Termux from an extracted device-test kit:
#   sh device-test.sh                 install into an isolated test prefix and run all checks
#   sh device-test.sh --real-prefix   install into the real Termux prefix ($PREFIX)
#   sh device-test.sh --skip-tui      skip the 15 s TUI PTY smoke test
#   sh device-test.sh --cleanup       remove the isolated test prefix and exit
#
# The script writes a report to $HOME/opencode-termux-device-report.txt (override with OPENCODE_TERMUX_REPORT).
# Nothing is uploaded anywhere; share the report yourself if a check fails.
set -u

say() { printf '%s\n' "$*"; }
die() { printf 'device-test: %s\n' "$*" >&2; exit 2; }
have() { command -v "$1" >/dev/null 2>&1; }

MODE=isolated
SKIP_TUI=0
for arg in "$@"; do
  case "$arg" in
    --real-prefix) MODE=real ;;
    --skip-tui) SKIP_TUI=1 ;;
    --cleanup)
      rm -rf "${OPENCODE_TERMUX_TEST_ROOT:-$HOME/.opencode-termux-test}"
      say "Removed isolated test installation"
      exit 0
      ;;
    --help|-h)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) die "unknown option '$arg' (try --help)" ;;
  esac
done

KIT_DIR=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
[ -f "$KIT_DIR/VERSION" ] || die "VERSION missing; extract the whole device-test kit archive"
VERSION=$(tr -d ' \r\n' < "$KIT_DIR/VERSION")
UPSTREAM_VERSION="${VERSION%-termux.*}"
KIT_ARCH=""
[ -f "$KIT_DIR/ARCH" ] && KIT_ARCH=$(tr -d ' \r\n' < "$KIT_DIR/ARCH")
MIRROR="$KIT_DIR/mirror"
REPORT="${OPENCODE_TERMUX_REPORT:-$HOME/opencode-termux-device-report.txt}"
REAL_PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
TEST_ROOT="${OPENCODE_TERMUX_TEST_ROOT:-$HOME/.opencode-termux-test}"
TEST_PREFIX="$TEST_ROOT/prefix"
TEST_MODE="${OPENCODE_TERMUX_TEST_MODE:-0}"

PASSED=0
FAILED=0
WORK=""
OPENCODE_BIN=""
STOP_SERVICE_ON_EXIT=0
# shellcheck disable=SC2317 # invoked by the trap below
cleanup() {
  if [ "$STOP_SERVICE_ON_EXIT" = "1" ] && [ -n "$OPENCODE_BIN" ] && [ -x "$OPENCODE_BIN" ]; then
    "$OPENCODE_BIN" service stop >/dev/null 2>&1 || true
  fi
  [ -n "$WORK" ] && [ -d "$WORK" ] && rm -rf "$WORK"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'exit 129' HUP

: > "$REPORT" || die "cannot write report $REPORT"
log() { printf '%s\n' "$*" | tee -a "$REPORT"; }
section() { log ""; log "== $* =="; }
pass() { PASSED=$((PASSED + 1)); log "PASS: $*"; }
fail() { FAILED=$((FAILED + 1)); log "FAIL: $*"; }

show_output() { # indent and keep the report readable
  printf '%s\n' "$1" | head -n 25 | cut -c1-240 | while IFS= read -r line; do log "  | $line"; done
}

run_check() { # name expected-substring command...
  name="$1"
  expected="$2"
  shift 2
  log "  \$ $*"
  out=$("$@" 2>&1)
  rc=$?
  [ -n "$out" ] && show_output "$out"
  if [ "$rc" -ne 0 ]; then
    fail "$name (exit $rc)"
  elif [ -n "$expected" ] && ! printf '%s\n' "$out" | grep -qF -- "$expected"; then
    fail "$name (output does not contain '$expected')"
  else
    pass "$name"
  fi
}

arch_name() {
  case "$(uname -m)" in
    aarch64|arm64) echo aarch64 ;;
    x86_64|amd64) echo x86_64 ;;
    *) return 1 ;;
  esac
}

section "OpenCode for Termux device test ($VERSION)"
log "date: $(date 2>/dev/null || true)"
log "uname: $(uname -a 2>/dev/null || true)"
log "HOME: $HOME"
log "mode: $MODE"

# --- environment checks -----------------------------------------------------------------------------------------
section "Environment checks"
ARCH=$(arch_name) || die "unsupported architecture $(uname -m): only aarch64 and x86_64 Termux are supported"
log "device architecture: $ARCH"
log "kit architecture: ${KIT_ARCH:-unknown} (kit directory: $KIT_DIR)"

if [ "$TEST_MODE" != "1" ]; then
  if have getprop; then
    SDK=$(getprop ro.build.version.sdk 2>/dev/null || true)
    case "$SDK" in
      ''|*[!0-9]*)
        log "Android API level: unknown (getprop could not read ro.build.version.sdk); assuming Android 9+"
        pass "Android API level could not be read by getprop; continuing"
        ;;
      *)
        log "Android release: $(getprop ro.build.version.release 2>/dev/null || true) (API $SDK)"
        if [ "$SDK" -ge 28 ]; then pass "Android API level $SDK (>= 28)"; else fail "Android API level $SDK is below 28 (Android 9)"; fi
        ;;
    esac
    log "device: $(getprop ro.product.manufacturer 2>/dev/null || true) $(getprop ro.product.model 2>/dev/null || true) / $(getprop ro.product.cpu.abi 2>/dev/null || true)"
  else
    log "warning: getprop not found; skipping the Android version check"
  fi
  if [ -d "$REAL_PREFIX" ]; then pass "Termux prefix exists: $REAL_PREFIX"; else fail "Termux prefix missing: $REAL_PREFIX"; fi
fi

for tool in sha256sum tar awk sed grep cut head tee; do
  if have "$tool"; then pass "tool available: $tool"; else fail "missing required tool: $tool (pkg install coreutils tar)"; fi
done
if have curl || have wget; then pass "HTTP client available ($(have curl && echo curl || echo wget))"; else fail "curl/wget missing (pkg install curl)"; fi

ARTIFACT_NAME="opencode-termux-$VERSION-$ARCH.tar.gz"
ARTIFACT="$MIRROR/v$VERSION/$ARTIFACT_NAME"
SUMS="$MIRROR/v$VERSION/SHA256SUMS"
if [ -f "$ARTIFACT" ]; then
  pass "kit contains the $ARCH release tarball"
  if [ ! -f "$SUMS" ]; then
    fail "kit is missing SHA256SUMS ($SUMS); re-extract the complete $ARCH kit: opencode-termux-device-test-$VERSION-$ARCH.tar.gz"
  elif ! tr -d '\r' < "$SUMS" | awk -v f="$ARTIFACT_NAME" '$2 == f { found = 1 } END { exit !found }'; then
    fail "kit SHA256SUMS has no entry for $ARTIFACT_NAME; re-download the $ARCH kit: opencode-termux-device-test-$VERSION-$ARCH.tar.gz"
  fi
else
  if [ "$ARCH" = "aarch64" ]; then OTHER_ARCH=x86_64; else OTHER_ARCH=aarch64; fi
  OTHER_ARTIFACT="$MIRROR/v$VERSION/opencode-termux-$VERSION-$OTHER_ARCH.tar.gz"
  if [ -n "$KIT_ARCH" ] && [ "$KIT_ARCH" != "$ARCH" ]; then
    fail "WRONG KIT ARCHITECTURE: this is the $KIT_ARCH device-test kit, but this device is $ARCH. Download/extract opencode-termux-device-test-$VERSION-$ARCH.tar.gz (from dist/device-test or the device-test-<version> Actions artifact) and run sh device-test.sh from that folder."
  elif [ -f "$OTHER_ARTIFACT" ]; then
    fail "WRONG KIT ARCHITECTURE: this kit contains the $OTHER_ARCH release tarball, not $ARCH. Extract the $ARCH kit (opencode-termux-device-test-$VERSION-$ARCH.tar.gz) and run sh device-test.sh from its folder."
  elif [ -d "$MIRROR/v$VERSION" ]; then
    fail "kit does not contain the $ARCH release tarball ($ARTIFACT). Re-extract the complete $ARCH kit: opencode-termux-device-test-$VERSION-$ARCH.tar.gz"
  else
    fail "kit has no mirror directory at $MIRROR/v$VERSION. Run device-test.sh from inside the extracted opencode-termux-device-test-$VERSION-$ARCH folder (not from a copy of just the script)."
  fi
fi

if [ "$FAILED" -ne 0 ]; then
  section "Summary"
  log "passed=$PASSED failed=$FAILED (environment/setup problems; stopping before install)"
  log "report: $REPORT"
  exit 1
fi

if [ -n "${TMPDIR:-}" ]; then
  WORK=$(mktemp -d "$TMPDIR/opencode-termux-device-test.XXXXXX") || die "cannot create temp dir in $TMPDIR"
else
  [ -d "$REAL_PREFIX/tmp" ] || mkdir -p "$REAL_PREFIX/tmp" 2>/dev/null || true
  WORK=$(mktemp -d "$REAL_PREFIX/tmp/opencode-termux-device-test.XXXXXX") || die "cannot create temp dir in $REAL_PREFIX/tmp"
fi

if [ "$MODE" = "isolated" ]; then
  TARGET_PREFIX="$TEST_PREFIX"
  export HOME="$TEST_ROOT/home"
  export XDG_CONFIG_HOME="$HOME/config"
  export XDG_DATA_HOME="$HOME/data"
  export XDG_CACHE_HOME="$HOME/cache"
  export XDG_STATE_HOME="$HOME/state"
  export TMPDIR="$TEST_PREFIX/tmp"
  export OPENCODE_TEST_HOME="$HOME"
  export OPENCODE_DB="$XDG_DATA_HOME/opencode/opencode.db"
  export OPENCODE_DISABLE_MODELS_FETCH=1
  # Android's Unix socket path limit is 108 bytes: keep the PTY socket directory at Termux's short prefix tmp rather
  # than under the longer isolated HOME.
  [ -d "$REAL_PREFIX/tmp" ] || mkdir -p "$REAL_PREFIX/tmp" 2>/dev/null || true
  export OPENCODE_PTY_SOCKET_DIR="$REAL_PREFIX/tmp"
  mkdir -p "$TEST_PREFIX/lib" "$TEST_PREFIX/etc/tls" "$TMPDIR" \
           "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$XDG_STATE_HOME" || die "cannot create $TEST_ROOT"
  # Seed known-good files from the real Termux prefix so the installer does not reinstall existing dependencies.
  [ -f "$REAL_PREFIX/lib/libc++_shared.so" ] && cp "$REAL_PREFIX/lib/libc++_shared.so" "$TEST_PREFIX/lib/libc++_shared.so"
  [ -f "$REAL_PREFIX/etc/tls/cert.pem" ] && cp "$REAL_PREFIX/etc/tls/cert.pem" "$TEST_PREFIX/etc/tls/cert.pem"
  log "target prefix: $TARGET_PREFIX (isolated HOME=$HOME; existing Termux installation is untouched)"
else
  TARGET_PREFIX="$REAL_PREFIX"
  export OPENCODE_DISABLE_MODELS_FETCH="${OPENCODE_DISABLE_MODELS_FETCH:-1}"
  log "target prefix: $TARGET_PREFIX (real Termux prefix)"
fi

# --- install through the bundled installer ---------------------------------------------------------------------
section "Install release through bundled install.sh"
MIRROR_URL="file://$MIRROR"
if have cygpath; then MIRROR_URL="file:///$(cygpath -m "$MIRROR")"; fi # lets the test harness run under Git Bash
install_out=$(PREFIX="$TARGET_PREFIX" OPENCODE_TERMUX_BASE_URL="$MIRROR_URL" OPENCODE_TERMUX_VERSION="$VERSION" sh "$KIT_DIR/install.sh" 2>&1)
install_rc=$?
[ -n "$install_out" ] && show_output "$install_out"
if [ "$install_rc" -eq 0 ] && [ -x "$TARGET_PREFIX/bin/opencode" ] && [ -x "$TARGET_PREFIX/bin/opencode-termux" ] && [ -f "$TARGET_PREFIX/libexec/opencode-termux/opencode.bin" ]; then
  pass "installer verified checksums, ran its binary smoke test and installed $VERSION"
else
  fail "installer failed (exit $install_rc)"
fi
# In isolated mode the installer may have just installed libc++ into the real prefix via pkg.
if [ "$MODE" = "isolated" ] && [ ! -f "$TARGET_PREFIX/lib/libc++_shared.so" ] && [ -f "$REAL_PREFIX/lib/libc++_shared.so" ]; then
  cp "$REAL_PREFIX/lib/libc++_shared.so" "$TARGET_PREFIX/lib/libc++_shared.so" || true
fi

if [ "$FAILED" -ne 0 ]; then
  section "Summary"
  log "passed=$PASSED failed=$FAILED (installation failed; stopping)"
  log "report: $REPORT"
  exit 1
fi

OPENCODE_BIN="$TARGET_PREFIX/bin/opencode"
MANAGER_BIN="$TARGET_PREFIX/bin/opencode-termux"
WORK_CWD="$WORK/workdir"
mkdir -p "$WORK_CWD" || die "cannot create $WORK_CWD"
cd "$WORK_CWD" || die "cannot enter $WORK_CWD"

# --- CLI / runtime checks --------------------------------------------------------------------------------------
section "CLI and runtime checks"
run_check "opencode-termux version" "$VERSION" "$MANAGER_BIN" version
run_check "opencode-termux doctor" "" "$MANAGER_BIN" doctor
run_check "launcher: opencode --version" "$UPSTREAM_VERSION" "$OPENCODE_BIN" --version
run_check "launcher: opencode --help" "" "$OPENCODE_BIN" --help
run_check "opencode debug paths" "" "$OPENCODE_BIN" debug paths

# --- server, HTTP API and persistent PTY checks (no model credentials needed) ----------------------------------
section "Server, API and persistent PTY checks"
run_check "opencode api --standalone get /api/info (private server)" "persistentPty" "$OPENCODE_BIN" api --standalone get /api/info
if [ "$MODE" = "isolated" ]; then
  SERVICE_PORT=$((40000 + ($$ % 20000)))
  run_check "opencode service set port $SERVICE_PORT" "" "$OPENCODE_BIN" service set port "$SERVICE_PORT"
fi
service_before=$("$OPENCODE_BIN" service status 2>/dev/null | tr -d '\r\n' || true)
case "$service_before" in
  http*) log "background service was already running; it will be left running" ;;
  *) STOP_SERVICE_ON_EXIT=1 ;;
esac
run_check "opencode service start" "" "$OPENCODE_BIN" service start
run_check "opencode service status" "http" "$OPENCODE_BIN" service status

log "  \$ opencode api get /api/info"
api_info=$("$OPENCODE_BIN" api get /api/info 2>&1)
api_rc=$?
[ -n "$api_info" ] && show_output "$api_info"
compact_info=$(printf '%s' "$api_info" | tr -d ' \r\n\t')
if [ "$api_rc" -ne 0 ]; then
  fail "opencode api get /api/info (exit $api_rc)"
elif printf '%s' "$compact_info" | grep -qF "\"version\":\"$UPSTREAM_VERSION\"" && printf '%s' "$compact_info" | grep -qF '"persistentPty":true'; then
  pass "server /api/info reports version $UPSTREAM_VERSION with persistentPty capability"
else
  fail "server /api/info response did not report version $UPSTREAM_VERSION and persistentPty=true"
fi

run_check "opencode models (bundled catalog via server)" "/" "$OPENCODE_BIN" models

# Create a real terminal through the persistent PTY daemon, read its screen back and remove it.
PTY_SESSION="ses_devicetest"
SHELL_BIN="/system/bin/sh"
[ -x "$SHELL_BIN" ] || SHELL_BIN="$REAL_PREFIX/bin/sh"
pty_payload=$(printf '{"title":"device-test","command":"%s","args":["-c","echo DEVICE_TEST_PTY_OK; sleep 15"],"cwd":"%s","env":{"PATH":"/system/bin:/system/xbin:%s/bin","HOME":"%s","TERM":"xterm-256color"},"size":{"cols":80,"rows":24}}' "$SHELL_BIN" "$WORK_CWD" "$REAL_PREFIX" "$HOME")
log "  \$ opencode api post /api/experimental/session/$PTY_SESSION/terminal"
pty_create=$("$OPENCODE_BIN" api post "/api/experimental/session/$PTY_SESSION/terminal" --data "$pty_payload" 2>&1)
pty_create_rc=$?
[ -n "$pty_create" ] && show_output "$pty_create"
PTY_ID=$(printf '%s\n' "$pty_create" | sed -n 's/.*"id"[[:space:]]*:[[:space:]]*"\(pty[^"]*\)".*/\1/p' | head -n 1)
if [ "$pty_create_rc" -eq 0 ] && [ -n "$PTY_ID" ]; then
  pass "persistent PTY daemon created a terminal ($PTY_ID)"
  pty_ok=0
  snap=""
  for _ in 1 2 3 4 5 6 7 8 9 10; do
    snap=$("$OPENCODE_BIN" api get "/api/experimental/persistent-pty/$PTY_ID/snapshot" 2>&1) || snap=""
    if printf '%s' "$snap" | grep -qF "DEVICE_TEST_PTY_OK"; then
      pty_ok=1
      break
    fi
    sleep 0.5 2>/dev/null || true
  done
  if [ "$pty_ok" -eq 1 ]; then
    pass "persistent PTY executed a shell command and its screen output was readable"
  else
    fail "persistent PTY screen did not contain DEVICE_TEST_PTY_OK"
    show_output "$snap"
  fi
  run_check "persistent PTY remove" "" "$OPENCODE_BIN" api delete "/api/experimental/persistent-pty/$PTY_ID"
  run_check "persistent PTY daemon shutdown" "" "$OPENCODE_BIN" api post "/api/experimental/persistent-pty/shutdown"
else
  fail "persistent PTY terminal creation failed (exit $pty_create_rc, id='$PTY_ID')"
fi

# --- update + rollback through the real binary (exercises verified backup and restore) --------------------------
section "Update and rollback with the real binary"
avail_kb=$(df -Pk "$TARGET_PREFIX" 2>/dev/null | awk 'NR==2 { print $(NF-2) }')
case "$avail_kb" in
  ''|*[!0-9]*)
    log "SKIP: could not determine free space for an update+rollback test"
    ;;
  *)
    if [ "$avail_kb" -lt 900000 ]; then
      log "SKIP: need ~900000 KiB free for update+rollback test (have $avail_kb KiB)"
    else
      run_check "opencode-termux update --force (real binary install)" "Installed opencode-termux $VERSION" \
        env OPENCODE_TERMUX_VERSION="$VERSION" OPENCODE_TERMUX_BASE_URL="$MIRROR_URL" "$MANAGER_BIN" update --force
      run_check "opencode-termux rollback (verified backup restore)" "Rolled back to opencode-termux $VERSION" "$MANAGER_BIN" rollback
    fi
    ;;
esac

# --- TUI startup smoke test ------------------------------------------------------------------------------------
section "TUI startup smoke test"
if [ "$SKIP_TUI" = "1" ]; then
  log "SKIP: --skip-tui"
elif have script && have timeout; then
  TUI_LOG="$WORK/tui.log"
  TUI_RC_FILE="$WORK/tui.rc"
  rm -f "$TUI_RC_FILE"
  TERM="${TERM:-xterm-256color}" script -q -c "timeout -k 3 15 '$OPENCODE_BIN'; echo \$? > '$TUI_RC_FILE'" /dev/null > "$TUI_LOG" 2>&1
  tui_rc=$(cat "$TUI_RC_FILE" 2>/dev/null || echo unknown)
  tui_bytes=$(wc -c < "$TUI_LOG" 2>/dev/null | tr -d ' ')
  if grep -Eiq 'Unsupported OpenTUI|not found|shared librar|Segmentation fault|Aborted|panic|Uncaught|Cannot find module|Error while loading' "$TUI_LOG"; then
    fail "TUI output contains a crash/loader error"
    show_output "$(grep -Ei 'Unsupported OpenTUI|not found|shared librar|Segmentation fault|Aborted|panic|Uncaught|Cannot find module|Error while loading' "$TUI_LOG" | head -n 5)"
  elif [ "$tui_rc" = "124" ] || [ "$tui_rc" = "137" ]; then
    pass "TUI stayed alive for 15 s under a PTY and rendered ${tui_bytes} bytes"
  else
    fail "TUI exited before the 15 s timeout (rc=$tui_rc, bytes=$tui_bytes)"
    show_output "$(tr -cd '\11\12\40-\176' < "$TUI_LOG" | tail -c 600)"
  fi
  log "  TUI output signature: $(tr -cd '\11\12\40-\176' < "$TUI_LOG" | tail -c 220 | tr '\n' ' ')"
else
  log "SKIP: PTY capture needs 'script' (pkg install util-linux) and 'timeout' (pkg install coreutils)"
  log "  Manual check: run '$OPENCODE_BIN' in Termux, confirm the TUI renders, then press Ctrl+C twice."
fi

# --- stop any background service this test started -------------------------------------------------------------
if [ "$STOP_SERVICE_ON_EXIT" = "1" ]; then
  section "Stop background service"
  run_check "opencode service stop" "" "$OPENCODE_BIN" service stop
  STOP_SERVICE_ON_EXIT=0
fi

# --- log summary -----------------------------------------------------------------------------------------------
section "Application log"
LOG_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/opencode/log"
if [ -f "$LOG_DIR/opencode.log" ]; then
  log "log file: $LOG_DIR/opencode.log ($(wc -l < "$LOG_DIR/opencode.log" | tr -d ' ') lines)"
  show_output "$(tail -n 12 "$LOG_DIR/opencode.log" | tr -cd '\11\12\40-\176')"
else
  log "no application log yet at $LOG_DIR/opencode.log"
fi

section "Summary"
log "passed=$PASSED failed=$FAILED"
log "version=$VERSION arch=$ARCH mode=$MODE"
if [ "$MODE" = "isolated" ]; then
  log "try it manually: $OPENCODE_BIN"
  log "cleanup isolated install later: sh '$KIT_DIR/device-test.sh' --cleanup"
fi
log "report: $REPORT"
if [ "$FAILED" -eq 0 ]; then
  log "RESULT: ALL CHECKS PASSED"
  exit 0
fi
log "RESULT: $FAILED CHECK(S) FAILED"
exit 1
