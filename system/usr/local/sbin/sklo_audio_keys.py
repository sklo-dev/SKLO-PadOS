# SPDX-License-Identifier: GPL-2.0-or-later
"""Root publishes bounded key events; it never contacts a user-owned socket."""
from collections import deque
import json
import os
from pathlib import Path
import stat
import tempfile
import time

DIRECTORY = Path('/run/sklo-audio-keys')


class VolumeEvents:
    def __init__(self, directory=DIRECTORY, clock=lambda: time.clock_gettime_ns(time.CLOCK_BOOTTIME), owner=0):
        self.directory, self.clock, self.owner = Path(directory), clock, owner
        self.events = deque(maxlen=64)

    def publish(self, direction):
        if direction not in ('up','down'):
            raise ValueError('invalid volume key')
        info = self.directory.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != self.owner or stat.S_IMODE(info.st_mode) != 0o755:
            raise OSError('unsafe key directory')
        seq = self.clock()
        if self.events and seq <= self.events[-1]['seq']:
            raise ValueError('non-increasing clock')
        event = dict(seq=seq, op=direction)
        pending = [*self.events, event][-self.events.maxlen:]
        fd, tmp = tempfile.mkstemp(prefix='.events-', dir=self.directory)
        try:
            with os.fdopen(fd, 'w', encoding='ascii') as stream:
                os.fchmod(stream.fileno(), 0o644)
                json.dump(pending, stream, separators=(',',':'))
            os.replace(tmp, self.directory/'events.json')
            tmp = None
            self.events.append(event)
        finally:
            if tmp is not None:
                os.unlink(tmp)
