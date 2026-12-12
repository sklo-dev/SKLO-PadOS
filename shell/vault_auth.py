# SPDX-License-Identifier: GPL-2.0-or-later
"""Shared Vault/CalDAV gate. Reserve on the GUI; persist on the worker."""
import json
import math
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time

from files_backend import checked_dir

NAME = "vault-auth.json"
MAX_FAILURES = 11
MAX_DELAY = 300
ERROR = "Не вдалося зберегти обмеження спроб; розблокування недоступне"
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def boot_time():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


def delay(failures):
    return min(MAX_DELAY, 5 * 2**(failures-5)) if failures >= 5 else 0


def _directory(home, create):
    fd = os.open(home, DIR)
    try:
        checked_dir(fd, writable=True)
        for part in (".config", "sklo-shell"):
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
                else:
                    os.fsync(fd)
            child = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = child
            s = checked_dir(fd, writable=True)
            if part == "sklo-shell" and stat.S_IMODE(s.st_mode) != 0o700:
                raise ValueError("unsafe throttle directory")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read(fd):
    with os.fdopen(os.open(NAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                           dir_fd=fd), "rb") as stream:
        s = os.fstat(stream.fileno())
        if (not stat.S_ISREG(s.st_mode) or s.st_uid != os.getuid() or s.st_nlink != 1
                or stat.S_IMODE(s.st_mode) != 0o600 or s.st_size > 1024):
            raise ValueError("unsafe throttle file")
        data = stream.read(1025)
    if len(data)>1024:
        raise ValueError("oversized throttle file")
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result: raise ValueError("duplicate key")
            result[k]=v
        return result
    obj=json.loads(data,object_pairs_hook=unique)
    if type(obj) is not dict or set(obj)!={"boot","failures","deadline","remaining"}:
        raise ValueError("bad throttle fields")
    if (type(obj["boot"]) is not str or not re.fullmatch(r"[0-9a-f-]{36}",obj["boot"])
            or type(obj["failures"]) is not int or not 0<=obj["failures"]<=MAX_FAILURES
            or any(type(obj[k]) not in (int,float) or not math.isfinite(obj[k]) or obj[k]<0
                   for k in ("deadline","remaining"))
            or obj["remaining"]>delay(obj["failures"])):
        raise ValueError("bad throttle values")
    return obj


class UnlockThrottle:
    def __init__(self,home=None,*,clock=boot_time,boot=boot_id):
        # home=None is a pure in-memory test gate, never used in production.
        self.home=Path(home) if home is not None else None
        self.clock=clock
        self.boot=boot
        self._state=(0,0.)
        self.pending=None
        # Shared session evidence: never downgrade either lazy model to legacy
        # polling after either has observed a valid root generation.
        self.screen_generation_seen=False
        self._reserved=None
        self._recorded=None
        self.error=""
        self._ready=threading.Event()
        if self.home is None:
            self._ready.set()
        else:
            threading.Thread(target=self._load,name="vault-auth-load",daemon=True).start()

    @property
    def ready(self): return self._ready.is_set()
    @property
    def failures(self): return self._state[0]
    @property
    def retry_at(self): return self._state[1]

    def _save(self,state,now):
        if self.home is None:return
        fd=_directory(self.home,True)
        tmp=".vault-auth-"+secrets.token_hex(16)
        try:
            count,deadline=state
            obj=dict(boot=self._boot,failures=count,deadline=deadline,
                     remaining=max(0.,min(delay(count),deadline-now)))
            with os.fdopen(os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                                   0o600,dir_fd=fd),"wb") as stream:
                os.fchmod(stream.fileno(),0o600)
                stream.write((json.dumps(obj,allow_nan=False,separators=(",",":"))+"\n").encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            # Replace the directory entry, never open/chmod a foreign target.
            os.replace(tmp,NAME,src_dir_fd=fd,dst_dir_fd=fd)
            os.fsync(fd)
        finally:
            try:os.unlink(tmp,dir_fd=fd)
            except FileNotFoundError:pass
            finally:os.close(fd)

    def _load(self):
        try:
            self._boot=self.boot()
            if not isinstance(self._boot,str) or not re.fullmatch(r"[0-9a-f-]{36}",self._boot):
                raise ValueError("bad boot id")
            try: fd=_directory(self.home,False)
            except FileNotFoundError:return
            try:
                try:obj=_read(fd)
                except FileNotFoundError:return
                except (OSError,ValueError,TypeError,OverflowError,RecursionError):
                    obj=None
            finally:os.close(fd)
            now=self.clock()
            if obj is None:
                self._state=(MAX_FAILURES,now+MAX_DELAY)
                self._save(self._state,now)
            elif obj["boot"]==self._boot:
                # The elapsed time is only CLOCK_BOOTTIME, never wall clock.
                self._state=(obj["failures"],min(obj["deadline"],now+obj["remaining"]))
            else:
                self._state=(obj["failures"],now+obj["remaining"])
                self._save(self._state,now)
        except (OSError,ValueError,TypeError,OverflowError,RecursionError):
            self._state=(MAX_FAILURES,self.clock()+MAX_DELAY)
            self.error=ERROR
        finally:self._ready.set()

    def _write_failed(self,now):
        self._state=(MAX_FAILURES,now+MAX_DELAY)
        self.error=ERROR

    def begin(self,now):
        if not self.ready or self.pending is not None or now<self.retry_at:
            return None
        self.pending=object()
        return self.pending

    def reserve(self,token,now):
        """Worker: persist a pessimistic failed attempt before running KDF."""
        if token is None or token is not self.pending or now<self.retry_at:return False
        if self.error:
            # Recover on the worker, never allow a KDF until the conservative
            # state and the new pessimistic reservation are both durable.
            try:
                self._boot=self.boot()
                if not isinstance(self._boot,str) or not re.fullmatch(r"[0-9a-f-]{36}",self._boot):
                    raise ValueError("bad boot id")
                self._save(self._state,now)
            except (OSError,ValueError,TypeError,OverflowError,RecursionError):
                self._write_failed(now)
                return False
            self.error=""
        previous=self._state
        count=min(MAX_FAILURES,previous[0]+1)
        state=(count,now+delay(count)) if count>=5 else (count,0.)
        try:self._save(state,now)
        except (OSError,ValueError):
            self._write_failed(now)
            return False
        self._reserved=(token,previous)
        self._state=state
        return True

    def record(self,token,now,status):
        """Worker: persist result even if the GUI has been hidden or stopped."""
        if self._reserved is None or self._reserved[0] is not token:return not self.error
        previous=self._reserved[1]
        if status=="ok":state=(0,0.)
        elif status=="password":
            count=self.failures
            state=(count,now+delay(count)) if count>=5 else (count,0.)
        else:state=previous
        try:self._save(state,now)
        except (OSError,ValueError):
            self._write_failed(now)
            return False
        finally:self._reserved=None
        self._state=state
        self._recorded=token
        return True

    def finish(self,token,now,status):
        # GUI: release only. The in-memory gate retains the old pure API.
        if token is None or token is not self.pending:return
        if self.home is None and self._recorded is not token and self._reserved is None:
            if status=="password":
                count=min(MAX_FAILURES,self.failures+1)
                self._state=(count,now+delay(count)) if count>=5 else (count,0.)
            elif status=="ok":self._state=(0,0.)
        self.pending=None
        self._recorded=None
