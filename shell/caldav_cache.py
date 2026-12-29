# SPDX-License-Identifier: GPL-2.0-or-later
"""Private atomic snapshots. Never accepts account URL, login or password."""
import json
import os
import re
from pathlib import Path
from datetime import date
from builtin_programs import directory, read_file, atomic_write, unique_pairs, check_file
from caldav_client import CalDAVError, MAX_CALENDARS
from caldav_events import MAX_OCCURRENCES

PARTS=(".local","share","sklo-calendar","caldav")
MAX_ACCOUNTS=8
MAX_SELECTED=8
MAX_INDEX=512*1024
MAX_SNAPSHOT=2*1024*1024
ACCOUNT=re.compile(r"[0-9a-f]{32}\Z")
CALENDAR=re.compile(r"[0-9a-f]{64}\Z")
COLOR=re.compile(r"#[a-fA-F0-9]{6}\Z")
PROVIDERS=("icloud","caldav")


def good_text(value):
    return type(value) is str and 0<len(value)<=160 and value.isprintable()


def stamp(value):
    return type(value) is int and -2208988800<=value<=4133980800


def valid_index(data):
    if type(data) is not list or len(data)>MAX_ACCOUNTS:
        raise ValueError
    seen=set()
    selected=0
    for account in data:
        if (type(account) is not dict or set(account)!={"id","provider","calendars"}
                or type(account["id"]) is not str or not ACCOUNT.fullmatch(account["id"])
                or account["id"] in seen or account["provider"] not in PROVIDERS
                or type(account["calendars"]) is not list or len(account["calendars"])>MAX_CALENDARS):
            raise ValueError
        seen.add(account["id"])
        ids=set()
        for cal in account["calendars"]:
            if (type(cal) is not dict or set(cal)!={"id","name","color","selected"}
                    or type(cal["id"]) is not str or not CALENDAR.fullmatch(cal["id"])
                    or cal["id"] in ids or not good_text(cal["name"])
                    or type(cal["color"]) is not str or not COLOR.fullmatch(cal["color"])
                    or type(cal["selected"]) is not bool):
                raise ValueError
            ids.add(cal["id"])
            selected+=cal["selected"]
    if selected>MAX_SELECTED:
        raise ValueError
    return data


def valid_snapshot(data):
    if (type(data) is not dict or set(data) not in ({"updated","skipped","rows"},
            {"updated","skipped","rows","broken","unsupported"})
            or not stamp(data["updated"]) or type(data["skipped"]) is not int
            or not 0<=data["skipped"]<=4096 or type(data["rows"]) is not list
            or len(data["rows"])>MAX_OCCURRENCES):
        raise ValueError
    if "broken" in data:
        if (any(type(data[k]) is not int or not 0<=data[k]<=4096 for k in ("broken","unsupported"))
                or data["broken"]+data["unsupported"]!=data["skipped"]):
            raise ValueError
    seen=set()
    for row in data["rows"]:
        if (type(row) is not dict or set(row)!={"id","title","utc","end","day","endDay"}
                or type(row["id"]) is not str or not CALENDAR.fullmatch(row["id"])
                or row["id"] in seen or not good_text(row["title"])
                or not stamp(row["utc"]) or not stamp(row["end"])
                or not 0<=row["end"]-row["utc"]<=367*86400
                or type(row["day"]) is not str or type(row["endDay"]) is not str):
            raise ValueError
        if row["day"]:
            a,b=date.fromisoformat(row["day"]),date.fromisoformat(row["endDay"])
            if a.isoformat()!=row["day"] or b.isoformat()!=row["endDay"] or not 1<=(b-a).days<=366:
                raise ValueError
        elif row["endDay"]:
            raise ValueError
        seen.add(row["id"])
    return data


class Cache:
    def __init__(self,home):
        self.home=Path(home)

    @staticmethod
    def filename(account,cal):
        if not ACCOUNT.fullmatch(account) or not CALENDAR.fullmatch(cal):
            raise ValueError
        return account+"-"+cal+".json"

    def load(self,name,maximum,validate,default):
        try:
            with directory(self.home,PARTS) as fd:
                raw,_=read_file(fd,name,maximum)
            return validate(json.loads(raw,object_pairs_hook=unique_pairs))
        except FileNotFoundError:
            return default

    def write(self,name,data,maximum,validate):
        raw=json.dumps(validate(data),ensure_ascii=False,separators=(",",":")).encode()+b"\n"
        if len(raw)>maximum:
            raise CalDAVError("Кеш календаря завеликий")
        with directory(self.home,PARTS,True) as fd:
            atomic_write(fd,name,raw)

    def index(self):
        return self.load("index.json",MAX_INDEX,valid_index,[])

    def save_index(self,index):
        self.write("index.json",index,MAX_INDEX,valid_index)

    def snapshot(self,account,cal):
        return self.load(self.filename(account,cal),MAX_SNAPSHOT,valid_snapshot,None)

    def save_snapshot(self,account,cal,data):
        self.write(self.filename(account,cal),data,MAX_SNAPSHOT,valid_snapshot)

    def remove_snapshot(self,account,cal):
        name=self.filename(account,cal)
        try:
            with directory(self.home,PARTS) as fd:
                check_file(os.stat(name,dir_fd=fd,follow_symlinks=False))
                os.unlink(name,dir_fd=fd)
                os.fsync(fd)
        except FileNotFoundError:
            pass

    def remove_account(self,account):
        if not ACCOUNT.fullmatch(account):
            raise ValueError
        # Include snapshots left behind by interrupted catalog changes.
        try:
            with directory(self.home,PARTS) as fd:
                with os.scandir(fd) as entries:
                    names=[e.name for e in entries if re.fullmatch(account+r"-[0-9a-f]{64}\.json",e.name)]
                if len(names)>MAX_CALENDARS*2:
                    raise ValueError
                for name in names:
                    check_file(os.stat(name,dir_fd=fd,follow_symlinks=False))
                    os.unlink(name,dir_fd=fd)
                os.fsync(fd)
        except FileNotFoundError:
            pass

    def view(self):
        index=self.index()
        result=[]
        for account in index:
            for cal in account["calendars"]:
                if not cal["selected"]:
                    continue
                try:
                    snapshot=self.snapshot(account["id"],cal["id"])
                except (OSError,ValueError,TypeError,KeyError,RecursionError):
                    snapshot=None
                result.append(dict(account=account["id"],calendar=cal["id"],name=cal["name"],
                                   color=cal["color"],data=snapshot))
        return index,result
