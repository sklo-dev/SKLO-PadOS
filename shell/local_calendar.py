# SPDX-License-Identifier: GPL-2.0-or-later
"""Small, bounded local calendar. JSON is the canonical store; ICS is import only."""
from calendar import monthrange
from datetime import date, datetime, timedelta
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
    return civil_stamp(naive, zone)

def civil_stamp(naive, zone):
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

def occurrence_days(base, first, end, repeat):
    if repeat == "none":
        if first <= base <= end:
            yield base
    elif repeat == "monthly":
        for month in range(first.year*12 + first.month-1, end.year*12 + end.month):
            year, index = divmod(month, 12)
            if base.day <= monthrange(year, index+1)[1]:
                day = date(year, index+1, base.day)
                if first <= day <= end:
                    yield day
    elif repeat == "yearly":
        for year in range(first.year, end.year+1):
            if base.day <= monthrange(year, base.month)[1]:
                day = base.replace(year=year)
                if first <= day <= end:
                    yield day
    else:
        stride = 1
        if repeat == "weekly":
            first += timedelta(days=(base.weekday()-first.weekday())%7)
            stride = 7
        for offset in range(0, (end-first).days+1, stride):
            yield first + timedelta(days=offset)

def instances(row,after,before,zone,limit=512):
    """UTC starts for a validated row in (after,before]; first fold."""
    if before<=after or zone is None: return []
    z=ZoneInfo(row["zone"]) if row["zone"] else zone
    base=datetime.fromisoformat(row["start"])
    first=max(base.date(),datetime.fromtimestamp(after,z).date())
    end=min(datetime.fromtimestamp(before,z).date(), first+timedelta(days=369))
    result=[]
    for day in occurrence_days(base.date(), first, end, row["repeat"]):
        try: stamp=civil_stamp(datetime.combine(day,base.time()),z)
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
        for stamp in instances(row,max(after,row["last"])+offset,before+offset,zone,per_event):
            result.append((row,stamp-offset))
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

def ics_time(value,params):
    if not re.fullmatch(r"\d{8}T\d{6}Z?",value) or value[13:15]!="00":
        raise ProgramError("Імпорт підтримує лише події з часом до хвилини")
    dt=datetime.strptime(value.rstrip("Z"),"%Y%m%dT%H%M%S")
    name = None
    date_time = False
    for param in params:
        if param == "VALUE=DATE-TIME" and not date_time:
            date_time = True
        elif param.startswith("TZID=") and name is None:
            name = param[5:]
            if name.startswith('"') and name.endswith('"'):
                name = name[1:-1]
            try: ZoneInfo(name)
            except (ValueError,KeyError,OSError): raise ProgramError("Невідомий TZID") from None
        else:
            raise ProgramError("Непідтримуваний формат часу")
    if value.endswith("Z"):
        if name is not None: raise ProgramError("Суперечливий пояс")
        name = "UTC"
    return dt.isoformat(timespec="minutes"), name or ""

def ics_repeat(rule, start):
    fields = {}
    for part in rule.split(";"):
        key, sep, value = part.partition("=")
        if not sep or key in fields:
            raise ProgramError("Непідтримуване повторення ICS")
        fields[key] = value
    repeat = fields.pop("FREQ", "").lower()
    interval = fields.pop("INTERVAL", "1")
    if repeat == "weekly":
        weekdays = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
        weekday = weekdays[datetime.fromisoformat(start).weekday()]
        if fields.get("BYDAY") == weekday:
            fields.pop("BYDAY")
    if repeat not in REPEAT[1:] or interval != "1" or fields:
        raise ProgramError("Непідтримуване повторення ICS")
    return repeat

def import_ics(data,zone):
    """Strict small subset. Reject unsupported recurrence/time instead of silently shifting."""
    if len(data)>MAX_FILE: raise ProgramError("Файл ICS завеликий")
    text=data.decode("utf-8-sig").replace("\r\n", "\n")
    if re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", text):
        raise ProgramError("Недозволений керівний символ ICS")
    lines=re.sub(r"\n[ \t]","",text).rstrip("\n").split("\n")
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
            start,name=ics_time(*fields["DTSTART"])
            repeat="none"
            if "RRULE" in fields:
                repeat=ics_repeat(fields["RRULE"][0], start)
            minutes=60
            if "DTEND" in fields:
                finish,fz=ics_time(*fields["DTEND"])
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
