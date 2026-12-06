# SPDX-License-Identifier: GPL-2.0-or-later
"""Linux rfkill event ABI and the shell's persistent airplane-mode snapshot."""
import json
import os
from pathlib import Path
import stat
import struct
import tempfile

EVENT=struct.Struct("=IBBBB")
CHANGE=2
TYPES={"wlan":1,"bluetooth":2}
MAX_STATE_BYTES=16384


class RadioError(Exception):
    pass


class RfkillModel:
    def __init__(self,root=Path("/"),writer=None,*,state_path=None):
        self.root=Path(root)
        self.writer=writer or self._write
        self.state_path=Path(state_path) if state_path is not None else Path.home()/".config/sklo-shell/airplane.json"

    def _state_directory(self,create=False):
        directory=self.state_path.parent
        if create:
            directory.mkdir(parents=True,mode=0o700,exist_ok=True)
        info=directory.lstat()
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid()
                or stat.S_IMODE(info.st_mode)!=0o700):
            raise ValueError("unsafe state directory")

    def _load(self):
        try:
            self._state_directory()
            fd=os.open(self.state_path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
            with os.fdopen(fd,"rb") as stream:
                info=os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid()
                        or stat.S_IMODE(info.st_mode)!=0o600):
                    raise ValueError("unsafe state file")
                data=stream.read(MAX_STATE_BYTES+1)
            if len(data)>MAX_STATE_BYTES:
                raise ValueError("state too large")
            rows=json.loads(data)
            if type(rows) is not list:
                raise ValueError("invalid state")
            saved={}
            for idx,kind,soft in rows:
                if (type(idx) is not int or not 0<=idx<=0xffffffff or idx in saved
                        or type(kind) is not str or kind not in TYPES
                        or type(soft) is not int or soft not in (0,1)):
                    raise ValueError("invalid rfkill state")
                saved[idx]=(kind,soft)
            return saved
        except FileNotFoundError:
            return None
        except (OSError,ValueError,TypeError,RecursionError):
            raise RadioError("Збережений стан авіарежиму недоступний") from None

    def _sync_directory(self):
        fd=os.open(self.state_path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _save(self,saved):
        temporary=None
        try:
            if saved is None:
                self.state_path.unlink()
            else:
                self._state_directory(create=True)
                payload=json.dumps([[idx,kind,soft] for idx,(kind,soft) in saved.items()])+"\n"
                if len(payload)>MAX_STATE_BYTES:
                    raise ValueError("state too large")
                fd,temporary=tempfile.mkstemp(prefix=".airplane-",dir=self.state_path.parent)
                with os.fdopen(fd,"w",encoding="utf-8") as stream:
                    os.fchmod(stream.fileno(),0o600)
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary,self.state_path)
                temporary=None
            self._sync_directory()
        except (OSError,ValueError):
            raise RadioError("Не вдалося зберегти стан авіарежиму") from None
        finally:
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def _write(self,event):
        try:
            fd=os.open(self.root/"dev/rfkill",os.O_WRONLY|os.O_NONBLOCK|os.O_CLOEXEC)
            try:
                if os.write(fd,event)!=EVENT.size:
                    raise RadioError("Неповний запис rfkill")
            finally:
                os.close(fd)
        except OSError:
            raise RadioError("Не вдалося змінити стан радіомодуля") from None

    def read(self):
        rows={}
        for path in sorted((self.root/"sys/class/rfkill").glob("rfkill*")):
            suffix=path.name.removeprefix("rfkill")
            if not suffix.isdecimal():
                continue
            try:
                kind,soft,hard=((path/key).read_text().strip() for key in ("type","soft","hard"))
                if soft not in ("0","1") or hard not in ("0","1") or not kind:
                    raise ValueError
                rows[int(suffix)]=(kind,int(soft),int(hard))
            except FileNotFoundError:
                if not path.exists():
                    continue
                raise RadioError("Стан радіомодулів недоступний") from None
            except (OSError,ValueError):
                raise RadioError("Стан радіомодулів недоступний") from None
        return rows

    def snapshot(self):
        rows=self.read()
        active=self._load() is not None
        result={"airplane":active,"airplaneAvailable":active or any(r[0] in TYPES for r in rows.values())}
        for name,kind in (("wifi","wlan"),("bluetooth","bluetooth")):
            group=[r for r in rows.values() if r[0]==kind]
            result[name]=bool(group) and any(not s and not h for _,s,h in group)
            result[name+"Available"]=bool(group)
            result[name+"Hard"]=bool(group) and all(h for _,s,h in group)
        return result

    def _change(self,idx,kind,soft):
        self.writer(EVENT.pack(idx,TYPES[kind],CHANGE,soft,0))

    def set_radio(self,kind,enabled):
        if kind not in TYPES:
            raise RadioError("Невідомий радіомодуль")
        indices=[idx for idx,row in self.read().items() if row[0]==kind]
        if not indices:
            raise RadioError("Радіомодуль відсутній")
        for idx in indices:
            self._change(idx,kind,int(not enabled))

    def airplane(self,enabled):
        saved=self._load()
        if enabled==(saved is not None):
            return
        rows=self.read()
        if enabled:
            saved={idx:(kind,soft) for idx,(kind,soft,_) in rows.items() if kind in TYPES}
            if not saved:
                raise RadioError("Радіомодулі недоступні")
            # Persist before changing radios so a partial operation is recoverable.
            self._save(saved)
            for idx,(kind,soft) in saved.items():
                if not soft:
                    self._change(idx,kind,1)
        else:
            for idx,(kind,soft) in saved.items():
                if idx in rows and rows[idx][0]==kind and rows[idx][1]!=soft:
                    self._change(idx,kind,soft)
            self._save(None)
