#!/usr/bin/env python3
"""Offline tests for the upstream-release watcher's update logic (no network, no lockfile changes).

Simulates a compatible new upstream release (lock bump + release version) and an incompatible one (must refuse to
update and leave the lock untouched).
"""

from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import check_upstream  # noqa: E402
from common import load_lock  # noqa: E402

FAKE_COMMIT = "1" * 40


def fake_http_get(raw: dict[str, str]):
    def get(url: str) -> bytes:
        prefix = "https://raw.githubusercontent.com/anomalyco/opencode/"
        if url.startswith(prefix):
            path = url[len(prefix) :].split("/", 1)[1]
            if path in raw:
                return raw[path].encode()
        raise AssertionError(f"unexpected URL in test: {url}")

    return get


def compatible_raw(lock: dict) -> dict[str, str]:
    return {
        "package.json": json.dumps(
            {
                "packageManager": f"bun@{lock['bun']['version']}",
                "workspaces": {"catalog": {"@opentui/core": lock["opentui"]["version"]}},
            }
        ),
        "packages/cli/package.json": json.dumps({"dependencies": {"@opencode/pty": lock["opencode_pty"]["version"]}}),
        "packages/core/package.json": json.dumps({"dependencies": {"bun-pty": lock["bun_pty"]["version"]}}),
        "packages/process-daemon/Cargo.toml": f'[package]\nname = "opencode-pty"\nversion = "{lock["opencode_pty"]["version"]}"\n',
        "packages/process-daemon/ghostty-revision": lock["ghostty"]["commit"] + "\n",
    }


def run_update(lock: dict, raw: dict[str, str]) -> tuple[int, dict, str]:
    with tempfile.TemporaryDirectory() as tmp:
        lock_path = Path(tmp) / "upstream.lock.json"
        lock_path.write_text(json.dumps(lock), encoding="utf-8")
        buffer = io.StringIO()
        with mock.patch.object(check_upstream, "LOCK_PATH", lock_path), \
             mock.patch.object(check_upstream, "load_lock", lambda: copy.deepcopy(lock)), \
             mock.patch.object(check_upstream, "latest_release", lambda: {"tag_name": "v2.6.8"}), \
             mock.patch.object(check_upstream, "tag_commit", lambda tag: FAKE_COMMIT), \
             mock.patch.object(check_upstream, "http_get", fake_http_get(raw)), \
             mock.patch.object(sys, "argv", ["check_upstream.py", "--update"]), \
             redirect_stdout(buffer):
            code = check_upstream.main()
        written = json.loads(lock_path.read_text(encoding="utf-8"))
        return code, written, buffer.getvalue()


def main() -> int:
    lock = load_lock()
    assert check_upstream.compatibility(lock, lock["upstream"]["commit"]) == [], "current pins should be compatible"

    code, written, out = run_update(lock, compatible_raw(lock))
    assert code == 0, (code, out)
    assert written["upstream"] == {"repo": "anomalyco/opencode", "tag": "v2.6.8", "version": "2.6.8", "commit": FAKE_COMMIT}
    assert written["release"]["version"] == "2.6.8-termux.1"
    assert "changed=true" in out and "update_available=true" in out
    print("compatible upstream bump OK")

    incompatible = compatible_raw(lock)
    incompatible["package.json"] = json.dumps(
        {
            "packageManager": f"bun@{lock['bun']['version']}",
            "workspaces": {"catalog": {"@opentui/core": "0.9.99"}},
        }
    )
    code, written, out = run_update(lock, incompatible)
    assert code == 4, (code, out)
    assert written == lock, "incompatible upstream release must leave the lock untouched"
    assert "changed=false" in out
    print("incompatible upstream release correctly rejected")

    incompatible = compatible_raw(lock)
    incompatible["packages/cli/package.json"] = json.dumps({"dependencies": {"@opencode/pty": "9.9.9"}})
    code, written, out = run_update(lock, incompatible)
    assert code == 4 and written == lock
    print("changed @opencode/pty pin correctly rejected")

    print("ALL UPSTREAM WATCH TESTS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
