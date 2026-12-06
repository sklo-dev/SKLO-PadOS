# SPDX-License-Identifier: GPL-2.0-or-later
"""Linux rfkill event ABI; no external commands."""
import os
from pathlib import Path
import struct
EVENT=struct.Struct("=IBBBB")
ALL,CHANGE,CHANGE_ALL=0,2,3
TYPES={"wlan":1,"bluetooth":2}
class RadioError(Exception):
    pass
class RfkillModel:
    def __init__(self,root=Path("/"),writer=None):
        self.root=Path(root)
        self.writer=writer or self._write
        self.saved=None
    def _write(self,event):
        fd=os.open(self.root/"dev/rfkill",os.O_WRONLY|os.O_NONBLOCK|os.O_CLOEXEC)
        try:
            if os.write(fd,event)!=EVENT.size:
                raise RadioError("Неповний запис rfkill")
        finally:
            os.close(fd)
    def read(self):
        rows={}
        for path in sorted((self.root/"sys/class/rfkill").glob("rfkill*")):
            suffix=path.name.removeprefix("rfkill")
            if not suffix.isdecimal():continue
            try:
                kind,soft,hard=((path/key).read_text().strip() for key in ("type","soft","hard"))
                if soft not in ("0","1") or hard not in ("0","1") or not kind:raise ValueError
                rows[int(suffix)]=(kind,int(soft),int(hard))
            except (OSError,ValueError):
                raise RadioError("Стан радіомодулів недоступний") from None
        return rows
    def snapshot(self):
        rows=self.read()
        result={"airplane":self.saved is not None,"airplaneAvailable":bool(rows)}
        for name,kind in (("wifi","wlan"),("bluetooth","bluetooth")):
            group=[r for r in rows.values() if r[0]==kind]
            result[name]=bool(group) and any(not s and not h for _,s,h in group)
            result[name+"Available"]=bool(group)
            result[name+"Hard"]=bool(group) and all(h for _,s,h in group)
        return result
    def set_radio(self,kind,enabled):
        if kind not in TYPES:raise RadioError("Невідомий радіомодуль")
        if not any(row[0]==kind for row in self.read().values()):
            raise RadioError("Радіомодуль відсутній")
        self.writer(EVENT.pack(0,TYPES[kind],CHANGE_ALL,int(not enabled),0))
    def airplane(self,enabled):
        if enabled:
            if self.saved is not None:return
            rows=self.read()
            if not rows:raise RadioError("Радіомодулі недоступні")
            self.writer(EVENT.pack(0,ALL,CHANGE_ALL,1,0))
            self.saved={idx:(kind,soft) for idx,(kind,soft,_) in rows.items()}
        elif self.saved is not None:
            rows=self.read()
            for idx,(kind,soft) in self.saved.items():
                if idx in rows and rows[idx][0]==kind:
                    self.writer(EVENT.pack(idx,ALL,CHANGE,soft,0))
            self.saved=None
