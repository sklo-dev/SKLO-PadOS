# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded MRU of configured app IDs; never stores commands or window titles."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

from user_dock import unique_pairs
from builtin_programs import migrate_app_ids

LIMIT = 64
MAX_BYTES = 32768


class RecentApps:
    """Load once; subsequent mutations are serialized on the launch worker."""
    def __init__(self, app_ids, path=None, log=lambda msg: print(msg, file=sys.stderr)):
        self.allowed = frozenset(app_ids)
        self.path = Path(path) if path is not None else Path.home()/".config/sklo-shell/recent.json"
        self.log = log
        self.dirty = False
        self.ids = self.load()
        self.changed = lambda ids: None

    def directory(self):
        info = self.path.parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("unsafe directory")

    def load(self):
        try:
            self.directory()
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                    raise ValueError("unsafe file")
                data = stream.read(MAX_BYTES+1)
            if len(data) > MAX_BYTES:
                raise ValueError("too large")
            obj = json.loads(data, object_pairs_hook=unique_pairs)
            if (type(obj) is not dict or set(obj) != {"recent"} or type(obj["recent"]) is not list
                    or len(obj["recent"]) > LIMIT or any(type(i) is not str for i in obj["recent"])
                    or len(set(obj["recent"])) != len(obj["recent"])):
                raise ValueError("bad history")
            ids = migrate_app_ids(obj["recent"],self.allowed)
            # 055: a retired vault tile disappears in memory without a migration write.
            # Ordinary removed applications keep the existing pruning behaviour.
            self.dirty = ids != [i for i in obj["recent"] if i != "sklo-vault" or i in self.allowed]
            return ids
        except FileNotFoundError:
            return []
        except (OSError, ValueError, UnicodeError, RecursionError):
            self.log("Dock: recent.json недійсний; історія порожня")
            return []

    def save(self):
        temporary = None
        try:
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            self.directory()
            try:
                info = self.path.lstat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
                    raise ValueError("unsafe file")
            except FileNotFoundError:
                pass
            data = (json.dumps({"recent": self.ids}, ensure_ascii=False)+"\n").encode()
            if len(data) > MAX_BYTES:
                raise ValueError("too large")
            fd, temporary = tempfile.mkstemp(prefix=".recent-", dir=self.path.parent)
            with os.fdopen(fd, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            temporary = None
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        except (OSError, ValueError):
            self.log("Dock: не вдалося зберегти recent.json")
            return False
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    self.log("Dock: не вдалося прибрати тимчасовий файл")
        return True

    def _replace(self, ids):
        if ids == self.ids:
            return False
        self.ids = ids
        self.dirty = True
        self.flush()
        self.changed(list(ids))
        return True

    def flush(self):
        if self.dirty and self.save():
            self.dirty = False

    def note(self, app_id):
        return self.note_many([app_id])

    def note_many(self, ids):
        """Input ordered newest first; one atomic write for the whole batch."""
        front = list(dict.fromkeys(i for i in ids if i in self.allowed))
        return self._replace((front+[i for i in self.ids if i not in front])[:LIMIT])

    def remove(self, app_id):
        return self._replace([i for i in self.ids if i != app_id])
