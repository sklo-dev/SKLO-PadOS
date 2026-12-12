# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded read-only ICS expansion. The strict local file importer is unchanged."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import hashlib
import re
from local_calendar import ics_text, ics_time, ics_repeat, occurrence_days, civil_stamp
from caldav_client import CalDAVError, clean_label

MAX_OCCURRENCES = 2048
MAX_COMPONENTS = 2048
MAX_RESOURCE = 512*1024
MAX_SPAN = 366


def components(text):
    if len(text.encode("utf-8")) > MAX_RESOURCE:
        raise ValueError
    lines = re.sub(r"\n[ \t]", "", text.replace("\r\n","\n")).strip("\n").split("\n")
    if not lines or lines[0].upper()!="BEGIN:VCALENDAR" or lines[-1].upper()!="END:VCALENDAR":
        raise ValueError
    # Isolate events so an unsupported event doesn't poison its neighbors.
    events=[]
    current=None
    for line in lines[1:-1]:
        upper=line.upper()
        if upper=="BEGIN:VEVENT":
            if current is not None:
                events.append(None)
            current=[]
        elif upper=="END:VEVENT":
            events.append(current)
            current=None
        elif current is not None:
            current.append(line)
        if len(events)>MAX_COMPONENTS:
            raise ValueError
    if current is not None:
        events.append(None)
    if not events:
        raise ValueError
    return events


def fields(lines):
    if lines is None:
        raise ValueError
    result={}
    alarm=False
    for line in lines:
        if len(line)>8192 or any(ord(c)<32 or 127<=ord(c)<160 for c in line):
            raise ValueError
        if line.upper()=="BEGIN:VALARM" and not alarm:
            alarm=True
            continue
        if line.upper()=="END:VALARM" and alarm:
            alarm=False
            continue
        if line.upper().startswith(("BEGIN:","END:")):
            raise ValueError
        if alarm:
            continue
        key,sep,value=line.partition(":")
        if not sep:
            raise ValueError
        name,*params=key.split(";")
        name=name.upper()
        if name in ("UID","DTSTART","DTEND","SUMMARY","RRULE","EXDATE","RDATE","EXRULE",
                    "RECURRENCE-ID","STATUS","DURATION"):
            result.setdefault(name,[]).append((value,params))
    if alarm:
        raise ValueError
    for key,values in result.items():
        if key!="EXDATE" and len(values)!=1:
            raise ValueError
    if any(k in result for k in ("RDATE","EXRULE","RECURRENCE-ID","DURATION")):
        raise ValueError
    return result


def time_value(value, params, zone):
    # DATE is civil, not an instant; UTC/TZID are preserved as instants.
    params=[p.partition("=")[0].upper()+"="+p.partition("=")[2] if "=" in p else p for p in params]
    if params==["VALUE=DATE"] or (not params and re.fullmatch(r"\d{8}",value)):
        return datetime.strptime(value,"%Y%m%d").date()
    if not re.fullmatch(r"\d{8}T\d{6}Z?",value):
        raise ValueError
    # Reuse the local parser for strict TZID validation; allow seconds.
    rounded=value[:13]+"00"+value[15:]
    civil,name=ics_time(rounded,params)
    naive=datetime.fromisoformat(civil).replace(second=int(value[13:15]))
    z=ZoneInfo(name) if name else zone
    if z is None:
        raise ValueError
    civil_stamp(naive,z)
    return naive.replace(tzinfo=z,fold=0)


def is_day(value):
    return type(value) is date


def instant(value, zone):
    return int(datetime.combine(value,datetime.min.time(),zone).timestamp()) if is_day(value) else int(value.timestamp())


def expand(lines, uid, start, end, zone, budget, label_filter):
    f=fields(lines)
    if f.get("STATUS",[("",[])])[0][0].upper()=="CANCELLED":
        return []
    if not all(k in f for k in ("UID","DTSTART")) or not uid:
        raise ValueError
    base=time_value(*f["DTSTART"][0],zone)
    allday=is_day(base)
    if "DTEND" in f:
        finish=time_value(*f["DTEND"][0],zone)
        if is_day(finish)!=allday:
            raise ValueError
    else:
        finish=base+timedelta(days=1) if allday else base
    duration=(finish-base).days if allday else instant(finish,zone)-instant(base,zone)
    if (allday and not 1<=duration<=MAX_SPAN) or (not allday and not 0<=duration<=MAX_SPAN*86400):
        raise ValueError
    base_day=base if allday else base.date()
    rule=f.get("RRULE",[("",[])])[0]
    repeat="none"
    until=None
    count=None
    if rule[0]:
        if rule[1]:
            raise ValueError
        parts=rule[0].split(";")
        remaining=[]
        for part in parts:
            k,sep,v=part.partition("=")
            if not sep:
                raise ValueError
            if k=="COUNT":
                if count is not None or not re.fullmatch(r"[1-9]\d{0,5}",v):
                    raise ValueError
                count=int(v)
            elif k=="UNTIL":
                if until is not None:
                    raise ValueError
                until=time_value(v,["VALUE=DATE"] if len(v)==8 else [],base.tzinfo if not allday else zone)
                if is_day(until)!=allday:
                    raise ValueError
            else:
                remaining.append(part)
        if count is not None and until is not None:
            raise ValueError
        repeat=ics_repeat(";".join(remaining),base_day.isoformat()+"T00:00")
    excluded=set()
    for val,params in f.get("EXDATE",[]):
        for item in val.split(","):
            x=time_value(item,params,base.tzinfo if not allday else zone)
            if is_day(x)!=allday:
                raise ValueError
            excluded.add(x if allday else instant(x,zone))
            if len(excluded)>2048:
                raise ValueError
    label=label_filter(ics_text(f.get("SUMMARY",[("",[])])[0][0]))
    z=zone if allday else base.tzinfo
    first=max(base_day,datetime.fromtimestamp(start,z).date()-timedelta(days=MAX_SPAN))
    last=datetime.fromtimestamp(end,z).date()+timedelta(days=1)
    if count is not None:
        # Count from the actual series start; never enumerate unbounded history.
        if (last-base_day).days>40000:
            raise ValueError
        first=base_day
    rows=[]
    for index,d in enumerate(occurrence_days(base_day,first,last,repeat)):
        if index%64==0:
            budget.remaining()
        if count is not None and index>=count:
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
        if key in excluded or a>=end or max(a+1,b)<=start:
            continue
        ident=hashlib.sha256((uid+"|"+str(key)).encode("utf-8")).hexdigest()
        rows.append(dict(id=ident,title=label,utc=a,end=b,
                         day=d.isoformat() if allday else "",
                         endDay=(d+timedelta(days=duration)).isoformat() if allday else ""))
        if len(rows)>MAX_OCCURRENCES:
            raise ValueError
    return rows


def parse_resources(resources,start,end,zone,budget,label_filter=lambda v:clean_label(v,"Без назви")):
    output=[]
    skipped=0
    by_uid={}
    for resource in resources:
        budget.remaining()
        try:
            events=components(resource)
        except (ValueError,UnicodeError):
            skipped+=1
            continue
        for lines in events:
            # Overrides are not supported. Reject the entire affected series,
            # even if its master is in another resource, to avoid false dates.
            uids=[l[4:] for l in lines or [] if l.upper().startswith("UID:")]
            if len(uids)!=1 or not uids[0] or len(uids[0])>1024:
                skipped+=1
                continue
            by_uid.setdefault(uids[0],[]).append(lines)
            if sum(map(len,by_uid.values()))>MAX_COMPONENTS:
                raise CalDAVError("Забагато подій календаря")
    for uid,events in by_uid.items():
        budget.remaining()
        if len(events)!=1:
            skipped+=len(events)
            continue
        try:
            output.extend(expand(events[0],uid,start,end,zone,budget,label_filter))
        except CalDAVError:
            raise
        except (ValueError,TypeError,KeyError,OverflowError,OSError):
            skipped+=1
        if len(output)>MAX_OCCURRENCES:
            raise CalDAVError("Забагато входжень подій; збережено попередній кеш")
    return sorted(output,key=lambda r:(r["utc"],r["id"])),skipped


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
