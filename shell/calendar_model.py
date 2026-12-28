# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt adapter for local calendar, with one durable write worker."""
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
import calendar
import errno
import sys
import os
import stat
import time
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from builtin_programs import DIR_FLAGS, FILE_FLAGS, ProgramError, boottime
from local_calendar import CalendarStore, event, validate_rows, visible_events, reminders, import_ics, MAX_FILE, local_stamp

class CalendarModel(QObject):
    changed=Signal()
    viewChanged=Signal()
    saved=Signal()
    eventsSaved=Signal()
    openRequested=Signal(str,str)
    _done=Signal(object)
    def __init__(self,parent=None,*,home,zone,wall=time.time,notify=None,on_reminder=None,startup_grace=False,notify_event=None,on_write_warning=None,screen_on=lambda: True,vault_auth=None,screen_generation=lambda:None):
        super().__init__(parent)
        self._caldav=None
        self._caldav_screen_on=screen_on
        self._caldav_screen_generation=screen_generation
        self._vault_auth=vault_auth
        self.home=Path(home)
        self._home_root=Path(os.path.realpath(self.home))
        self.store=CalendarStore(self._home_root)
        self.zone,self.wall,self.notify=zone,wall,notify
        self.on_reminder=on_reminder
        self.notify_event=notify_event
        self.on_write_warning=on_write_warning
        self._rows=[]
        self._available=False
        self._error=""
        self._alert=""
        try:
            self._rows=self.store.load()
            self._available=True
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            self._error="Календар недоступний: перевірте events.json"
        self._saved_rows=self._rows
        self._worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="calendar")
        self._job=None
        self._reminder_job=None
        self._closed=False
        self._done.connect(self._finish,Qt.ConnectionType.QueuedConnection)
        self._previous=self.wall()-(120 if startup_grace else 0)
        self._boot=boottime()-(120 if startup_grace else 0)
        self._previous_zone=self.zone()
        self._next_check=None
        self._pending_reminder=None
        self._receipt=None
        self._receipt_deadline=0
        self._retry_write=0
        self._write_failures=0
        self._write_incident=False
        self._write_warning=""
        self._alert_until=0
        self._day=datetime.fromtimestamp(self.wall(),self.zone()).date().isoformat()
        self._mode="month"
        self._view=[]
        self._page_index=0
        self._cells=[]
        self.refresh()

    @Property(QObject,constant=True)
    def caldav(self):
        if self._caldav is None:
            from caldav_model import CalDAVModel
            self._caldav=CalDAVModel(self,home=self._home_root,zone=self.zone,screen_on=self._caldav_screen_on,auth=self._vault_auth,screen_generation=self._caldav_screen_generation)
            self._caldav.viewChanged.connect(self.refresh)
        return self._caldav

    def _visible_events(self,day,days,zone):
        rows=visible_events(self._rows,day,days,zone)
        if self._caldav is not None:
            rows+=self._caldav.visible_events(day,days,zone)
        return sorted(rows,key=lambda r:(r["utc"],r["id"]))

    @property
    def saved_rows(self):return self._saved_rows

    @Property(bool,notify=changed)
    def available(self):return self._available

    @Property(bool,notify=changed)
    def busy(self):return self._job is not None

    @Property(str,notify=changed)
    def error(self):return self._error

    @Property(str,notify=changed)
    def alert(self):return self._alert

    @Property(str,notify=changed)
    def reminderWriteWarning(self):return self._write_warning

    @Property(str,notify=viewChanged)
    def day(self):return self._day

    @Property(str,notify=viewChanged)
    def mode(self):return self._mode

    @Property("QVariantList",notify=viewChanged)
    def events(self):return self._view[self._page_index*40:(self._page_index+1)*40]

    @Property(int,notify=viewChanged)
    def eventCount(self):return len(self._view)

    @Property(int,notify=viewChanged)
    def eventPage(self):return self._page_index

    @Slot(int)
    def pageEvents(self,direction):
        if direction not in (-1,1):return
        self._page_index=max(0,min((len(self._view)-1)//40,self._page_index+direction))
        self.viewChanged.emit()

    @Property("QVariantList",notify=viewChanged)
    def cells(self):return self._cells

    @Property("QVariantList",notify=viewChanged)
    def timeline(self):
        """Події тижня чи дня з хвилиною початку та колонкою серед одночасних."""
        if self._mode=="month":return []
        blocks=[]
        cluster=[];ends=[];limit=0;day=None
        def close():
            for block in cluster:block["lanes"]=len(ends)
            cluster.clear();ends.clear()
        for row in self._view[:200]:
            if row.get("allDay"):
                blocks.append(dict(row,startMinute=-1,endMinute=-1,lane=0,lanes=1))
                continue
            start=int(row["time"][:2])*60+int(row["time"][3:5])
            end=min(1440,start+row["minutes"])
            # Коротка подія однаково займає висоту однієї цілі дотику.
            shown=max(end,start+52)
            if row["date"]!=day or start>=limit:
                close();day=row["date"];limit=0
            lane=next((i for i,busy in enumerate(ends) if busy<=start),len(ends))
            if lane==len(ends):ends.append(shown)
            else:ends[lane]=shown
            limit=max(limit,shown)
            block=dict(row,startMinute=start,endMinute=end,lane=lane,lanes=1)
            cluster.append(block);blocks.append(block)
        close()
        return blocks

    @Property(str,notify=viewChanged)
    def heading(self):
        d=date.fromisoformat(self._day)
        names=("Січень","Лютий","Березень","Квітень","Травень","Червень","Липень","Серпень","Вересень","Жовтень","Листопад","Грудень")
        return names[d.month-1]+" "+str(d.year) if self._mode=="month" else self._day

    def refresh(self):
        day=date.fromisoformat(self._day)
        zone=self.zone()
        first=day-timedelta(days=day.weekday()) if self._mode=="week" else day
        self._view=self._visible_events(first,7 if self._mode=="week" else 1,zone)
        self._page_index=min(self._page_index,max(0,(len(self._view)-1)//40))
        self._cells=[]
        if self._mode=="month":
            start=day.replace(day=1)
            start-=timedelta(days=start.weekday())
            month_rows=visible_events(self._rows,start,42,zone)
            marks={r["date"] for r in month_rows}
            if self._caldav is not None:marks.update(self._caldav.marks(start,42,zone))
            for offset in range(42):
                d=start+timedelta(days=offset)
                self._cells.append(dict(date=d.isoformat(),day=d.day,inMonth=d.month==day.month,hasEvents=d.isoformat() in marks))
        elif self._mode=="week":
            marks={r["date"] for r in self._view}
            if self._caldav is not None:marks.update(self._caldav.marks(first,7,zone))
            self._cells=[dict(date=(first+timedelta(days=i)).isoformat(),day=(first+timedelta(days=i)).day,
                              inMonth=True,hasEvents=(first+timedelta(days=i)).isoformat() in marks) for i in range(7)]
        self.viewChanged.emit()

    @Slot(str,str)
    def show(self,mode,day):
        if mode not in ("month","week","day"):return
        try: d=date.fromisoformat(day)
        except ValueError:return
        if not 2020<=d.year<=2099:return
        self._mode,self._day=mode,d.isoformat()
        self._page_index=0
        self.refresh()

    @Slot(str,str,result="QVariantMap")
    def openOccurrence(self,ident,day):
        if self.busy or not any(row["id"]==ident for row in self._rows):return {}
        self.show("day",day)
        return next((row for row in self._view if row["id"]==ident and row["date"]==day),{})

    @Slot(int)
    def move(self,direction):
        if direction not in (-1,1):return
        d=date.fromisoformat(self._day)
        if self._mode=="month":
            y,m=divmod(d.year*12+d.month-1+direction,12)
            d=date(y,m+1,min(d.day,calendar.monthrange(y,m+1)[1]))
        else:
            d+=timedelta(days=direction*(7 if self._mode=="week" else 1))
        self.show(self._mode,d.isoformat())

    @Slot()
    def today(self):
        self.show(self._mode,datetime.fromtimestamp(self.wall(),self.zone()).date().isoformat())

    def _submit(self,fn,kind):
        if self._closed or self.busy or not self._available:return False
        self._error=""
        self._resume_last_write()
        self._job=(self._worker.submit(fn),kind)
        self._job[0].add_done_callback(self._done.emit)
        self.changed.emit()
        return True

    def _write(self,rows):
        self.store.save(rows)
        return rows

    def _fail(self,error):
        self._error=str(error) if isinstance(error,ProgramError) else "Не вдалося зберегти або прочитати подію"
        self.changed.emit()
        return False

    @Slot(str,str,str,int,str,int,result=bool)
    def saveEvent(self,ident,title,start,minutes,repeat,reminder):
        if self.busy or not self._available:return False
        old=next((r for r in self._rows if r["id"]==ident),None)
        if ident and old is None:return False
        try:
            row=event(title,start,minutes,repeat,reminder,old["zone"] if old else "")
            z=self.zone()
            if z is None:raise ProgramError("Часовий пояс недоступний")
            from zoneinfo import ZoneInfo
            local_stamp(start,ZoneInfo(row["zone"]) if row["zone"] else z)
            if old:
                row["id"]=ident
                if all(row[k]==old[k] for k in ("start","repeat","reminder","zone")):row["last"]=old["last"]
            rows=validate_rows([r for r in self._rows if r["id"]!=ident]+[row])
        except (ValueError,TypeError,OverflowError,OSError) as exc:return self._fail(exc)
        return self._submit(lambda:self._write(rows),"edit")

    @Slot(str)
    def deleteEvent(self,ident):
        if not any(r["id"]==ident for r in self._rows):return
        rows=[r for r in self._rows if r["id"]!=ident]
        self._submit(lambda:self._write(rows),"edit")

    @staticmethod
    def _read_import(home, parts):
        # Also validate here: callers must not be able to bypass importFile.
        if not parts or any(not part or part in (".","..") or "/" in part or "\x00" in part for part in parts):
            raise ProgramError("Виберіть звичайний файл .ics у домашній теці")
        fd = os.open(home, DIR_FLAGS)
        try:
            for part in parts[:-1]:
                try:
                    child = os.open(part, DIR_FLAGS, dir_fd=fd)
                except OSError as exc:
                    if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise ProgramError("Тека в шляху імпорту є посиланням або не є текою; виберіть звичайну теку") from None
                    raise
                os.close(fd)
                fd = child
            try:
                handle = os.open(parts[-1], FILE_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise ProgramError("Файл імпорту є символьним посиланням") from None
                raise
            with os.fdopen(handle, "rb") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_FILE:
                    raise ProgramError("Некоректний файл ICS")
                return stream.read(MAX_FILE+1)
        finally:
            os.close(fd)

    @Slot(str)
    def importFile(self,path):
        if self.busy or not path or len(path)>2048:return
        home, zone, snapshot = self._home_root, self.zone(), tuple(self._rows)
        source = Path(path[2:] if path.startswith("~/") else path)
        if source.is_absolute():
            if source.is_relative_to(self.home):
                source = source.relative_to(self.home)
            elif source.is_relative_to(home):
                source = source.relative_to(home)
        if (source.is_absolute() or ".." in source.parts or source.suffix.lower() != ".ics"
                or "://" in path or "\x00" in path):
            self._fail(ProgramError("Виберіть звичайний файл .ics у домашній теці"))
            return

        def run():
            incoming=import_ics(self._read_import(home, source.parts), zone)
            # Repeated import: skip exact same local definition.
            keys={(r["title"],r["start"],r["minutes"],r["repeat"],r["zone"]) for r in snapshot}
            rows=list(snapshot)
            for row in incoming:
                key=tuple(row[k] for k in ("title","start","minutes","repeat","zone"))
                if key not in keys:
                    keys.add(key);rows.append(row)
            return self._write(rows)
        self._submit(run,"import")

    def _resume_last_write(self):
        self._write_failures=0
        self._retry_write=0

    def _last_write_failed(self,emit):
        if not self._write_incident:
            print("Календар: не вдалося записати стан нагадувань",file=sys.stderr)
            self._write_incident=True
        self._write_failures+=1
        self._retry_write=boottime()+5
        if self._write_failures>=12:
            self._retry_write=float("inf")
            first_warning=not self._write_warning
            self._write_warning="Календар: не вдається зберегти стан нагадувань"
            if emit:
                self.changed.emit()
                if first_warning and self.on_write_warning is not None:
                    try:self.on_write_warning(self._write_warning)
                    except Exception:pass

    def _last_write_recovered(self,emit=True):
        if self._write_incident:
            print("Календар: запис стану нагадувань відновлено",file=sys.stderr)
        warning=bool(self._write_warning)
        self._write_incident=False
        self._write_warning=""
        self._resume_last_write()
        if warning and emit:self.changed.emit()

    def _finish_reminder_write(self,future,*,emit=True):
        if future is not self._reminder_job:return
        self._reminder_job=None
        try:
            rows=future.result()
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            # A background last-write failure must not clear an editor error,
            # switch on busy, or redeliver the notification.
            self._last_write_failed(emit)
            return
        changed=rows!=self._saved_rows
        self._saved_rows=rows
        self._last_write_recovered(emit)
        if changed and emit:self.eventsSaved.emit()

    @Slot(object)
    def _finish(self,future):
        if self._closed:return
        if future is self._reminder_job:
            self._finish_reminder_write(future)
            return
        if self._job is None or future is not self._job[0]:return
        # The single worker serializes writes. A queued edit can complete before
        # Qt delivers the earlier reminder callback; settle that snapshot first.
        if self._reminder_job is not None and self._reminder_job.done():
            self._finish_reminder_write(self._reminder_job)
        _,kind=self._job
        self._job=None
        try: rows=future.result()
        except (OSError,ValueError,TypeError,KeyError,RecursionError) as exc:
            self._fail(exc);return
        changed=rows!=self._saved_rows
        if rows!=self._rows:self._next_check=None
        self._rows=self._saved_rows=rows
        self._last_write_recovered()
        self.refresh()
        self.changed.emit()
        self.saved.emit()
        if changed:self.eventsSaved.emit()

    def tick(self):
        if self._caldav is not None:self._caldav.check()
        if self._closed or not self._available:return
        now,boot=self.wall(),boottime()
        if self._alert_until and boot>=self._alert_until:
            self._alert_until=0
            self._alert=""
            self.changed.emit()
        if self.busy:return
        zone=self.zone()
        if zone is not self._previous_zone:
            self._previous_zone=zone
            self._next_check=None
            self.refresh()
        if self._pending_reminder is not None:
            self._deliver_reminders()
        if self._pending_reminder is None:
            self._collect_reminders(now,boot,zone)
            if self._pending_reminder is not None:self._deliver_reminders()
        if (self._reminder_job is None and self._rows!=self._saved_rows
                and boot>=self._retry_write):
            rows=self._rows
            self._reminder_job=self._worker.submit(self._write,rows)
            self._reminder_job.add_done_callback(self._done.emit)

    def _deliver_reminders(self):
        due,through,through_boot=self._pending_reminder
        body=", ".join(row["title"] for row,_ in due)
        sent=False
        if self._receipt is None:
            try:
                if self.notify_event is not None:
                    # A batch opens its first chronological occurrence, not a title lookup.
                    row,stamp=due[0]
                    day=datetime.fromtimestamp(stamp+row["reminder"]*60,self.zone()).date().isoformat()
                    ident=row["id"]
                    result=self.notify_event(body,lambda: self.openRequested.emit(ident,day))
                else:result=self.notify(body) if self.notify is not None else False
            except Exception:result=False
            if isinstance(result,Future):
                self._receipt=result
                self._receipt_deadline=boottime()+30
            else:
                self._complete_reminders(body,bool(result))
                return
        receipt=self._receipt
        if not receipt.done():
            if boottime()<self._receipt_deadline:return
            # The bus honors cancellation before it starts processing the item.
            # If it is already processing, a late system notice is possible,
            # but we never submit or present the same batch again in this session.
            receipt.cancel()
        if receipt.done() and not receipt.cancelled():
            try:sent=bool(receipt.result())
            except Exception:sent=False
        self._complete_reminders(body,sent)

    def _complete_reminders(self,body,sent,*,present=True):
        due,through,through_boot=self._pending_reminder
        # Present before advancing last, so a crash before persistence may
        # replay, rather than silently consume, an undelivered reminder.
        if present:
            self._alert=body+("" if sent else " · сервер сповіщень недоступний")
            self._alert_until=boottime()+8
            if self.on_reminder is not None:self.on_reminder(body,sent)
        self._pending_reminder=None
        self._receipt=None
        self._receipt_deadline=0
        self._previous,self._boot=through,through_boot
        last={row["id"]:(row,stamp) for row,stamp in due}
        rows=[]
        for row in self._rows:
            old,stamp=last.get(row["id"],(None,0))
            if old and all(row[k]==old[k] for k in ("start","repeat","reminder","zone")):
                row=dict(row,last=max(row["last"],stamp))
            rows.append(row)
        self._rows=rows
        self._resume_last_write()
        self._next_check=None
        if present:self.changed.emit()

    def _collect_reminders(self, now, boot, zone):
        before = self._previous
        elapsed = now - before
        if elapsed < 0 or abs(elapsed - (boot-self._boot)) > 5:
            self._next_check = None
        elif elapsed > 0 and (self._next_check is None or now >= self._next_check):
            due = reminders(self._rows, max(before, now-120), now, zone, per_event=1)
            if due:
                self._pending_reminder = due, now, boot
                return
            horizon = now + 3600
            upcoming = reminders(self._rows, now, horizon, zone, per_event=1)
            self._next_check = upcoming[0][1] if upcoming else horizon
        self._previous, self._boot = now, boot

    def stop(self):
        if self._closed:return
        self._closed=True
        if self._caldav is not None:self._caldav.stop()
        # Drain the single writer before making a final snapshot; callbacks
        # queued in Qt after shutdown must not overwrite it.
        if self._reminder_job is not None:
            self._finish_reminder_write(self._reminder_job,emit=False)
        if self._job is not None:
            future,_=self._job
            self._job=None
            try:self._rows=self._saved_rows=future.result()
            except (OSError,ValueError,TypeError,KeyError,RecursionError):pass
        if self._pending_reminder is not None and self._receipt is not None:
            receipt=self._receipt
            if not receipt.done():receipt.cancel()
            try:accepted=receipt.done() and not receipt.cancelled() and bool(receipt.result())
            except Exception:accepted=False
            if accepted:self._complete_reminders("",True,present=False)
        if self._rows!=self._saved_rows and self._write_failures<12:
            try:
                self._worker.submit(self.store.save,self._rows).result()
                self._saved_rows=self._rows
                self._last_write_recovered(emit=False)
            except (OSError,ValueError,TypeError,KeyError,RecursionError):
                self._last_write_failed(emit=False)
        self._worker.shutdown(wait=True,cancel_futures=False)
