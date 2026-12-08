# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded file formats, user preferences and latest-event power protocol."""
import json
import os
from pathlib import Path
import stat
import re
import tempfile
from user_dock import unique_pairs

DEFAULT_ICONS=dict(volume=True,bluetooth=True,wifi=True,percent=True)
DEFAULT_GESTURES=dict(tap2=True,swipe3_left=False,swipe3_right=False,swipe4_up=False)
EVENTS=frozenset(("open","up","down","confirm","close"))


def read_regular(path,limit,uid=None,mode=None):
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
    with os.fdopen(fd,"rb") as f:
        info=os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or (uid is not None and info.st_uid!=uid) or (
                mode is not None and stat.S_IMODE(info.st_mode)!=mode):
            raise ValueError("unsafe file")
        data=f.read(limit+1)
    if len(data)>limit:raise ValueError("large file")
    return data


def volume_level(root=Path("/")):
    try:
        data=read_regular(Path(root)/"var/lib/sklo/volume",32)
        if not re.fullmatch(rb"(?:[0-9]|1[0-6])",data.strip()):return -1
        value=int(data.strip())
        return value if 0<=value<=16 else -1
    except (OSError,ValueError):return -1


def power_event(root=Path("/")):
    try:
        data=read_regular(Path(root)/"run/sklo-powerkey/power-menu",256,
                          0 if Path(root)==Path("/") else None,0o644 if Path(root)==Path("/") else None)
        body = data.removesuffix(b"\n")
        if b"\n" in body or b"\r" in body:
            return None
        obj=json.loads(body,object_pairs_hook=unique_pairs)
        if (type(obj) is dict and obj.keys()=={"seq","event"} and type(obj["seq"]) is int
                and 0<=obj["seq"]<=2**53-1 and type(obj["event"]) is str and obj["event"] in EVENTS):
            return obj
    except (OSError,ValueError,RecursionError):pass
    return None


class PowerMenuState:
    """No action on startup, duplicate/stale events or orphan confirm."""
    def __init__(self):
        self.initialized=False
        self.seq=-1
        self.opened=False
        self.selected=2
    def accept(self,event):
        if not self.initialized:
            self.initialized=True
            if event is not None:self.seq=event["seq"]
            return None
        if event is None or event["seq"]<=self.seq:return None
        self.seq=event["seq"]
        kind=event["event"]
        if kind=="open":
            self.opened=True;self.selected=2
        elif kind=="close":self.opened=False
        elif self.opened:
            if kind in ("up","down"):
                self.selected=(self.selected+(-1 if kind=="up" else 1))%3
            elif kind=="confirm":
                action = ("poweroff","reboot","cancel")[self.selected]
                if action == "cancel":
                    self.opened = False
                return action
        return None


class IconPreferences:
    defaults=DEFAULT_ICONS
    filename="status.json"
    prefix=".status-"
    def __init__(self,path=None):
        self.path=Path(path) if path is not None else Path.home()/".config/sklo-shell"/self.filename
    def directory(self):
        info=self.path.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
            raise ValueError("unsafe directory")
    def ensure_directory(self):
        self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.directory()
    def load(self):
        try:
            self.directory()
            obj=json.loads(read_regular(self.path,4096,os.getuid(),0o600),object_pairs_hook=unique_pairs)
            if type(obj) is dict and obj.keys()==self.defaults.keys() and all(type(v) is bool for v in obj.values()):
                return obj
        except (OSError,ValueError,RecursionError):pass
        return dict(self.defaults)
    def save(self,obj):
        if type(obj) is not dict or obj.keys()!=self.defaults.keys() or not all(type(v) is bool for v in obj.values()):
            raise ValueError("invalid preferences")
        self.ensure_directory()
        try:
            info=self.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():
                raise ValueError("unsafe target")
        except FileNotFoundError:pass
        fd,tmp=tempfile.mkstemp(prefix=self.prefix,dir=self.path.parent)
        try:
            with os.fdopen(fd,"w",encoding="ascii") as f:
                os.fchmod(f.fileno(),0o600)
                json.dump(obj,f,separators=(",",":"));f.write("\n")
                f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
            tmp=None
            fd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass


class GesturePreferences(IconPreferences):
    defaults=DEFAULT_GESTURES
    filename="gestures.json"
    prefix=".gestures-"


def bluetooth_state(rfkill,objects):
    adapters=[v["org.bluez.Adapter1"] for v in objects.values() if "org.bluez.Adapter1" in v]
    if not adapters:return "absent"
    if rfkill=="on" and any(v.get("Powered") is True for v in adapters):return "on"
    return "off" if rfkill in ("on","off","absent") else "unknown"
