# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local reminders. No Qt, network or RTC ownership."""
from datetime import date, datetime, time, timedelta
from pathlib import Path
import json
import math
import uuid
from builtin_programs import ProgramError, directory, atomic_write, read_file, unique_pairs
from local_calendar import ID, REPEAT, MAX_FILE, MAX_EVENTS, civil_stamp, occurrence_days
from time_client import MIN_UTC, MAX_UTC, occurrence_id

PARTS=(".local","share","sklo-reminders")
NAME="reminders.json"
INBOX="0"*32
MAX_LISTS=32
SMART=("today","scheduled","all","completed")
LABELS=("Сьогодні","Заплановані","Усі","Виконані")


def empty():
    return dict(lists=[dict(id=INBOX,name="Нагадування")],rows=[],date_time="09:00")


def text(value, maximum, multiline=False):
    return (type(value) is str and len(value)<=maximum
            and all(c.isprintable() or (multiline and c in "\n\t") for c in value))


def day(value):
    if type(value) is not str or len(value)!=10:
        raise ProgramError("Дата: РРРР-ММ-ДД")
    result=date.fromisoformat(value)
    if not 2020<=result.year<=2099 or result.isoformat()!=value:
        raise ProgramError("Дата: 2020–2099, РРРР-ММ-ДД")
    return result


def clock(value):
    if type(value) is not str or len(value)!=5:
        raise ProgramError("Час: ГГ:ХХ")
    result=time.fromisoformat(value)
    if result.tzinfo is not None or result.isoformat(timespec="minutes")!=value:
        raise ProgramError("Час: ГГ:ХХ")
    return result


def ident(value):
    return type(value) is str and ID.fullmatch(value) is not None


def stamp(value):
    return type(value) is int and (value==0 or MIN_UTC<=value<=MAX_UTC)


def validate(state):
    if (type(state) is not dict or set(state)!={"lists","rows","date_time"}
            or type(state["lists"]) is not list or not 1<=len(state["lists"])<=MAX_LISTS
            or type(state["rows"]) is not list or len(state["rows"])>MAX_EVENTS):
        raise ProgramError("Некоректне сховище нагадувань")
    clock(state["date_time"])
    ids=set();names=set()
    for entry in state["lists"]:
        if (type(entry) is not dict or set(entry)!={"id","name"} or not ident(entry["id"])
                or entry["id"] in ids or not text(entry["name"],80) or not entry["name"].strip()
                or entry["name"].strip().casefold() in names):
            raise ProgramError("Некоректний список")
        ids.add(entry["id"]);names.add(entry["name"].strip().casefold())
    if INBOX not in ids or next(r["name"] for r in state["lists"] if r["id"]==INBOX)!="Нагадування":
        raise ProgramError("Немає типового списку")
    seen=set()
    for row in state["rows"]:
        if (type(row) is not dict or set(row)!={"id","list","title","note","date","time","anchor",
                "repeat","priority","done","last","snooze","rev"}
                or not ident(row["id"]) or row["id"] in seen or not ident(row["rev"])
                or not ident(row["list"]) or row["list"] not in ids
                or not text(row["title"],160) or not row["title"].strip()
                or not text(row["note"],2048,True) or row["repeat"] not in REPEAT
                or type(row["priority"]) is not int or not 0<=row["priority"]<=3
                or type(row["done"]) is not bool or not stamp(row["last"]) or not stamp(row["snooze"])
                or type(row["date"]) is not str or type(row["time"]) is not str
                or type(row["anchor"]) is not str):
            raise ProgramError("Некоректне нагадування")
        if row["date"]:
            d=day(row["date"]);anchor=day(row["anchor"])
            if anchor>d or (row["repeat"]=="none" and anchor!=d):
                raise ProgramError("Некоректна дата повторення")
            if row["time"]:clock(row["time"])
        elif row["time"] or row["anchor"] or row["repeat"]!="none" or row["last"] or row["snooze"]:
            raise ProgramError("Спочатку вкажіть дату")
        if row["done"] and (row["snooze"] or row["repeat"]!="none"):
            raise ProgramError("Некоректний стан виконання")
        seen.add(row["id"])
    return state


class RemindersStore:
    def __init__(self,home):self.home=Path(home)
    def load(self):
        try:
            with directory(self.home,PARTS) as fd:
                data,_=read_file(fd,NAME,MAX_FILE)
            return validate(json.loads(data,object_pairs_hook=unique_pairs))
        except FileNotFoundError:return empty()
    def save(self,state):
        data=json.dumps(validate(state),ensure_ascii=False,separators=(",",":"),allow_nan=False).encode()+b"\n"
        if len(data)>MAX_FILE:raise ProgramError("Файл нагадувань завеликий")
        with directory(self.home,PARTS,True) as fd:atomic_write(fd,NAME,data)


def new_row(list_id,title,note="",when="",at="",repeat="none",priority=0):
    return dict(id=uuid.uuid4().hex,list=list_id,title=title.strip(),note=note,
                date=when,time=at,anchor=when,repeat=repeat,priority=priority,
                done=False,last=0,snooze=0,rev=uuid.uuid4().hex)


def following(row,first,zone,date_time,after=None):
    """Preserve the original month/day anchor; skip gaps, first fold only."""
    base=day(row["anchor"])
    first=max(base,first)
    end=min(date(2099,12,31),first+timedelta(days=366*8))
    at=clock(row["time"] or date_time)
    for d in occurrence_days(base,first,end,row["repeat"]):
        try:utc=civil_stamp(datetime.combine(d,at),zone)
        except ProgramError:continue
        if MIN_UTC<=utc<=MAX_UTC and (after is None or utc>after):
            return d,utc
    return None


def due_stamp(row,zone,date_time):
    if zone is None or row["done"] or not row["date"]:return None
    if row["snooze"]:return row["snooze"]
    # A missing civil time is skipped for repeats (calendar semantics).
    d=day(row["date"])
    try:utc=civil_stamp(datetime.combine(d,clock(row["time"] or date_time)),zone)
    except ProgramError:
        item=following(row,d+timedelta(days=1),zone,date_time) if row["repeat"]!="none" else None
        return item[1] if item else None
    return utc if MIN_UTC<=utc<=MAX_UTC else None


def complete(row,zone,date_time,now):
    if row["done"]:
        return dict(row,done=False,last=0,snooze=0,rev=uuid.uuid4().hex)
    if row["repeat"]=="none":
        return dict(row,done=True,snooze=0,rev=uuid.uuid4().hex)
    if zone is None:raise ProgramError("Часовий пояс недоступний")
    # Advance beyond the effective occurrence and now; do not make a backlog
    # of completed occurrences. For date-only rows, advance beyond today too.
    effective=due_stamp(row,zone,date_time)
    d=day(row["date"])
    if effective is not None:d=max(d,datetime.fromtimestamp(effective,zone).date())
    first=max(d+timedelta(days=1),datetime.fromtimestamp(now,zone).date())
    item=following(row,first,zone,date_time,now)
    if item is None:raise ProgramError("Наступний термін поза підтримуваним діапазоном")
    return dict(row,date=item[0].isoformat(),last=0,snooze=0,rev=uuid.uuid4().hex)


def notice_action(row,rev,utc,key,zone,date_time,now):
    """An old notice cannot affect a changed/repeated/deleted occurrence."""
    if row["done"] or row["rev"]!=rev or row["last"]!=utc or not utc:return None
    if key=="done":return complete(row,zone,date_time,now)
    if key=="later":
        until=math.ceil(now+3600)
        if not MIN_UTC<=until<=MAX_UTC:raise ProgramError("Термін поза дозволеним діапазоном")
        return dict(row,snooze=until,last=0,rev=uuid.uuid4().hex)
    return None


def due_rows(state,after,before,zone):
    result=[]
    if zone is None or before<=after:return result
    for row in state["rows"]:
        utc=due_stamp(row,zone,state["date_time"])
        if utc is not None and not row["last"] and after<utc<=before:
            result.append((row,utc))
    return sorted(result,key=lambda pair:(pair[1],pair[0]["id"]))


def wake_entries(state,after,before,zone):
    # Only the current incomplete occurrence. The next one is materialized
    # by completion, unlike calendar events with automatic recurrence.
    return [(occurrence_id("r",row["id"],utc),utc) for row,utc in due_rows(state,after,before,zone)]


def scan_window(previous,previous_boot,now,boot):
    elapsed=now-previous
    if elapsed<0 or abs(elapsed-(boot-previous_boot))>5:return now-120,now
    if elapsed==0:return None
    return max(previous,now-120),now


def view_rows(state,selected,show_completed,now,zone):
    today=datetime.fromtimestamp(now,zone).date().isoformat()
    result=[]
    for row in state["rows"]:
        utc=due_stamp(row,zone,state["date_time"])
        effective=row["date"]
        if utc is not None:effective=datetime.fromtimestamp(utc,zone).date().isoformat()
        overdue=bool(not row["done"] and effective and
                     (effective<today or (utc is not None and utc<now)))
        if selected=="completed":
            match=row["done"]
        elif selected=="today":match=bool(effective and effective<=today)
        elif selected=="scheduled":match=bool(effective)
        elif selected=="all":match=True
        else:match=row["list"]==selected
        if not match or (row["done"] and selected!="completed" and not show_completed):continue
        display_time=datetime.fromtimestamp(utc,zone).strftime("%H:%M") if utc is not None else row["time"]
        result.append(dict(row,overdue=overdue,display_date=effective,display_time=display_time))
    return sorted(result,key=lambda r:(r["done"],r["display_date"] or "9999",r["display_time"],-r["priority"],r["id"]))


def list_rows(state,now,zone):
    return [dict(id=i,name=n,count=sum(not r["done"] for r in view_rows(state,i,True,now,zone)),smart=True)
            for i,n in zip(SMART,LABELS)] + [
        dict(entry,count=sum(not r["done"] and r["list"]==entry["id"] for r in state["rows"]),smart=False)
        for entry in state["lists"]]
