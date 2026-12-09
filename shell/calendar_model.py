# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt adapter for local calendar, with one durable write worker."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
import calendar
import os
import stat
import time
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from builtin_programs import ProgramError, boottime
from local_calendar import CalendarStore, event, validate_rows, visible_events, reminders, import_ics, MAX_FILE, local_stamp

class CalendarModel(QObject):
    changed=Signal()
    viewChanged=Signal()
    saved=Signal()
    _done=Signal(object)
    def __init__(self,parent=None,*,home,zone,wall=time.time,notify=None,startup_grace=False):
        super().__init__(parent)
        self.store=CalendarStore(home)
        self.home=Path(home)
        self.zone,self.wall,self.notify=zone,wall,notify
        self._rows=[]
        self._available=False
        self._error=""
        try:
            self._rows=self.store.load()
            self._available=True
        except (OSError,ValueError,TypeError,KeyError,RecursionError):
            self._error="Календар недоступний: перевірте events.json"
        self._worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="calendar")
        self._job=None
        self._closed=False
        self._done.connect(self._finish,Qt.ConnectionType.QueuedConnection)
        self._previous=self.wall()-(120 if startup_grace else 0)
        self._boot=boottime()-(120 if startup_grace else 0)
        self._previous_zone=self.zone()
        self._day=datetime.fromtimestamp(self.wall(),self.zone()).date().isoformat()
        self._mode="month"
        self._view=[]
        self._page_index=0
        self._cells=[]
        self.refresh()

    @property
    def saved_rows(self):return self._rows

    @Property(bool,notify=changed)
    def available(self):return self._available

    @Property(bool,notify=changed)
    def busy(self):return self._job is not None

    @Property(str,notify=changed)
    def error(self):return self._error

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

    @Property(str,notify=viewChanged)
    def heading(self):
        d=date.fromisoformat(self._day)
        names=("Січень","Лютий","Березень","Квітень","Травень","Червень","Липень","Серпень","Вересень","Жовтень","Листопад","Грудень")
        return names[d.month-1]+" "+str(d.year) if self._mode=="month" else self._day

    def refresh(self):
        day=date.fromisoformat(self._day)
        zone=self.zone()
        first=day-timedelta(days=day.weekday()) if self._mode=="week" else day
        self._view=visible_events(self._rows,first,7 if self._mode=="week" else 1,zone)
        self._page_index=min(self._page_index,max(0,(len(self._view)-1)//40))
        self._cells=[]
        if self._mode=="month":
            start=day.replace(day=1)
            start-=timedelta(days=start.weekday())
            month_rows=visible_events(self._rows,start,42,zone)
            marks={r["date"] for r in month_rows}
            for offset in range(42):
                d=start+timedelta(days=offset)
                self._cells.append(dict(date=d.isoformat(),day=d.day,inMonth=d.month==day.month,hasEvents=d.isoformat() in marks))
        elif self._mode=="week":
            marks={r["date"] for r in self._view}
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
        self._job=(self._worker.submit(fn),kind)
        self._job[0].add_done_callback(self._done.emit)
        self.changed.emit()
        return True

    def _write(self,rows,alerts=()):
        self.store.save(rows)
        return rows,alerts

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
        self._submit(lambda:self._write([r for r in self._rows if r["id"]!=ident]),"edit")

    @Slot(str)
    def importFile(self,path):
        if not path or len(path)>2048:return
        def run():
            # User explicitly selects a local file; refuse URLs, special files, links outside home.
            source=Path(path).expanduser()
            if not source.is_absolute():source=self.home/source
            resolved=source.resolve(strict=True)
            if not resolved.is_relative_to(self.home.resolve()) or resolved!=source or source.suffix.lower()!=".ics":
                raise ProgramError("Виберіть звичайний файл .ics у домашній теці")
            fd=os.open(resolved,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC)
            with os.fdopen(fd,"rb") as stream:
                info=os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size>MAX_FILE:
                    raise ProgramError("Некоректний файл ICS")
                data=stream.read(MAX_FILE+1)
            incoming=import_ics(data,self.zone())
            # Repeated import: skip exact same local definition.
            keys={(r["title"],r["start"],r["minutes"],r["repeat"],r["zone"]) for r in self._rows}
            rows=list(self._rows)
            for row in incoming:
                key=tuple(row[k] for k in ("title","start","minutes","repeat","zone"))
                if key not in keys:
                    keys.add(key);rows.append(row)
            return self._write(rows)
        self._submit(run,"import")

    @Slot(object)
    def _finish(self,future):
        if self._closed:return
        _,kind=self._job
        self._job=None
        try: rows,alerts=future.result()
        except (OSError,ValueError,TypeError,KeyError,RecursionError) as exc:
            self._fail(exc);return
        self._rows=rows
        self.refresh()
        self.changed.emit()
        if kind in ("edit","import"):self.saved.emit()
        if alerts and self.notify:self.notify(", ".join(alerts))

    def tick(self):
        if self._closed or not self._available or self.busy:return
        now,boot=self.wall(),boottime()
        zone=self.zone()
        if zone is not self._previous_zone:
            self._previous_zone=zone
            self.refresh()
        before,old_boot=self._previous,self._boot
        if not 0<now-before or abs((now-before)-(boot-old_boot))>5:
            self._previous,self._boot=now,boot
            return
        before=max(before,now-120)
        due=reminders(self._rows,before,now,zone,per_event=1)
        if not due:
            self._previous,self._boot=now,boot
            return
        last={r["id"]:stamp for r,stamp in due}
        rows=[dict(r,last=last[r["id"]]) if r["id"] in last else r for r in self._rows]
        if self._submit(lambda:self._write(rows,[r["title"] for r,_ in due]),"reminder"):
            self._previous,self._boot=now,boot

    def stop(self):
        self._closed=True
        self._worker.shutdown(wait=True,cancel_futures=False)
