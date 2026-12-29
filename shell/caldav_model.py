# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt adapter for a single serialized CalDAV/Vault worker."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import threading
import time
import math
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from builtin_programs import boottime
from caldav_client import CalDAVError
from caldav_service import Service, UnlockError
from vault_auth import UnlockThrottle, ERROR as AUTH_ERROR
from caldav_events import visible, mark_days
from vault_store import VaultError

LOCKED="Розблокуйте Паролі й ключі для синхронізації"


class CalDAVModel(QObject):
    changed=Signal()
    viewChanged=Signal()
    resetRequested=Signal()
    _done=Signal(object)

    def __init__(self,parent=None,*,home,zone,screen_on,service=None,clock=boottime,monotonic=time.monotonic,auth=None,screen_generation=lambda:None):
        super().__init__(parent)
        self.service=service if service is not None else Service(home)
        self._zone=zone
        self._screen_on=screen_on
        self._read_generation=screen_generation
        self._screen_gen=None
        self._generation_missing=False
        self._screen_ok=True
        self._clock=clock
        self._monotonic=monotonic
        self._offset=clock()-monotonic()
        self._worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="caldav")
        self._done.connect(self._finish,Qt.ConnectionType.QueuedConnection)
        self._job=None
        self._active=self._unlocked=self._closed=False
        self._generation=0
        self._cancel=threading.Event()
        self._cancel.set()
        self._last_attempt=float("-inf")
        self._last_use=clock()
        self._idle=5
        self._auth=auth if auth is not None else UnlockThrottle(home,clock=clock)
        self._unlock_token=None
        self._last_cooldown=0
        self._last_can_unlock=False
        self._status=LOCKED
        self._index=[]
        self._snapshots=[]

    @Property(bool,notify=changed)
    def busy(self):return self._job is not None

    @Property(bool,notify=changed)
    def unlocked(self):return self._unlocked

    @Property(str,notify=changed)
    def status(self):
        if self._status==AUTH_ERROR and self.cooldown>0:
            return "Не вдалося зберегти обмеження спроб; зачекайте "+str(self.cooldown)+" с"
        return self._status

    @Property(int,notify=changed)
    def cooldown(self):return max(0,math.ceil(self._auth.retry_at-self._clock()))

    @Property(bool,notify=changed)
    def canUnlock(self):
        return self._auth.ready and not self.busy and not self._unlocked and self._auth.pending is None and self.cooldown==0 and self.screenReady

    @Property(bool,notify=changed)
    def screenReady(self):return self._screen_ok and not self._generation_missing

    @Property("QVariantList",notify=changed)
    def accounts(self):
        snapshots={(r["account"],r["calendar"]):r["data"] for r in self._snapshots}
        result=[]
        for i,a in enumerate(self._index,1):
            cals=[]
            for c in a["calendars"]:
                data=snapshots.get((a["id"],c["id"]))
                updated=""
                if data:
                    try:
                        updated=datetime.fromtimestamp(data["updated"],self._zone()).strftime("%Y-%m-%d %H:%M")
                    except (ValueError,OSError,OverflowError):
                        pass
                cals.append(dict(c,updated=updated,skipped=data["skipped"] if data else 0,
                                 broken=data.get("broken",0) if data else 0,
                                 unsupported=data.get("unsupported",0) if data else 0))
            result.append(dict(id=a["id"],label=("iCloud" if a["provider"]=="icloud" else "CalDAV")+" "+str(i),calendars=cals))
        return result

    @Property(str,notify=changed)
    def cacheStatus(self):
        times=[s["data"]["updated"] for s in self._snapshots if s["data"]]
        missing=sum(s["data"] is None for s in self._snapshots)
        broken=sum(s["data"].get("broken",0) for s in self._snapshots if s["data"])
        unsupported=sum(s["data"].get("unsupported",0) for s in self._snapshots if s["data"])
        unknown=sum(s["data"]["skipped"] for s in self._snapshots if s["data"] and "broken" not in s["data"])
        if not times:
            return "Підписки ще не оновлено" if self._snapshots else ""
        try:
            label=datetime.fromtimestamp(min(times),self._zone()).strftime("%Y-%m-%d %H:%M")
        except (ValueError,OSError,OverflowError):
            label="невідомо"
        return ("Найдавніше оновлення: "+label
                +(f" · {missing} без кешу" if missing else "")
                +(f" · пошкоджені: {broken}" if broken else "")
                +(f" · непідтримувані: {unsupported}" if unsupported else "")
                +(f" · не показано (старий кеш): {unknown}" if unknown else ""))

    def visible_events(self,day,days,zone):
        rows=[]
        for s in self._snapshots:
            if s["data"]:
                for r in visible(s["data"]["rows"],day,days,zone,s["name"],s["color"]):
                    r["id"]="caldav-"+s["account"]+"-"+s["calendar"]+"-"+r["id"][7:]
                    rows.append(r)
        return rows

    def marks(self,day,days,zone):
        marks=set()
        for s in self._snapshots:
            if s["data"]:
                marks.update(mark_days(s["data"]["rows"],day,days,zone))
            if len(marks)==days:break
        return marks

    def _screen(self):
        try:return self._screen_on() is True
        except Exception:return False

    def _generation_value(self):
        try:
            value=self._read_generation()
            if type(value) is int and value>=0:
                self._auth.screen_generation_seen=True
                return value
            return None
        except Exception:return None

    def _same_generation(self,expected):
        current=self._generation_value()
        return current==expected and (current is not None or not self._auth.screen_generation_seen)

    def _screen_transition(self):
        value=self._generation_value()
        missing=value is None and self._auth.screen_generation_seen
        changed=missing!=self._generation_missing or (value is not None and value!=self._screen_gen)
        self._generation_missing=missing
        if value is not None:self._screen_gen=value
        offset=self._clock()-self._monotonic()
        woke=offset-self._offset>.25
        self._offset=offset
        screen=self._screen()
        darkened=self._screen_ok and not screen
        screen_changed=screen!=self._screen_ok
        self._screen_ok=screen
        if changed or woke or darkened:self.lock()
        if changed or screen_changed:self.changed.emit()
        return changed or woke or not screen or missing

    def _allowed(self,token,offset,screen_gen):
        return (not token.is_set() and self._screen() and self._same_generation(screen_gen)
                and self._clock()-self._monotonic()-offset<.25)

    def _submit(self,kind,fn,*args,network=False):
        if self._closed or self.busy or not self._active:
            return False
        token=self._cancel
        offset=self._offset
        generation=self._generation
        auth_token=self._unlock_token if kind=="unlock" else None
        screen_gen=self._screen_gen
        denied=False
        def allowed():
            nonlocal denied
            if not denied and not self._allowed(token,offset,screen_gen):denied=True
            return not denied
        def run():
            ok=False
            value=None
            status=""
            auth_status="error"
            try:
                if auth_token is not None and not self._auth.reserve(auth_token,self._clock()):
                    raise CalDAVError(AUTH_ERROR)
                if kind!="view" and not allowed():
                    raise CalDAVError("Синхронізацію призупинено")
                if kind!="view":
                    value=fn(*args,allowed) if network else fn(*args)
                ok=True
                auth_status="ok"
                if kind=="sync":
                    status=value
                elif kind=="add":
                    status="Підключення перевірено. Виберіть календарі."
                elif kind=="remove":
                    status="Обліковий запис видалено"
                elif kind=="choose":
                    status="Вибір збережено"
            except UnlockError as e:
                auth_status="password"
                status=str(e)
            except CalDAVError as e:
                status=str(e)
            except VaultError:
                status="Паролі й ключі: операція недоступна"
            except Exception:
                status="Не вдалося прочитати або зберегти дані CalDAV"
            if auth_token is not None and not self._auth.record(auth_token,self._clock(),auth_status):
                self.service.lock();ok=False;status=AUTH_ERROR;auth_status="error"
            if kind!="view" and not allowed():
                self.service.lock()
                ok=False
                status=LOCKED
            try:
                view=self.service.view()
            except Exception:
                view=None
                status="Кеш CalDAV недоступний"
            return ok,value,status,view,self.service.vault.db is not None,auth_status
        future=self._worker.submit(run)
        self._job=(kind,future,generation)
        def delivered(f):
            try:self._done.emit(f)
            except RuntimeError:pass
        future.add_done_callback(delivered)
        self.changed.emit()
        return True

    @Slot(bool)
    def setActive(self,value):
        value=bool(value)
        if self._closed or value==self._active:return
        self._active=value
        if not value:
            self.lock()
            return
        self._cancel=threading.Event()
        self._offset=self._clock()-self._monotonic()
        value=self._generation_value()
        self._generation_missing=value is None and self._auth.screen_generation_seen
        if value is not None:self._screen_gen=value
        self._screen_ok=self._screen()
        if not self.busy:
            self._submit("view",self.service.view)
        self.changed.emit()

    @Slot()
    def touch(self):
        if self._unlocked:
            self._guard(allow_busy=True)

    def _guard(self,allow_busy=False):
        if self._screen_transition() or not self._unlocked:return False
        now=self._clock()
        if (not self._active or not self._screen() or not self._same_generation(self._screen_gen) or self._cancel.is_set()
                or now-self._monotonic()-self._offset>.25 or now-self._last_use>=self._idle*60):
            self.lock()
            return False
        if self.busy and not allow_busy:return False
        self._last_use=now
        return True

    @Slot()
    def lock(self):
        self._generation+=1
        self._cancel.set()
        self._unlocked=False
        self._status=LOCKED
        if not self._closed:
            self._worker.submit(self.service.lock)
        self.resetRequested.emit()
        self.changed.emit()

    @Slot(str)
    def unlock(self,password):
        if not self._active:return
        if self._screen_transition():return
        if not self.canUnlock or not password or len(password)>256:return
        self._unlock_token=self._auth.begin(self._clock())
        if self._unlock_token is None:return
        self._cancel=threading.Event()
        self._last_use=self._clock()
        if not self._submit("unlock",self.service.unlock,password,network=True):
            self._auth.finish(self._unlock_token,self._clock(),"error")
            self._unlock_token=None

    @Slot(str,str,str,str)
    def addAccount(self,provider,url,login,secret):
        if self._guard():
            self._submit("add",self.service.add,provider,url,login,secret,network=True)

    @Slot(str,str,bool,str)
    def selectCalendar(self,account,cal,selected,color):
        if self._guard():
            self._submit("choose",self.service.choose,account,cal,selected,color)

    @Slot(str,bool)
    def removeAccount(self,account,confirmed):
        if confirmed and self._guard():
            self._submit("remove",self.service.remove,account)

    @Slot()
    def sync(self):
        if self._guard():
            self._last_attempt=self._clock()
            self._status="Оновлення календарів…"
            self._submit("sync",self.service.sync,self._zone(),network=True)
        elif not self._unlocked:
            self._status=LOCKED
            self.changed.emit()

    def check(self):
        if self._closed or not self._active:return
        now=self._clock()
        cooldown=self.cooldown
        ready=self.canUnlock
        if self._auth.error and not self._unlocked and self._status!=AUTH_ERROR:
            self._status=AUTH_ERROR;self.changed.emit()
        if cooldown!=self._last_cooldown or ready!=self._last_can_unlock:
            self._last_cooldown=cooldown
            self._last_can_unlock=ready
            self.changed.emit()
        if self._screen_transition():return
        if self._unlocked and now-self._last_use>=self._idle*60:
            self.lock()
            return
        if self._unlocked and not self.busy and now-self._last_attempt>=1800:
            # Automatic work must not extend the idle-unlock session.
            self._last_attempt=now
            self._status="Оновлення календарів…"
            self._submit("sync",self.service.sync,self._zone(),network=True)

    @Slot(object)
    def _finish(self,future):
        if self._closed or self._job is None or self._job[1] is not future:return
        kind,_,generation=self._job
        self._job=None
        try:
            ok,value,status,view,opened,auth_status=future.result()
        except Exception:
            ok,value,status,view,opened,auth_status=False,None,"Операція CalDAV не завершена",None,False,"error"
        if kind=="unlock":
            self._auth.finish(self._unlock_token,self._clock(),auth_status)
            self._unlock_token=None
        if generation!=self._generation or not self._active:
            if self._active:
                self._submit("view",self.service.view)
            self.changed.emit()
            return
        if kind!="view" and self._screen_transition():
            return
        if view is not None:
            self._index,self._snapshots=view
            self.viewChanged.emit()
        if kind=="unlock":
            self._unlocked=(ok and not self._cancel.is_set() and self._screen()
                            and self._same_generation(self._screen_gen) and self._clock()-self._monotonic()-self._offset<=.25)
            if opened and not self._unlocked:
                self.lock()
                self.changed.emit()
                return
            if self._unlocked:
                self._idle=max(1,min(30,int(value)))
                self._last_use=self._clock()
                self._status="Паролі й ключі розблоковано для Календаря"
            else:
                self._status=status or LOCKED
        elif self._unlocked and not opened:
            self.lock()
        elif status:
            self._status=status
        self.changed.emit()
        if kind=="unlock" and self._unlocked:
            self.sync()

    def stop(self):
        if self._closed:return
        self.lock()
        self._closed=True
        self._active=False
        # The worker is bounded; queued lock runs after any in-flight call.
        # No GUI-thread wait for a remote server.
        self._worker.shutdown(wait=False,cancel_futures=False)
