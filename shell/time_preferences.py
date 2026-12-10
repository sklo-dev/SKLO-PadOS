# SPDX-License-Identifier: GPL-2.0-or-later
"""User-only appearance preferences and civil-time validation."""
from datetime import datetime
from functools import lru_cache
import json
from pathlib import Path
from zoneinfo import ZoneInfo, available_timezones
from builtin_programs import directory, read_file, atomic_write, unique_pairs, ProgramError
from local_calendar import local_stamp

PARTS=(".config","sklo-shell")
NAME="time-display.json"
DEFAULT={"format24":True,"style":"large"}
LABELS={"Europe/Kyiv":"Київ","Europe/Berlin":"Берлін","Europe/Warsaw":"Варшава",
        "Europe/London":"Лондон","Europe/Paris":"Париж","Europe/Rome":"Рим",
        "Europe/Prague":"Прага","Europe/Vienna":"Відень","Europe/Madrid":"Мадрид",
        "America/New_York":"Нью-Йорк","America/Los_Angeles":"Лос-Анджелес",
        "Asia/Tokyo":"Токіо","Asia/Dubai":"Дубай","UTC":"Всесвітній час (UTC)"}

def validate(prefs):
    if (type(prefs) is not dict or prefs.keys()!=DEFAULT.keys() or type(prefs["format24"]) is not bool
            or prefs["style"] not in ("large","compact")):
        raise ProgramError("Некоректний вигляд годинника")
    return prefs

class TimePrefs:
    def __init__(self,home):self.home=Path(home)
    def load(self):
        try:
            with directory(self.home,PARTS) as fd:
                data,_=read_file(fd,NAME,1024)
            return validate(json.loads(data,object_pairs_hook=unique_pairs))
        except FileNotFoundError:return dict(DEFAULT)
    def save(self,prefs):
        data=json.dumps(validate(prefs),separators=(",",":")).encode()+b"\n"
        with directory(self.home,PARTS,True) as fd:atomic_write(fd,NAME,data)

@lru_cache(maxsize=1)
def zone_names():
    return frozenset(zone for zone in available_timezones()
                     if zone not in ("localtime", "posixrules") and not zone.startswith(("posix/", "right/")))

def search_zones(query):
    if len(query)>128:return []
    q=query.casefold().strip().replace(" ","_")
    zones=zone_names()
    preferred=[z for z in LABELS if z in zones]
    ordered=preferred+sorted(zones-set(preferred))
    return [{"id":z,"label":LABELS.get(z,z.replace("_"," "))} for z in ordered
            if not q or q in z.casefold() or q in LABELS.get(z,"").casefold().replace(" ","_")][:60]

def manual_utc(value,zone):
    if type(value) is not str or len(value)!=16:
        raise ProgramError("Введіть дату і час: РРРР-ММ-ДД ГГ:ХХ")
    dt=datetime.fromisoformat(value)
    if dt.tzinfo is not None or dt.isoformat(timespec="minutes")!=value:
        raise ProgramError("Некоректні дата або час")
    if not 2020 <= dt.year <= 2099:
        raise ProgramError("Дозволені дати з 2020 до 2099 року")
    z=ZoneInfo(zone)
    stamp=local_stamp(value,z)
    if not 1577836800 <= stamp <= 4102444799:
        raise ProgramError("Час UTC має бути в межах 2020–2099 років")
    if dt.replace(tzinfo=z,fold=1).timestamp()!=stamp:
        raise ProgramError("Цей час неоднозначний через переведення годинника; виберіть інший")
    return stamp
