# SPDX-License-Identifier: GPL-2.0-or-later
"""Only user Dock pin order; never accept executable commands from this layer."""
import json
import os
import stat
import sys
import tempfile
from copy import deepcopy
from pathlib import Path
from builtin_programs import migrate_app_ids


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


class UserDock:
    def __init__(self, config, path=None, log=lambda msg: print(msg, file=sys.stderr), *, builtin_tiles=()):
        self.config = deepcopy(config)
        self.path = Path(path) if path is not None else Path.home()/".config/sklo-shell/user.json"
        self.log = log
        self.by_id = {a["app_id"]: a for a in config["apps"]}
        # Built-ins are trusted catalog entries, never executable commands.
        self.by_id.update({a["app_id"]: deepcopy(a) for a in builtin_tiles
                           if a["app_id"] not in self.by_id})
        self.defaults = [a["app_id"] for a in config["dock"]["apps"] if a["app_id"] in self.by_id]
        self.styles = {a["app_id"]: a for a in config["dock"]["apps"]}
        self.pins = self.load()

    def valid(self, ids):
        return (type(ids) is list and len(ids) <= 5 and
                all(type(i) is str and i in self.by_id for i in ids) and
                len(set(ids)) == len(ids))

    def directory(self):
        info = self.path.parent.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o700):
            raise ValueError("unsafe user directory")

    def load(self):
        try:
            self.directory()
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o600):
                    raise ValueError("unsafe file")
                data = stream.read(16385)
            if len(data) > 16384:
                raise ValueError("too large")
            obj = json.loads(data, object_pairs_hook=unique_pairs)
            if type(obj) is not dict or set(obj) != {"pinned"} or not (type(obj["pinned"]) is list
                    and all(type(i) is str for i in obj["pinned"])
                    and len(set(obj["pinned"])) == len(obj["pinned"])):
                raise ValueError("bad pins")
            if len(obj["pinned"])>5:
                raise ValueError("bad pins")
            ids = migrate_app_ids(obj["pinned"],self.by_id)
            if not self.valid(ids):
                raise ValueError("bad pins")
            return ids
        except FileNotFoundError:
            pass
        except (OSError, ValueError, UnicodeError, RecursionError):
            self.log("Dock: user.json недійсний; використано системний Dock")
        return list(self.defaults)

    def effective(self):
        config = deepcopy(self.config)
        config["dock"]["apps"] = [deepcopy(self.styles[i] if i in self.styles else self.by_id[i])
                                   for i in self.pins]
        return config

    def toggle(self, app_id):
        if app_id not in self.by_id:
            return False
        ids = [i for i in self.pins if i != app_id] if app_id in self.pins else self.pins+[app_id]
        if not self.valid(ids):
            self.log("Dock: не можна змінити закріплення; межа 5 або невідомий app_id")
            return False
        temporary = None
        try:
            # Do not chmod a pre-existing directory; refuse unsafe ownership/mode.
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            self.directory()
            try:
                info = self.path.lstat()
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
                    raise ValueError("unsafe file")
            except FileNotFoundError:
                pass
            fd, temporary = tempfile.mkstemp(prefix=".user-", dir=self.path.parent)
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump({"pinned": ids}, stream, ensure_ascii=False)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
            temporary = None
            self.pins = ids
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            return True
        except (OSError, ValueError):
            self.log("Dock: не вдалося зберегти user.json")
            return False
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    self.log("Dock: не вдалося прибрати тимчасовий файл")
