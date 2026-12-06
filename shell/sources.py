# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only, injectable Linux data sources and light hysteresis (no Qt)."""
from datetime import datetime
from fnmatch import fnmatchcase
import math
from pathlib import Path
import time

DAYS = ("Понеділок", "Вівторок", "Середа", "Четвер", "П’ятниця", "Субота", "Неділя")
MONTHS = ("січня", "лютого", "березня", "квітня", "травня", "червня",
          "липня", "серпня", "вересня", "жовтня", "листопада", "грудня")
MONTHS_NOM = ("Січень", "Лютий", "Березень", "Квітень", "Травень", "Червень",
              "Липень", "Серпень", "Вересень", "Жовтень", "Листопад", "Грудень")
STATUSES = {"Charging", "Discharging", "Not charging", "Full", "Unknown"}


def clock_data(now=None):
    """The OS local time, not UTC or an assumed German locale."""
    now = datetime.now().astimezone() if now is None else now
    return {"clock": f"{now.hour:02}:{now.minute:02}",
            "date": f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month-1]}",
            "today": {"day": str(now.day), "month": MONTHS_NOM[now.month-1],
                      "weekday": DAYS[now.weekday()]}}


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


def floating(path):
    try:
        val = float(text(path))
        return val if math.isfinite(val) else None
    except (ValueError, TypeError, OverflowError):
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

    def lux(self):
        try:
            devices = [p for p in entries(self.root / "sys/bus/iio/devices", "iio:device*")
                       if exists(p / "in_illuminance_raw") and exists(p / "in_illuminance_scale")]
        except OSError:
            return None
        if len(devices) != 1:
            return None
        raw = floating(devices[0] / "in_illuminance_raw")
        scale = floating(devices[0] / "in_illuminance_scale")
        if raw is None or scale is None or raw < 0 or scale <= 0:
            return None
        lux = raw * scale
        return lux if math.isfinite(lux) else None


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
