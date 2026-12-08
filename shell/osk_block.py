# SPDX-License-Identifier: GPL-2.0-or-later
"""Publish modal OSK blocking as a lock released on process exit."""
import fcntl
import os
from pathlib import Path


class OskBlock:
    def __init__(self):
        runtime = os.environ.get("XDG_RUNTIME_DIR")
        session = Path(os.environ.get("SWAYSOCK", "")).name
        self.path = Path(runtime) / f"sklo-osk-block.{session}" if runtime else None
        self.fd = None

    def set(self, blocked):
        if blocked and self.path is not None and self.fd is None:
            fd = os.open(self.path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                raise
            self.fd = fd
        elif not blocked and self.fd is not None:
            os.close(self.fd)
            self.fd = None
