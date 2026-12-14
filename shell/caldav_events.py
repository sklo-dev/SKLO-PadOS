# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded read-only ICS expansion. The strict local file importer is unchanged."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import hashlib
import re
from builtin_programs import ProgramError
from local_calendar import ics_text, ics_time, ics_repeat, occurrence_days, civil_stamp
from caldav_client import CalDAVError, clean_label

MAX_OCCURRENCES = 2048
MAX_COMPONENTS = 2048
MAX_RESOURCE = 512*1024
MAX_SPAN = 366


class BrokenResource(CalDAVError):
    """A malformed calendar object must not replace the previous snapshot."""

    def __init__(self):
        super().__init__("Пошкоджений ресурс ICS; кеш збережено")


class UnsupportedEvent(ValueError):
    """A valid or unclassified feature outside the supported subset."""


@dataclass
class ParseCounts:
    total: int = 0
    broken: int = 0
    unsupported: int = 0


TOKEN=re.compile(r"[A-Za-z0-9-]+\Z")


def content_line(line):
    # A colon inside a quoted parameter is not the value separator.
    if len(line)>8192 or any((ord(c)<32 and c!="\t") or 127<=ord(c)<160 for c in line):
        raise BrokenResource()
    quoted=False
    for i,c in enumerate(line):
        if c=='"':
            quoted=not quoted
        elif c==":" and not quoted:
            key,value=line[:i],line[i+1:]
            parts=[]
            begin=0
            for j,char in enumerate(key):
                if char=='"':
                    quoted=not quoted
                elif char==";" and not quoted:
                    parts.append(key[begin:j])
                    begin=j+1
            parts.append(key[begin:])
            name,*params=parts
            if not TOKEN.fullmatch(name):
                raise BrokenResource()
            for param in params:
                key,sep,_=param.partition("=")
                if not sep or not TOKEN.fullmatch(key):
                    raise BrokenResource()
            return name.upper(),params,value
    raise BrokenResource()


def components(text):
    if not isinstance(text,str) or len(text.encode("utf-8")) > MAX_RESOURCE:
        raise BrokenResource()
    lines = re.sub(r"\n[ \t]", "", text.replace("\r\n","\n")).strip("\n").split("\n")
    if len(lines)<2 or lines[0].upper()!="BEGIN:VCALENDAR" or lines[-1].upper()!="END:VCALENDAR":
        raise BrokenResource()
    events=[]
    current=None
    stack=["VCALENDAR"]
    for line in lines[1:-1]:
        name,params,value=content_line(line)
        if name=="BEGIN":
            kind=value.upper()
            if params or not TOKEN.fullmatch(kind) or kind=="VCALENDAR" or len(stack)>=24:
                raise BrokenResource()
            if kind=="VEVENT":
                if stack!=["VCALENDAR"]:
                    raise BrokenResource()
                current=[]
            elif current is not None:
                current.append(line)
            stack.append(kind)
        elif name=="END":
            kind=value.upper()
            if params or len(stack)<2 or stack[-1]!=kind:
                raise BrokenResource()
            stack.pop()
            if kind=="VEVENT":
                events.append(current)
                current=None
                if len(events)>MAX_COMPONENTS:
                    raise BrokenResource()
            elif current is not None:
                current.append(line)
        elif current is not None:
            current.append(line)
    if stack!=["VCALENDAR"] or current is not None or not events:
        raise BrokenResource()
    return events


def validate_date_value(value):
    # Validate the basic RFC 5545 value independently of TZID support.
    # Leap seconds are valid syntax, but our subset cannot represent them.
    try:
        if not re.fullmatch(r"[0-9]{8}(?:T[0-9]{6}Z?)?",value):
            raise ValueError
        date(int(value[:4]),int(value[4:6]),int(value[6:8]))
        if len(value)>8:
            hour,minute,second=int(value[9:11]),int(value[11:13]),int(value[13:15])
            if hour>23 or minute>59 or second>60:
                raise ValueError
    except ValueError:
        raise BrokenResource() from None


def fields(lines):
    result={}
    depth=0
    unsupported=False
    for line in lines:
        name,params,value=content_line(line)
        if name=="BEGIN":
            if depth==0 and value.upper()!="VALARM":
                unsupported=True
            depth+=1
            continue
        if name=="END":
            depth-=1
            continue
        if depth:
            continue
        if name in ("UID","DTSTART","DTEND","SUMMARY","RRULE","EXDATE","RDATE","EXRULE",
                    "RECURRENCE-ID","STATUS","DURATION"):
            result.setdefault(name,[]).append((value,params))
    for key,values in result.items():
        if key not in ("EXDATE","RDATE","EXRULE") and len(values)!=1:
            raise BrokenResource()
    if not result.get("UID") or not result["UID"][0][0].strip() or not result.get("DTSTART"):
        raise BrokenResource()
    for key in ("DTSTART","DTEND","RECURRENCE-ID","EXDATE"):
        for value,_ in result.get(key,[]):
            for item in value.split(",") if key=="EXDATE" else (value,):
                validate_date_value(item)
    return result,unsupported


def time_value(value, params, zone):
    # DATE is civil, not an instant; UTC/TZID are preserved as instants.
    normalized=[]
    for param in params:
        key,sep,val=param.partition("=")
        key=key.upper()
        if key.startswith("X-"):
            continue
        normalized.append(key+sep+(val.upper() if key=="VALUE" else val))
    params=normalized
    if re.fullmatch(r"[0-9]{8}",value):
        if params not in ([],["VALUE=DATE"]):
            raise UnsupportedEvent
        return datetime.strptime(value,"%Y%m%d").date()
    if "VALUE=DATE" in params:
        raise ValueError
    if not re.fullmatch(r"\d{8}T\d{6}Z?",value):
        raise ValueError
    # Reuse the local parser for strict TZID validation; allow seconds.
    rounded=value[:13]+"00"+value[15:]
    try:
        civil,name=ics_time(rounded,params)
    except ProgramError as error:
        if str(error)=="Суперечливий пояс":
            raise ValueError from None
        raise UnsupportedEvent from None
    if value[13:15]=="60":
        raise UnsupportedEvent
    naive=datetime.fromisoformat(civil).replace(second=int(value[13:15]))
    z=ZoneInfo(name) if name else zone
    if z is None:
        raise ValueError
    try:
        civil_stamp(naive,z)
    except ProgramError:
        raise UnsupportedEvent from None
    return naive.replace(tzinfo=z,fold=0)


def is_day(value):
    return type(value) is date


def instant(value, zone):
    return int(datetime.combine(value,datetime.min.time(),zone).timestamp()) if is_day(value) else int(value.timestamp())


def expand(f, uid, start, end, zone, budget, label_filter):
    if "DURATION" in f and "DTEND" in f:
        raise ValueError
    if any(k in f for k in ("RDATE","EXRULE","RECURRENCE-ID","DURATION")):
        raise UnsupportedEvent
    if f.get("STATUS",[("",[])])[0][0].upper()=="CANCELLED":
        return []
    base=time_value(*f["DTSTART"][0],zone)
    allday=is_day(base)
    if "DTEND" in f:
        finish=time_value(*f["DTEND"][0],zone)
        if is_day(finish)!=allday:
            raise ValueError
    else:
        finish=base+timedelta(days=1) if allday else base
    duration=(finish-base).days if allday else instant(finish,zone)-instant(base,zone)
    if (allday and duration<1) or (not allday and duration<0):
        raise ValueError
    if duration>MAX_SPAN*(1 if allday else 86400):
        raise UnsupportedEvent
    base_day=base if allday else base.date()
    rule=f.get("RRULE",[("",[])])[0]
    repeat="none"
    until=None
    count=None
    if "RRULE" in f:
        if not rule[0] or rule[1]:
            raise ValueError
        parts=rule[0].split(";")
        remaining=[]
        seen=set()
        for part in parts:
            k,sep,v=part.partition("=")
            k=k.upper()
            if not sep or not k or not v or k in seen:
                raise ValueError
            seen.add(k)
            if k=="FREQ":
                v=v.upper()
                if v not in ("SECONDLY","MINUTELY","HOURLY","DAILY","WEEKLY","MONTHLY","YEARLY"):
                    raise ValueError
            if k=="INTERVAL" and (not v.isascii() or not v.isdecimal() or not v.strip("0")):
                raise ValueError
            if k=="COUNT":
                if not v.isascii() or not v.isdecimal() or not v.strip("0"):
                    raise ValueError
                if len(v.lstrip("0"))>6:
                    raise UnsupportedEvent
                count=int(v.lstrip("0"))
            elif k=="UNTIL":
                if until is not None:
                    raise ValueError
                until=time_value(v,["VALUE=DATE"] if len(v)==8 else [],base.tzinfo if not allday else zone)
                if is_day(until)!=allday:
                    raise ValueError
            else:
                remaining.append(k+"="+v)
        if "FREQ" not in seen or count is not None and until is not None:
            raise ValueError
        try:
            repeat=ics_repeat(";".join(remaining),base_day.isoformat()+"T00:00")
        except ProgramError:
            raise UnsupportedEvent from None
    excluded=set()
    for val,params in f.get("EXDATE",[]):
        for item in val.split(","):
            x=time_value(item,params,base.tzinfo if not allday else zone)
            if is_day(x)!=allday:
                raise ValueError
            excluded.add(x if allday else instant(x,zone))
            if len(excluded)>2048:
                raise UnsupportedEvent
    label=label_filter(ics_text(f.get("SUMMARY",[("",[])])[0][0]))
    z=zone if allday else base.tzinfo
    first=max(base_day,datetime.fromtimestamp(start,z).date()-timedelta(days=MAX_SPAN))
    last=datetime.fromtimestamp(end,z).date()+timedelta(days=1)
    if count is not None:
        # Count from the actual series start; never enumerate unbounded history.
        if (last-base_day).days>40000:
            raise UnsupportedEvent
        first=base_day
    rows=[]
    valid_count=0
    for index,d in enumerate(occurrence_days(base_day,first,last,repeat)):
        if index%64==0:
            budget.remaining()
        if count is not None and valid_count>=count:
            break
        if allday:
            value=d
            key=d
            a=instant(d,zone)
            b=instant(d+timedelta(days=duration),zone)
        else:
            naive=datetime.combine(d,base.time())
            try:
                a=civil_stamp(naive,z)
            except ValueError:
                continue
            value=datetime.fromtimestamp(a,z)
            key=a
            b=a+duration
        if until is not None and (value>until if allday else a>instant(until,zone)):
            break
        # RFC 5545: nonexistent local times do not consume COUNT; valid
        # occurrences excluded by EXDATE or the display horizon still do.
        valid_count+=1
        if key in excluded or a>=end or max(a+1,b)<=start:
            continue
        ident=hashlib.sha256((uid+"|"+str(key)).encode("utf-8")).hexdigest()
        rows.append(dict(id=ident,title=label,utc=a,end=b,
                         day=d.isoformat() if allday else "",
                         endDay=(d+timedelta(days=duration)).isoformat() if allday else ""))
        if len(rows)>MAX_OCCURRENCES:
            raise UnsupportedEvent
    return rows


def parse_resources(resources,start,end,zone,budget,label_filter=lambda v:clean_label(v,"Без назви")):
    output=[]
    counts=ParseCounts()
    by_uid={}
    for resource in resources:
        budget.remaining()
        try:
            events=components(resource)
        except UnicodeError:
            raise BrokenResource() from None
        for lines in events:
            f,unsupported=fields(lines)
            uid=f["UID"][0][0]
            # Overrides are not supported. Reject the entire affected series,
            # even if its master is in another resource, to avoid false dates.
            by_uid.setdefault(uid,[]).append((f,unsupported))
            counts.total+=1
            if counts.total>MAX_COMPONENTS:
                raise CalDAVError("Забагато подій календаря")
    for uid,events in by_uid.items():
        budget.remaining()
        if len(events)!=1:
            counts.unsupported+=len(events)
            continue
        f,unsupported=events[0]
        if unsupported or len(uid)>1024:
            counts.unsupported+=1
            continue
        try:
            output.extend(expand(f,uid,start,end,zone,budget,label_filter))
        except CalDAVError:
            raise
        except UnsupportedEvent:
            counts.unsupported+=1
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            counts.broken+=1
        if len(output)>MAX_OCCURRENCES:
            raise CalDAVError("Забагато входжень подій; збережено попередній кеш")
    return sorted(output,key=lambda r:(r["utc"],r["id"])),counts


def visible(rows,day,days,zone,name,color):
    if zone is None:
        return []
    last=day+timedelta(days=days)
    a=instant(day,zone)
    b=instant(last,zone)
    output=[]
    for row in rows:
        allday=bool(row["day"])
        if allday:
            first=date.fromisoformat(row["day"])
            finish=date.fromisoformat(row["endDay"])
            if first>=last or finish<=day:
                continue
            stamp=instant(max(first,day),zone)
            local=datetime.fromtimestamp(stamp,zone)
        else:
            if row["utc"]>=b or max(row["utc"]+1,row["end"])<=a:
                continue
            stamp=max(row["utc"],a)
            local=datetime.fromtimestamp(stamp,zone)
        output.append(dict(id="caldav-"+row["id"],title=row["title"],date=local.date().isoformat(),
                           time=local.strftime("%H:%M"),utc=stamp,minutes=max(1,(row["end"]-row["utc"]+59)//60),
                           repeat="none",reminder=-1,start=local.isoformat(timespec="minutes")[:16],
                           zone="",readonly=True,allDay=allday,calendar=name,color=color))
    return output


def mark_days(rows, day, days, zone):
    if zone is None:
        return set()
    last=day+timedelta(days=days)
    marks=set()
    for row in rows:
        if row["day"]:
            first=date.fromisoformat(row["day"])
            finish=date.fromisoformat(row["endDay"])
        else:
            first=datetime.fromtimestamp(row["utc"],zone).date()
            finish=datetime.fromtimestamp(max(row["utc"],row["end"]-1),zone).date()+timedelta(days=1)
        first=max(first,day)
        finish=min(finish,last)
        for offset in range(max(0,(finish-first).days)):
            marks.add((first+timedelta(days=offset)).isoformat())
        if len(marks)==days:
            break
    return marks
