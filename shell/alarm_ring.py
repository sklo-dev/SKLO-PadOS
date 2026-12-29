# SPDX-License-Identifier: GPL-2.0-or-later
"""Alarm-only playback and bounded ringing state; no Qt or system volume changes."""
import fcntl
import math
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import tempfile
import wave
from audio_backend import RUNTIME

DEFAULT_MELODY = "alarm-clock-elapsed"
MELODIES = {"alarm-clock-elapsed": "Будильник", "bell": "Дзвін",
            "complete": "Завершення", "message": "Повідомлення",
            "dialog-information": "Сигнал", "phone-incoming-call": "Виклик"}
SNOOZE_MINUTES = (5, 9, 10, 15)
THEME = Path("/usr/share/sounds/freedesktop/stereo")
KEY_LOCK = "alarm-keys.lock"
RING_SECONDS = 600


def melody_path(name, theme=THEME):
    if name not in MELODIES:
        return None
    for ext in (".oga", ".ogg", ".wav"):
        p = theme / (name+ext)
        if p.is_file():
            return p
    return None


def melody_choices(theme=THEME):
    return [dict(id=name, label=label) for name,label in MELODIES.items()
            if melody_path(name,theme) is not None] + [dict(id="beep", label="Запасний сигнал")]


def ramp(elapsed, maximum):
    return maximum/100 * (.2+.8*min(1,max(0,elapsed)/30))


def write_beep(path, gain):
    """Short original alternating tone, with envelopes to avoid clicks."""
    rate=8000
    data=bytearray()
    for i in range(rate*2):
        t=i/rate
        phase=t%0.5
        envelope=max(0,min(1,phase/.015,(.32-phase)/.015))
        hz=880 if int(t*2)%2==0 else 660
        data.extend(struct.pack("<h",int(16000*gain*envelope*math.sin(2*math.pi*hz*t))))
    with wave.open(str(path),"wb") as stream:
        stream.setparams((1,2,rate,0,"NONE","not compressed"))
        stream.writeframes(data)


def key_fd(runtime=RUNTIME, create=False):
    flags=os.O_RDWR|os.O_NOFOLLOW|os.O_CLOEXEC|os.O_NONBLOCK
    if create:
        flags|=os.O_CREAT
    fd=os.open(Path(runtime)/KEY_LOCK,flags,0o600)
    try:
        s=os.fstat(fd)
        if (not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid()
                or stat.S_IMODE(s.st_mode)!=0o600 or s.st_nlink!=1):
            raise OSError("unsafe alarm lock")
        return fd
    except BaseException:
        os.close(fd)
        raise


def keys_captured(runtime=RUNTIME):
    """A stale file is harmless; only the live exclusive lock captures keys."""
    try:
        fd=key_fd(runtime)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True
    finally:
        os.close(fd)


class RingQueue:
    def __init__(self, clock):
        self.clock=clock
        self.queue=[]
        self.muted=False

    @property
    def current(self):
        return self.queue[0][0] if self.queue else None

    @property
    def started(self):
        return self.queue[0][1] if self.queue else 0

    def add(self, rows, *, started=None):
        known={r.get("occurrence",r["id"]) for r,_ in self.queue}
        for row in rows:
            key=row.get("occurrence",row["id"])
            if key not in known:
                self.queue.append((dict(row),self.clock() if started is None else started))
                known.add(key)

    def dismiss(self):
        if self.queue:
            row,_=self.queue.pop(0)
            self.muted=False
            return row
        return None

    def expire(self):
        now=self.clock()
        old=self.current
        missed=[row for row,start in self.queue if now-start>=RING_SECONDS]
        self.queue=[(row,start) for row,start in self.queue if now-start<RING_SECONDS]
        if self.current is not old:
            self.muted=False
        return missed


class AlarmSound:
    """One direct child at a time; stream gain only. Driven by a visible-ring timer."""
    def __init__(self, clock, *, theme=THEME, which=shutil.which, popen=subprocess.Popen):
        self.clock,self.theme,self.which,self.popen=clock,theme,which,popen
        self.child=None
        self.temp=None
        self.mode=""
        self.melody=DEFAULT_MELODY
        self.maximum=80
        self.started=self.next_at=self.launched=0
        self.index=0
        self.error=""
        self.muted=False
        self.candidates=[]

    def begin(self, name, maximum, *, preview=False, started=None):
        self.stop()
        self.mode="preview" if preview else "ring"
        self.melody,self.maximum=name,maximum
        self.started=self.clock() if started is None else started
        self.next_at=self.clock()
        self.muted=False
        self.error=""
        files=[]
        if name!="beep":
            for ident in (name,DEFAULT_MELODY,"complete","bell"):
                path=melody_path(ident,self.theme)
                if path is not None and path not in files:
                    files.append(path)
        # Native PipeWire or Pulse first; ALSA fallback uses generated PCM.
        self.candidates=[(player,path) for path in [*files,None]
                         for name in ("pw-play","paplay","aplay")
                         if (player:=self.which(name)) and
                         (name!="aplay" or path is None)]
        self.index=0
        self.tick()

    def _kill(self):
        if self.child is not None and self.child.poll() is None:
            try:self.child.kill()
            except OSError:pass

    def stop(self):
        self.mode=""
        self._kill()
        if self.child is not None:
            try:self.child.wait(timeout=.2)
            except subprocess.TimeoutExpired:return
            self.child=None
        if self.temp is not None:
            self.temp.cleanup()
            self.temp=None

    def silence(self):
        self.muted=True
        self._kill()

    def tick(self):
        now=self.clock()
        if (self.mode=="ring" and now-self.started>=RING_SECONDS) or (self.mode=="preview" and now-self.started>=5):
            self.stop()
            return
        if self.child is not None:
            code=self.child.poll()
            if code is None:
                if not self.mode or self.muted or now-self.launched>=15 or (
                        self.mode=="preview" and now-self.started>=5):
                    self._kill()
                return
            self.child=None
            if not self.mode:
                if self.temp is not None:self.temp.cleanup();self.temp=None
                return
            if self.muted:return
            if code==0:
                self.error=""
                if self.mode=="preview":
                    self.stop()
                    return
                self.next_at=now+.15
            else:
                self.index+=1
                self.next_at=now+.3
        if not self.mode or self.muted:return
        if self.mode=="preview" and now-self.started>=5:
            self.stop()
            return
        if self.mode=="ring" and now-self.started>=RING_SECONDS:
            self.stop()
            return
        if now<self.next_at:return
        if not self.candidates:
            self.error="Звуковий програвач недоступний"
            self.next_at=now+3
            return
        if self.index>=len(self.candidates):
            self.error="Не вдалося відтворити сигнал"
            self.index=0
            self.next_at=now+3
            return
        player,path=self.candidates[self.index]
        gain=self.maximum/100 if self.mode=="preview" else ramp(now-self.started,self.maximum)
        kind=Path(player).name
        try:
            if path is None:
                if self.temp is None:self.temp=tempfile.TemporaryDirectory(prefix="sklo-alarm-")
                path=Path(self.temp.name)/"beep.wav"
                write_beep(path,gain if kind=="aplay" else 1)
            if kind=="pw-play":
                args=[player,"--volume="+str(gain),str(path)]
            elif kind=="paplay":
                args=[player,"--volume="+str(round(65536*gain)),str(path)]
            else:
                # ALSA fallback always uses the scaled generated PCM.
                args=[player,"-q",str(path)]
            self.child=self.popen(args,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL,close_fds=True)
            self.launched=now
        except (OSError,ValueError):
            self.index+=1
            self.next_at=now+.3
