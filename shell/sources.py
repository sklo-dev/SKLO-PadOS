# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only, injectable Linux data sources and light hysteresis (no Qt)."""
from datetime import datetime
from fnmatch import fnmatchcase
import math
import os
from pathlib import Path
import re
import stat
import time

DAYS = ("Понеділок", "Вівторок", "Середа", "Четвер", "П’ятниця", "Субота", "Неділя")
MONTHS = ("січня", "лютого", "березня", "квітня", "травня", "червня",
          "липня", "серпня", "вересня", "жовтня", "листопада", "грудня")
STATUSES = {"Charging", "Discharging", "Not charging", "Full", "Unknown"}
AMBIENT_STATE = "run/sklo-autobright/state"
AMBIENT_MAX_AGE = 10
AMBIENT_MAX_BYTES = 128
AMBIENT_RECORD = re.compile(rb"lux=([0-9]+\.[0-9]) want=[0-9]+ cur=[0-9]+\n")


def clock_data(now=None, *, format24=True):
    """Format the OS local time for both shell surfaces."""
    now = datetime.now().astimezone() if now is None else now
    clock = (f"{now.hour:02}:{now.minute:02}" if format24 else
             f"{now.hour % 12 or 12}:{now.minute:02} {'AM' if now.hour < 12 else 'PM'}")
    return {"clock": clock,
            "date": f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month-1]}"}


def text(path):
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return None


def integer(path, low, high):
    try:
        val = int(text(path))
        return val if low <= val <= high else None
    except (ValueError, TypeError):
        return None


def entries(path, pattern="*"):
    try:
        # glob may suppress directory errors. Only a missing directory means
        # absent; callers map all other OSError to an unknown sample.
        return sorted(p for p in path.iterdir() if fnmatchcase(p.name, pattern))
    except FileNotFoundError:
        return []


def exists(path):
    try:
        return path.exists()
    except OSError:
        return False


class Sources:
    def __init__(self, root=Path("/")):
        self.root = Path(root)

    def battery(self):
        unknown = {"state": "unknown", "percent": -1, "severity": "normal"}
        batteries, chargers = [], []
        unreadable_type = False
        try:
            devices = entries(self.root / "sys/class/power_supply")
        except OSError:
            return unknown
        for p in devices:
            kind = text(p / "type")
            if kind == "Battery":
                try:
                    scope = (p / "scope").read_text(encoding="utf-8").strip()
                except FileNotFoundError:
                    scope = None  # Older system batteries have no scope.
                except (OSError, UnicodeError):
                    return unknown
                if scope == "Device":
                    continue  # Bluetooth/HID accessory, not the tablet.
                if scope not in (None, "System"):
                    return unknown
                batteries.append(p)
            elif kind in ("USB", "Mains"):
                chargers.append(p)
            elif kind is None:
                unreadable_type = True
        if len(batteries) != 1:
            return unknown
        p = batteries[0]
        percent = integer(p / "capacity", 0, 100)
        status = text(p / "status")
        if percent is None or status not in STATUSES or status == "Unknown":
            return unknown
        severity = "critical" if percent <= 10 else "low" if percent <= 20 else "normal"
        # Charging status takes precedence even if external online is 0.
        if status == "Charging":
            state = "charging"
        elif status in ("Full", "Not charging"):
            online_values = [integer(p / "online", 0, 1) for p in chargers]
            online = 1 if 1 in online_values else (
                0 if not unreadable_type and all(v == 0 for v in online_values) else None)
            if online is None:
                return unknown
            state = "plug" if online else "battery"
        else:
            state = "battery"
        return {"state": state, "percent": percent, "severity": severity}

    def wifi(self):
        unknown = {"state": "unknown", "arcs": 0}
        try:
            devices = [p for p in entries(self.root / "sys/class/net")
                       if exists(p / "wireless")]
        except OSError:
            return unknown
        if not devices:
            return unknown
        device = devices[0]
        state = text(device / "operstate")
        if state == "down":
            return {"state": "down", "arcs": 0}
        if state != "up":
            return unknown
        data = text(self.root / "proc/net/wireless")
        if data is None:
            return unknown
        for line in data.splitlines():
            name, sep, values = line.partition(":")
            if not sep or name.strip() != device.name:
                continue
            try:
                # After the colon: status, link, level, noise, ...
                quality = float(values.split()[1])
            except (ValueError, IndexError, OverflowError):
                return unknown
            if not math.isfinite(quality) or not 0 <= quality <= 70:
                return unknown
            arcs = 0 if quality == 0 else 1 if quality < 70/3 else 2 if quality < 140/3 else 3
            return {"state": "up", "arcs": arcs}
        return unknown

    def bluetooth(self):
        try:
            kinds = [(p, text(p / "type"))
                     for p in entries(self.root / "sys/class/rfkill", "rfkill*")]
        except OSError:
            return "unknown"
        radios = [p for p, kind in kinds if kind == "bluetooth"]
        if not radios:
            return "unknown" if any(kind is None for _, kind in kinds) else "absent"
        states = [(integer(p / "soft", 0, 1), integer(p / "hard", 0, 1)) for p in radios]
        if any(s == 0 and h == 0 for s, h in states):
            return "on"
        if all(s is not None and h is not None and (s == 1 or h == 1)
               for s, h in states) and all(kind is not None for _, kind in kinds):
            return "off"
        return "unknown"

    def screen_on(self):
        # sklo-powerkey writes 4 when blanking the LCD and 0 when waking it.
        return text(self.root / "sys/class/backlight/lcd-backlight/bl_power") == "0"

    def screen_generation(self):
        """Bounded root-owned generation from the power service; None = fallback."""
        directory=None
        try:
            directory=os.open(self.root / "run/sklo-powerkey",
                os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC)
            ds=os.fstat(directory)
            if ds.st_mode&0o022 or (self.root==Path("/") and ds.st_uid!=0):return None
            fd=os.open("screen-gen",os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,
                       dir_fd=directory)
            with os.fdopen(fd,"rb",buffering=0) as stream:
                info=os.fstat(stream.fileno())
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1
                        or stat.S_IMODE(info.st_mode)!=0o644 or info.st_size>21
                        or (self.root==Path("/") and info.st_uid!=0)):
                    return None
                data=stream.read(22)
            if not re.fullmatch(rb"[0-9]{1,19}\n",data):return None
            return int(data)
        except (OSError,ValueError):
            return None
        finally:
            if directory is not None:os.close(directory)

    def ambient_lux(self):
        """Read the smoothed lux published by sklo-autobright in /run."""
        try:
            fd = os.open(self.root / AMBIENT_STATE,
                         os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, "rb", buffering=0) as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > AMBIENT_MAX_BYTES:
                    return None
                if self.root == Path("/") and info.st_uid != 0:
                    return None
                data = stream.read(AMBIENT_MAX_BYTES + 1)
        except OSError:
            return None
        if len(data) > AMBIENT_MAX_BYTES or not 0 <= time.time() - info.st_mtime <= AMBIENT_MAX_AGE:
            return None
        record = AMBIENT_RECORD.fullmatch(data)
        return float(record[1]) if record else None


class Tone:
    def __init__(self, mode="auto", day_lux=40, night_lux=10, hold_s=20):
        self.mode, self.day_lux, self.night_lux, self.hold_s = mode, day_lux, night_lux, hold_s
        self.current = None
        self.since = None

    def update(self, lux, now=None):
        now = time.monotonic() if now is None else now
        if self.mode != "auto":
            self.current = self.mode
            return self.current
        if self.current is None:
            self.current = "day" if lux is not None and lux >= self.day_lux else "night"
            return self.current
        # A missing or ambiguous sample interrupts continuous evidence,
        # but never changes the last known tone.
        eligible = lux is not None and (
            lux >= self.day_lux if self.current == "night" else lux <= self.night_lux)
        if not eligible:
            self.since = None
        elif self.since is None or now < self.since:
            self.since = now
        if self.since is not None and now - self.since >= self.hold_s:
            self.current = "day" if self.current == "night" else "night"
            self.since = None
        return self.current
