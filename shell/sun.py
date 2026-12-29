# SPDX-License-Identifier: GPL-2.0-or-later
"""Схід і захід сонця для теми «Авто». Лише локальні дані: жодних запитів у мережу."""
from datetime import datetime, timedelta, timezone
import math
import os
from pathlib import Path
import re

HORIZON = -0.833  # градуси: рефракція й радіус сонячного диска
MAX_BYTES = 64 * 1024
ISO6709 = re.compile(r"([+-])(\d{2})(\d{2})(\d{2})?([+-])(\d{3})(\d{2})(\d{2})?\Z")


def _angle(sign, degrees, minutes, seconds):
    value = int(degrees) + int(minutes) / 60 + int(seconds or 0) / 3600
    return -value if sign == "-" else value


def _valid(lat, lon):
    return math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 90 and abs(lon) <= 180


def _read(path):
    with open(path, encoding="utf-8") as stream:
        return stream.read(MAX_BYTES)


def place(root=Path("/")):
    """(широта, довгота, джерело) або None.

    Спершу збережене приблизне місце (/etc/geolocation), інакше — головне
    місто часового поясу із системної таблиці zone.tab.
    """
    root = Path(root)
    try:
        lines = [x.split("#", 1)[0].strip() for x in _read(root / "etc/geolocation").splitlines()]
        lat, lon = [float(x) for x in lines if x][:2]
        if _valid(lat, lon):
            return lat, lon, "place"
    except (OSError, ValueError, UnicodeError):
        pass
    try:
        name = os.readlink(root / "etc/localtime").split("zoneinfo/", 1)[1]
        for line in _read(root / "usr/share/zoneinfo/zone.tab").splitlines():
            fields = line.split("\t")
            if len(fields) >= 3 and fields[2] == name:
                match = ISO6709.match(fields[1])
                if match:
                    g = match.groups()
                    return _angle(*g[:4]), _angle(*g[4:]), "zone"
    except (OSError, ValueError, UnicodeError, IndexError):
        pass
    return None


def elevation(stamp, lat, lon):
    """Висота сонця над обрієм у градусах (похибка — соті частки градуса)."""
    days = stamp / 86400 + 2440587.5 - 2451545.0
    mean = math.radians((357.529 + 0.98560028 * days) % 360)
    longitude = math.radians((280.459 + 0.98564736 * days + 1.915 * math.sin(mean)
                              + 0.020 * math.sin(2 * mean)) % 360)
    tilt = math.radians(23.439 - 0.00000036 * days)
    declination = math.asin(math.sin(tilt) * math.sin(longitude))
    ascension = math.atan2(math.cos(tilt) * math.sin(longitude), math.cos(longitude))
    sidereal = math.radians((280.46061837 + 360.98564736629 * days + lon) % 360)
    phi = math.radians(lat)
    return math.degrees(math.asin(math.sin(phi) * math.sin(declination)
                                  + math.cos(phi) * math.cos(declination) * math.cos(sidereal - ascension)))


def tone(stamp, where):
    return "day" if elevation(stamp, where[0], where[1]) > HORIZON else "night"


def times(stamp, where, zone):
    """Схід і захід місцевої доби, «ГГ:ХХ»; "" — події немає (полярні широти)."""
    start = datetime.fromtimestamp(stamp, zone).replace(hour=0, minute=0, second=0, microsecond=0)
    begin = start.timestamp()
    end = (start + timedelta(days=1)).timestamp()
    result = {"rise": "", "set": ""}
    step, at, before = 600, begin, tone(begin, where)
    while at < end:
        after_at = min(end, at + step)
        after = tone(after_at, where)
        if after != before:
            low, high = at, after_at
            while high - low > 1:
                middle = (low + high) / 2
                if tone(middle, where) == before:
                    low = middle
                else:
                    high = middle
            result["rise" if after == "day" else "set"] = datetime.fromtimestamp(high, zone).strftime("%H:%M")
        at, before = after_at, after
    return result


class SunClock:
    """Стан для оболонки; місце перечитується раз на годину й після зміни часу."""
    def __init__(self, root=Path("/"), wall=None, zone=None):
        import time
        self.root, self.wall = root, wall or time.time
        self.zone = zone or (lambda: datetime.now().astimezone().tzinfo)
        self._where, self._read_at = None, None

    def where(self):
        now = self.wall()
        if self._read_at is None or not 0 <= now - self._read_at < 3600:
            self._where, self._read_at = place(self.root), now
        return self._where

    def refresh(self):
        self._read_at = None

    def tone(self):
        """"day", "night" або None, коли місце невідоме."""
        where = self.where()
        return tone(self.wall(), where) if where else None

    def info(self):
        where = self.where()
        if not where:
            return {}
        return dict(times(self.wall(), where, self.zone() or timezone.utc), source=where[2])
