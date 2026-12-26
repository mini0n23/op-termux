#!/usr/bin/env python3
"""Minimal `unzip -oq <archive> -d <dir>` shim for Windows build hosts without Info-ZIP unzip."""
import sys
import zipfile
from pathlib import Path

args = [a for a in sys.argv[1:] if not a.startswith("-")]
archive, dest = args[0], Path(args[1] if len(args) > 1 else ".")
dest.mkdir(parents=True, exist_ok=True)
with zipfile.ZipFile(archive) as zf:
    zf.extractall(dest)
    for info in zf.infolist():
        mode = (info.external_attr >> 16) & 0o777
        if mode and not info.is_dir():
            try:
                (dest / info.filename).chmod(mode)
            except OSError:
                pass
