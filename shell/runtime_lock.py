# SPDX-License-Identifier: GPL-2.0-or-later
"""Session-scoped locks shared with the hardware button scripts."""
import fcntl
import os
from pathlib import Path


def session_path(name):
    runtime = Path(os.environ.get("XDG_RUNTIME_DIR", ""))
    session = os.path.basename(os.environ.get("SWAYSOCK", ""))
    if not runtime.is_absolute() or not session:
        return None
    return runtime / f"{name}.{session}"


def acquire_lock(path):
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise
    return fd
