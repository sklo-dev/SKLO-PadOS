# SPDX-License-Identifier: GPL-2.0-or-later
"""One writer, one GUI owner, and one shared RTC planner in ProgramsModel."""
from concurrent.futures import Future, ThreadPoolExecutor
from collections import deque
from datetime import datetime
import sys
import time
import uuid
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from builtin_programs import ProgramError, boottime
from local_calendar import civil_stamp
from reminders_store import (RemindersStore, INBOX, SMART, empty, new_row, validate, day, clock,
                             complete, notice_action, due_rows, due_stamp, scan_window, view_rows, list_rows)

ERRORS=(OSError,ValueError,TypeError,KeyError,RecursionError)
WRITE_FAILURE_LIMIT=12


class RemindersModel(QObject):
    changed=Signal()
    saved=Signal()
    scheduleSaved=Signal()
    _done=Signal(object)
    _actionRequested=Signal(object)

    def __init__(self,parent=None,*,home,zone,wall=time.time,boot=boottime,
                 notify=None,on_notice=None,on_status=None,startup_grace=False):
        super().__init__(parent)
        self.store=RemindersStore(home)
        self.zone,self.wall,self.boot=zone,wall,boot
        self.notify,self.on_notice,self.on_status=notify,on_notice,on_status
        self._available=False
        self._error=self._alert=""
        self._state=empty()
        try:
            self._state=self.store.load()
            self._available=True
        except ERRORS:
            self._error="Нагадування недоступні: перевірте reminders.json"
        self._saved=self._state
        self._selected=INBOX
        self._show=False
        self._active=False
        self._worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="reminders")
        self._job=None
        self._action_label=""
        self._closed=False
        self._retry=0
        self._write_failures=0
        self._write_incident=False
        self._due=deque()
        self._actions=deque()
        self._pending=None
        self._previous=wall()-(120 if startup_grace else 0)
        self._previous_boot=boot()-(120 if startup_grace else 0)
        self._view_key=None
        self._next_check=None
        self._scan_zone=None
        self._done.connect(self._finish,Qt.ConnectionType.QueuedConnection)
        self._actionRequested.connect(self._action,Qt.ConnectionType.QueuedConnection)

    @property
    def saved_state(self):return self._saved

    @Property(bool,notify=changed)
    def available(self):return self._available

    @Property(bool,notify=changed)
    def busy(self):return self._job is not None

    @Property(str,notify=changed)
    def error(self):return self._error

    @Property(str,notify=changed)
    def alert(self):return self._alert

    @Property(str,notify=changed)
    def selected(self):return self._selected

    @Property(bool,notify=changed)
    def showCompleted(self):return self._show

    @Property(str,notify=changed)
    def dateTime(self):return self._state["date_time"]

    @Property(str,notify=changed)
    def today(self):return datetime.fromtimestamp(self.wall(),self.zone()).date().isoformat()

    @Property("QVariantList",notify=changed)
    def lists(self):return list_rows(self._state,self.wall(),self.zone())

    @Property("QVariantList",notify=changed)
    def rows(self):return view_rows(self._state,self._selected,self._show,self.wall(),self.zone())

    def set_active(self,active):
        self._active=active
        if active:self.changed.emit()

    def find(self,ident):
        return next((r for r in self._state["rows"] if r["id"]==ident),None)

    @Slot(str)
    def select(self,ident):
        if ident in SMART or any(l["id"]==ident for l in self._state["lists"]):
            self._selected=ident
            self.changed.emit()

    @Slot(bool)
    def setShowCompleted(self,show):
        self._show=show
        self.changed.emit()

    def fail(self,error):
        self._error=str(error) if isinstance(error,ProgramError) else "Не вдалося зберегти нагадування"
        self.changed.emit()
        return False

    def submit(self,state,kind="edit"):
        if self._closed or not self._available or self.busy:return False
        try:validate(state)
        except ERRORS as error:return self.fail(error)
        if kind=="edit":self._error=""
        if kind!="receipt":self._resume_write()
        future=self._worker.submit(self.store.save,state)
        self._job=(future,state,kind)
        future.add_done_callback(self._done.emit)
        self.changed.emit()
        return True

    def _resume_write(self):
        self._retry=0
        self._write_failures=0

    def _write_failed(self):
        if not self._write_incident:
            print("Нагадування: не вдалося записати стан нагадувань",file=sys.stderr)
            self._write_incident=True
        self._write_failures+=1
        self._retry=(float("inf") if self._write_failures>=WRITE_FAILURE_LIMIT else self.boot()+5)

    def _write_recovered(self):
        if self._write_incident:
            print("Нагадування: запис стану нагадувань відновлено",file=sys.stderr)
        self._write_incident=False
        self._resume_write()

    @Slot(object)
    def _finish(self,future):
        if self._closed or not self._job or self._job[0] is not future:return
        _,state,kind=self._job
        self._job=None
        try:future.result()
        except ERRORS as error:
            if kind=="receipt" or self._state!=self._saved:self._write_failed()
            self.fail(error)
            if kind=="action":self.status("Дію сповіщення не збережено; перевірте нагадування")
            return
        different=state!=self._saved
        self._state=self._saved=state
        self._next_check=None
        self._write_recovered()
        self._error=""
        if self._selected not in SMART and not any(l["id"]==self._selected for l in state["lists"]):
            self._selected=INBOX
        self.changed.emit()
        if kind=="edit":self.saved.emit()
        if different:self.scheduleSaved.emit()
        if kind=="action":self.status(self._action_label)

    def replace_row(self,row,kind="edit"):
        return self.submit(dict(self._state,rows=[row if r["id"]==row["id"] else r for r in self._state["rows"]]),kind)

    def status(self,body):
        self._alert=body
        self.changed.emit()
        if self.on_status:
            try:self.on_status(body)
            except Exception:print("Нагадування: сповіщення про дію недоступне",file=sys.stderr)

    @Slot(str,result=bool)
    def quickAdd(self,title):
        target=self._selected if self._selected not in SMART else INBOX
        when=self.today if self._selected in ("today","scheduled") else ""
        return self.submit(dict(self._state,rows=self._state["rows"]+[new_row(target,title,when=when)]))

    @Slot(str,str,str,str,str,str,str,int,result=bool)
    def saveReminder(self,ident,list_id,title,note,when,at,repeat,priority):
        old=self.find(ident)
        if ident and old is None:return False
        try:
            if when:
                d=day(when)
                t=clock(at or self._state["date_time"])
                zone=self.zone()
                if zone is None:raise ProgramError("Часовий пояс недоступний")
                civil_stamp(datetime.combine(d,t),zone)
            row=new_row(list_id,title,note,when,at,repeat,priority)
            if old:
                row["id"]=old["id"]
                if all(row[k]==old[k] for k in ("date","time","repeat")):
                    for k in ("anchor","last","snooze","done"):row[k]=old[k]
                elif old["done"] and repeat=="none":row["done"]=True
            state=dict(self._state,rows=[r for r in self._state["rows"] if r["id"]!=ident]+[row])
            return self.submit(state)
        except ERRORS as error:return self.fail(error)

    @Slot(str,result=bool)
    def toggle(self,ident):
        row=self.find(ident)
        if row is None:return False
        try:return self.replace_row(complete(row,self.zone(),self._state["date_time"],self.wall()))
        except ERRORS as error:return self.fail(error)

    @Slot(str,str,result=bool)
    def move(self,ident,list_id):
        row=self.find(ident)
        return bool(row and self.replace_row(dict(row,list=list_id)))

    @Slot(str,result=bool)
    def deleteReminder(self,ident):
        if not self.find(ident):return False
        return self.submit(dict(self._state,rows=[r for r in self._state["rows"] if r["id"]!=ident]))

    @Slot(str,str,result=bool)
    def saveList(self,ident,name):
        if ident==INBOX or (ident and not any(l["id"]==ident for l in self._state["lists"])):return False
        entry=dict(id=ident or uuid.uuid4().hex,name=name.strip())
        lists=[entry if l["id"]==ident else l for l in self._state["lists"]]
        if not ident:lists.append(entry)
        return self.submit(dict(self._state,lists=lists))

    @Slot(str,result=bool)
    def deleteList(self,ident):
        if ident==INBOX or not any(l["id"]==ident for l in self._state["lists"]):return False
        # Delete only the list; preserve its reminders in the default list.
        return self.submit(dict(self._state,lists=[l for l in self._state["lists"] if l["id"]!=ident],
            rows=[dict(r,list=INBOX) if r["list"]==ident else r for r in self._state["rows"]]))

    @Slot(str,result=bool)
    def setDateTime(self,value):
        if value==self.dateTime:return False
        # A nonzero last marks this materialized occurrence delivered, even
        # when the default time changes. Invalidate only unnotified queued rows.
        rows=[dict(r,rev=uuid.uuid4().hex) if r["date"] and not r["time"] and not r["last"] and not r["snooze"] and not r["done"] else r for r in self._state["rows"]]
        return self.submit(dict(self._state,date_time=value,rows=rows))

    @Slot(object)
    def _action(self,args):
        if self._closed:return
        if len(self._actions)<256:self._actions.append(args)
        else:self.fail(ProgramError("Черга дій нагадувань заповнена"))
        self._drain_action()

    def _drain_action(self):
        if self.busy or self._pending is not None or not self._actions:return
        ident,rev,utc,key=self._actions.popleft()
        row=self.find(ident)
        if row is None:return
        try:
            updated=notice_action(row,rev,utc,key,self.zone(),self._state["date_time"],self.wall())
            if updated is not None:
                self._action_label="Відкладено на 1 год · RTC перевіряється" if key=="later" else "Виконання збережено"
                if not self.replace_row(updated,"action"):
                    self.status("Дію сповіщення не збережено; перевірте нагадування")
        except ERRORS as error:
            self.fail(error)
            self.status("Дію сповіщення не збережено; перевірте нагадування")

    def _collect(self,now,boot,zone):
        jumped=now<self._previous or abs((now-self._previous)-(boot-self._previous_boot))>5
        zone_changed=zone is not self._scan_zone
        window=scan_window(self._previous,self._previous_boot,now,boot)
        self._previous,self._previous_boot=now,boot
        if zone_changed:
            # First tick uses the startup policy; later changes re-scan.
            if self._scan_zone is not None or self._next_check is not None:
                window=(now-120,now)
                jumped=True
            self._scan_zone=zone
        if jumped:
            self._next_check=None
            self._due.clear()  # do not deliver stale queued occurrences
        if window is None:
            self._next_check=None
            return
        if self._next_check is not None and now<self._next_check:return
        known={(r["id"],r["rev"],utc) for r,utc in self._due}
        if self._pending is not None:
            row,utc,_,_=self._pending
            known.add((row["id"],row["rev"],utc))
        for row,utc in due_rows(self._state,*window,zone):
            if (row["id"],row["rev"],utc) not in known and len(self._due)<256:
                self._due.append((row,utc))
        upcoming=due_rows(self._state,now,now+3600,zone)
        self._next_check=upcoming[0][1] if upcoming else now+3600

    def _send(self,row,utc):
        ident,rev=row["id"],row["rev"]
        def action(key):
            self._actionRequested.emit((ident,rev,utc,key))
        try:result=self.notify(row["title"],row["note"],action) if self.notify else False
        except Exception:result=False
        self._pending=(row,utc,result,self.boot()+30)

    def _receipt(self,*,shutdown=False):
        row,utc,result,deadline=self._pending
        if isinstance(result,Future):
            if not result.done():
                if not shutdown and self.boot()<deadline:return False
                result.cancel()
            try:sent=result.done() and not result.cancelled() and bool(result.result())
            except Exception:sent=False
        else:sent=bool(result)
        self._pending=None
        if shutdown and not sent:return True
        current=self.find(row["id"])
        if current is None or current["rev"]!=row["rev"] or current["done"]:return True
        self._alert=row["title"]+("" if sent else " · сервер сповіщень недоступний")
        if not shutdown and self.on_notice:
            try:self.on_notice(row["title"],sent)
            except Exception:print("Нагадування: локальний сигнал недоступний",file=sys.stderr)
        self._state=dict(self._state,rows=[dict(r,last=max(r["last"],utc)) if r["id"]==row["id"] else r for r in self._state["rows"]])
        self._resume_write()
        self._next_check=None
        if not shutdown:self.changed.emit()
        return True

    def tick(self):
        if self._closed or not self._available:return
        now,boot,zone=self.wall(),self.boot(),self.zone()
        key=(int(now//60),zone)
        if self._active and key!=self._view_key:
            self._view_key=key
            self.changed.emit()
        if self.busy:return
        self._collect(now,boot,zone)
        if self._pending is not None:
            if not self._receipt():return
            self._drain_action()
            if self.busy:return
        elif self._actions:
            self._drain_action()
            if self.busy:return
        # Persist local delivery before publishing any new RTC plan.
        if self._state!=self._saved and boot>=self._retry:
            self.submit(self._state,"receipt")
            return
        while self._due:
            row,utc=self._due.popleft()
            current=self.find(row["id"])
            if (current is not None and current["rev"]==row["rev"] and not current["done"]
                    and not current["last"] and due_stamp(current,zone,self._state["date_time"])==utc):
                self._send(current,utc)
                break

    def stop(self):
        if self._closed:return
        self._closed=True
        if self._job is not None:
            future,state,_=self._job
            try:
                future.result()
                self._state=self._saved=state
                self._write_recovered()
            except ERRORS:
                if self._job[2]=="receipt" or self._state!=self._saved:self._write_failed()
            self._job=None
        if self._pending is not None:self._receipt(shutdown=True)
        # A tap already queued in the GUI must not be silently lost on normal shutdown.
        for ident,rev,utc,key in self._actions:
            row=self.find(ident)
            if row is None:continue
            try:
                updated=notice_action(row,rev,utc,key,self.zone(),self._state["date_time"],self.wall())
                if updated is not None:
                    self._state=dict(self._state,rows=[updated if r["id"]==ident else r for r in self._state["rows"]])
                    # An explicit queued action, like an edit, permits a new
                    # attempt. A paused receipt alone does not.
                    self._resume_write()
            except ERRORS:print("Нагадування: не вдалося завершити дію",file=sys.stderr)
        if self._state!=self._saved and self._write_failures<WRITE_FAILURE_LIMIT:
            try:
                self._worker.submit(self.store.save,self._state).result()
                self._saved=self._state
                self._write_recovered()
            except ERRORS:self._write_failed()
        self._worker.shutdown(wait=True,cancel_futures=False)
