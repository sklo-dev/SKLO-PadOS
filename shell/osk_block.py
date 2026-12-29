# SPDX-License-Identifier: GPL-2.0-or-later
"""Publish modal OSK blocking as a lock released on process exit."""
import os
from runtime_lock import acquire_lock, session_path


class OskBlock:
    def __init__(self):
        self.path = session_path("sklo-osk-block")
        self.fd = None

    def set(self, blocked):
        if blocked and self.path is not None and self.fd is None:
            self.fd = acquire_lock(self.path)
        elif not blocked and self.fd is not None:
            os.close(self.fd)
            self.fd = None
