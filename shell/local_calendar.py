# SPDX-License-Identifier: GPL-2.0-or-later
"""Small, bounded local calendar. JSON is the canonical store; ICS is import only."""
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import re
import uuid
from builtin_programs import ProgramError, directory, atomic_write, read_file, unique_pairs

MAX_EVENTS=256
MAX_FILE=512*1024
PARTS=(".local","share","sklo-calendar")
NAME="events.json"
REPEAT=("none","daily","weekly","monthly","yearly")
ID=re.compile(r"[0-9a-f]{32}\Z")

def local_stamp(value,zone):
    naive=datetime.fromisoformat(value)
    if naive.tzinfo is not None:
        raise ProgramError("Потрібен місцевий час")
    aware=naive.replace(tzinfo=zone,fold=0)
    stamp=int(aware.timestamp())
    if datetime.fromtimestamp(stamp,zone).replace(tzinfo=None)!=naive:
        raise ProgramError("Такого місцевого часу немає")
    return stamp

def validate(row):
    if (type(row) is not dict or row.keys()!={"id","title","start","minutes","repeat","reminder","last","zone"}
            or type(row["id"]) is not str or not ID.fullmatch(row["id"])
            or type(row["title"]) is not str or not row["title"].strip() or len(row["title"])>160
            or not row["title"].isprintable()
            or row["repeat"] not in REPEAT
            or type(row["minutes"]) is not int or not 1<=row["minutes"]<=1440
            or type(row["reminder"]) is not int or not -1<=row["reminder"]<=10080
            or type(row["last"]) is not int or not 0<=row["last"]<=4102444800
            or type(row["zone"]) is not str or len(row["zone"])>255
            or type(row["start"]) is not str or len(row["start"])!=16):
        raise ProgramError("Некоректна подія")
    dt=datetime.fromisoformat(row["start"])
    if dt.tzinfo is not None or not 2020<=dt.year<=2099 or dt.isoformat(timespec="minutes")!=row["start"]:
        raise ProgramError("Некоректний час події")
    if row["zone"]:
        try: ZoneInfo(row["zone"])
        except (ValueError,KeyError,OSError): raise ProgramError("Невідомий часовий пояс") from None
    return row

def validate_rows(rows):
    if type(rows) is not list or len(rows)>MAX_EVENTS:
        raise ProgramError("Межа: 256 подій")
    for row in rows: validate(row)
    if len({r["id"] for r in rows})!=len(rows):
        raise ProgramError("Повторна подія")
    return rows

class CalendarStore:
    def __init__(self,home): self.home=Path(home)
    def load(self):
        try:
            with directory(self.home,PARTS) as fd:
                data,_=read_file(fd,NAME,MAX_FILE)
            return validate_rows(json.loads(data,object_pairs_hook=unique_pairs))
        except FileNotFoundError: return []
    def save(self,rows):
        data=json.dumps(validate_rows(rows),ensure_ascii=False,separators=(",",":")).encode()+b"\n"
        if len(data)>MAX_FILE: raise ProgramError("Файл подій завеликий")
        with directory(self.home,PARTS,True) as fd:
            atomic_write(fd,NAME,data)

def event(title,start,minutes=60,repeat="none",reminder=10,zone=""):
    return validate(dict(id=uuid.uuid4().hex,title=title.strip(),start=start,
                         minutes=minutes,repeat=repeat,reminder=reminder,last=0,zone=zone))

def occurs(base,day,repeat):
    if day<base: return False
    if repeat=="none": return day==base
    if repeat=="daily": return True
    if repeat=="weekly": return day.weekday()==base.weekday()
    if repeat=="monthly": return day.day==base.day
    return day.month==base.month and day.day==base.day

def instances(row,after,before,zone,limit=512):
    """UTC starts in (after,before]; missing spring times skipped, first fold."""
    validate(row)
    if before<=after or zone is None: return []
    z=ZoneInfo(row["zone"]) if row["zone"] else zone
    base=datetime.fromisoformat(row["start"])
    first=max(base.date(),datetime.fromtimestamp(after,z).date())
    end=datetime.fromtimestamp(before,z).date()
    result=[]
    # caller horizons bounded to <= 368 days; one-shot lookup never scans years
    if row["repeat"]=="none":
        first=end=base.date()
    repeat=row["repeat"]
    if repeat=="weekly":
        first+=timedelta(days=(base.weekday()-first.weekday())%7)
    stride=7 if repeat=="weekly" else 1
    for i in range(0,min(370,max(0,(end-first).days+1)),stride):
        day=first+timedelta(days=i)
        if not occurs(base.date(),day,repeat): continue
        try: stamp=local_stamp(datetime.combine(day,base.time()).isoformat(timespec="minutes"),z)
        except ProgramError: continue
        if after<stamp<=before:
            result.append(stamp)
            if len(result)>=limit: break
    return result

def reminders(rows,after,before,zone,per_event=3):
    result=[]
    for row in rows:
        if row["reminder"]<0: continue
        offset=row["reminder"]*60
        for stamp in instances(row,after+offset,before+offset,zone,per_event):
            due=stamp-offset
            if due>row["last"]:
                result.append((row,due))
    return sorted(result,key=lambda p:(p[1],p[0]["id"]))

def visible_events(rows,day,days,zone):
    if zone is None: return []
    start=int(datetime.combine(day,datetime.min.time(),zone).timestamp())
    end=int(datetime.combine(day+timedelta(days=days),datetime.min.time(),zone).timestamp())
    output=[]
    for row in rows:
        for stamp in instances(row,start-86401,end-1,zone):
            if stamp+row["minutes"]*60<=start: continue
            local=datetime.fromtimestamp(stamp,zone)
            output.append(dict(id=row["id"],title=row["title"],date=local.date().isoformat(),
                               time=local.strftime("%H:%M"),utc=stamp,minutes=row["minutes"],
                               repeat=row["repeat"],reminder=row["reminder"],start=row["start"],zone=row["zone"]))
    return sorted(output,key=lambda r:(r["utc"],r["id"]))

def ics_text(value):
    return re.sub(r"\\([nN,;\\])",lambda m:" " if m[1].lower()=="n" else m[1],value)

def ics_time(value,params,zone):
    if not re.fullmatch(r"\d{8}T\d{6}Z?",value) or value[13:15]!="00":
        raise ProgramError("Імпорт підтримує лише події з часом до хвилини")
    dt=datetime.strptime(value.rstrip("Z"),"%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        if params: raise ProgramError("Суперечливий пояс")
        return dt.isoformat(timespec="minutes"),"UTC"
    if not params: return dt.isoformat(timespec="minutes"),""
    if len(params)!=1 or not params[0].startswith("TZID="):
        raise ProgramError("Непідтримуваний формат часу")
    name=params[0][5:]
    try: ZoneInfo(name)
    except (ValueError,KeyError,OSError): raise ProgramError("Невідомий TZID") from None
    return dt.isoformat(timespec="minutes"),name

def import_ics(data,zone):
    """Strict small subset. Reject unsupported recurrence/time instead of silently shifting."""
    if len(data)>MAX_FILE: raise ProgramError("Файл ICS завеликий")
    text=data.decode("utf-8-sig")
    lines=re.sub(r"\r?\n[ \t]","",text).splitlines()
    if not lines or lines[0]!="BEGIN:VCALENDAR" or lines[-1]!="END:VCALENDAR":
        raise ProgramError("Некоректний VCALENDAR")
    result=[]; fields=None; nested=[]; top=[]
    for line in lines[1:-1]:
        if len(line)>8192: raise ProgramError("Рядок ICS завеликий")
        if line=="BEGIN:VEVENT":
            if fields is not None or nested or top: raise ProgramError("Некоректна подія")
            fields={}; continue
        if line=="END:VEVENT":
            if fields is None or nested: raise ProgramError("Некоректна подія")
            if "DTSTART" not in fields or "SUMMARY" not in fields:
                raise ProgramError("Немає часу або назви")
            start,name=ics_time(*fields["DTSTART"],zone)
            repeat="none"
            if "RRULE" in fields:
                rule=fields["RRULE"][0]
                match=re.fullmatch(r"FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)(?:;INTERVAL=1)?",rule)
                if not match: raise ProgramError("Непідтримуване повторення ICS")
                repeat=match[1].lower()
            minutes=60
            if "DTEND" in fields:
                finish,fz=ics_time(*fields["DTEND"],zone)
                if fz!=name: raise ProgramError("Різні пояси початку й кінця")
                minutes=int((datetime.fromisoformat(finish)-datetime.fromisoformat(start)).total_seconds()//60)
            row=event(ics_text(fields["SUMMARY"][0]),start,minutes,repeat,-1,name)
            if zone is None and not name:raise ProgramError("Часовий пояс недоступний")
            local_stamp(start,ZoneInfo(name) if name else zone)
            result.append(row)
            if len(result)>MAX_EVENTS: raise ProgramError("Забагато подій")
            fields=None; continue
        if fields is None:
            if line.startswith("BEGIN:"):
                name=line[6:]
                if (not top and name!="VTIMEZONE") or (top and (top!=["VTIMEZONE"] or name not in ("STANDARD","DAYLIGHT"))):
                    raise ProgramError("Непідтримуваний компонент ICS")
                top.append(name)
            elif line.startswith("END:"):
                if not top or top.pop()!=line[4:]:raise ProgramError("Некоректний ICS")
            elif ":" not in line:raise ProgramError("Некоректний рядок ICS")
            continue
        if line.startswith("BEGIN:"):
            if nested or line!="BEGIN:VALARM":raise ProgramError("Непідтримуваний компонент події")
            nested.append("VALARM");continue
        if line.startswith("END:"):
            if not nested or nested.pop()!=line[4:]:raise ProgramError("Некоректний ICS")
            continue
        if nested: continue
        key,sep,value=line.partition(":")
        if not sep: raise ProgramError("Некоректний рядок ICS")
        name,*params=key.split(";")
        if name in ("RDATE","EXDATE","EXRULE","RECURRENCE-ID","DURATION") or (name=="STATUS" and value=="CANCELLED"):
            raise ProgramError("Непідтримувана властивість ICS")
        if name in ("DTSTART","DTEND","SUMMARY","RRULE"):
            if name in fields: raise ProgramError("Повторна властивість ICS")
            fields[name]=(value,params)
    if fields is not None or nested or top or not result: raise ProgramError("Немає повних подій ICS")
    return validate_rows(result)
