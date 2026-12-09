# SPDX-License-Identifier: GPL-2.0-or-later
"""Conservative, resumable battery-gauge calibration; no privileged sysfs writes."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import subprocess
from pathlib import Path
import time
import uuid

from builtin_programs import directory, read_file, atomic_write, ProgramError, unique_pairs
from power_model import MODES, PowerError

DWELL = 7200
REST = 18000
MAX_GAP = 45
STAGES = ("idle", "starting", "charge", "unplug", "discharge", "rest",
          "final_wait", "final", "restore", "done", "cancelled")
PARTS = (".config", "sklo-shell")
NAME = "battery-calibration.json"


@dataclass(frozen=True)
class Sample:
    capacity: int
    full: int
    design: int
    cycles: int
    voltage: int
    current: int
    status: str
    temp: int
    online: bool

    @property
    def safe(self):
        return 100 <= self.temp <= 450 and 3000000 <= self.voltage <= 4450000

    @property
    def full_now(self):
        return self.online and self.capacity == 100 and self.status == "Full"

    @property
    def low(self):
        return not self.online and (self.capacity <= 5 or self.voltage < 3450000)


def sample_sysfs(root=Path("/sys/class/power_supply")):
    root = Path(root)
    b = root / "bq27520-0"
    c = root / "bq25890-charger-0"
    def integer(name, lo, hi, folder=b):
        value = int((folder / name).read_text(encoding="ascii").strip())
        if not lo <= value <= hi:
            raise ValueError(name)
        return value
    status = (b / "status").read_text(encoding="ascii").strip()
    if status not in ("Unknown", "Charging", "Discharging", "Not charging", "Full"):
        raise ValueError("status")
    return Sample(integer("capacity", 0, 100), integer("charge_full", 1, 20000000),
                  integer("charge_full_design", 1, 20000000), integer("cycle_count", 0, 1000000),
                  integer("voltage_now", 1, 6000000), integer("current_now", -20000000, 20000000),
                  status, integer("temp", -500, 1000), bool(integer("online", 0, 1, c)))


def clocks():
    boot = str(uuid.UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()))
    return time.time(), time.clock_gettime(time.CLOCK_BOOTTIME), boot


def guard_shutdown(boot, since, now):
    """Optional read-only evidence. Journal permissions/retention may deny it."""
    try:
        # Fixed argv; boot has been validated as a UUID. No sudo or shell.
        output = subprocess.run(
            ["/usr/bin/journalctl", "--boot="+boot.replace("-", ""), "-t", "sklo-battery-guard",
             "--grep=^SHUTDOWN: on battery", "-n", "1", "-o", "json", "--no-pager"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=3, check=True).stdout
        if not output or len(output) > 16384:
            return 0
        row = json.loads(output)
        stamp = int(row["__REALTIME_TIMESTAMP"])/1000000
        if (row["_BOOT_ID"] == boot.replace("-", "") and
                row["MESSAGE"].startswith("SHUTDOWN: on battery") and since <= stamp <= now):
            return stamp
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError):
        pass
    return 0


def fresh():
    return dict(version=1, stage="idle", original="", before=0, after=0,
                last="", last_before=0, last_after=0, low_at=0.0, low_boot="",
                discharge_at=0.0, discharge_boot="", result="")


def validate(s):
    if type(s) is not dict or s.keys() != fresh().keys() or type(s["version"]) is not int or s["version"] != 1:
        raise ProgramError("Некоректний стан калібрування")
    if s["stage"] not in STAGES or s["original"] not in ("", *MODES):
        raise ProgramError("Некоректний етап калібрування")
    if s["stage"] not in ("idle", "done", "cancelled") and (not s["original"] or not s["before"]):
        raise ProgramError("Немає початкового стану")
    for k in ("before", "after", "last_before", "last_after"):
        if type(s[k]) is not int or not 0 <= s[k] <= 20000000:
            raise ProgramError("Некоректна ємність")
    for time_key, boot_key in (("low_at", "low_boot"), ("discharge_at", "discharge_boot")):
        stamp, boot = s[time_key], s[boot_key]
        if type(stamp) not in (int, float) or not 0 <= stamp <= 4102444800:
            raise ProgramError("Некоректний час")
        if type(boot) is not str or (boot and str(uuid.UUID(boot)) != boot):
            raise ProgramError("Некоректне завантаження")
        if bool(stamp) != bool(boot):
            raise ProgramError("Неповний стан розряду")
    if s["stage"] in ("discharge", "rest", "final_wait", "final") and not s["discharge_boot"]:
        raise ProgramError("Немає запису початку розряду")
    if s["stage"] in ("rest", "final_wait", "final") and not s["low_boot"]:
        raise ProgramError("Немає запису низького заряду")
    if type(s["last"]) is not str or len(s["last"]) > 32:
        raise ProgramError("Некоректна дата")
    if s["last"]:
        datetime.fromisoformat(s["last"])
    if s["result"] not in ("", "done", "cancelled", "interrupted", "temperature"):
        raise ProgramError("Некоректний підсумок")
    if s["stage"] == "restore" and not s["result"]:
        raise ProgramError("Немає причини відновлення")
    return s


class Store:
    def __init__(self, home):
        self.home = Path(home)

    def load(self):
        try:
            with directory(self.home, PARTS) as fd:
                data, _ = read_file(fd, NAME, 8192)
            return validate(json.loads(data, object_pairs_hook=unique_pairs))
        except FileNotFoundError:
            return fresh()

    def save(self, state):
        data = json.dumps(validate(state), ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
        with directory(self.home, PARTS, True) as fd:
            atomic_write(fd, NAME, data)


class Calibration:
    """Single worker owns state and helper. Intent is durable before a mode write."""
    def __init__(self, store, power, read=sample_sysfs, clock=clocks, guard=guard_shutdown):
        self.store, self.power, self.read, self.clock, self.guard = store, power, read, clock, guard
        self.state = None
        self.sample = None
        self.mode = ""
        self.error = ""
        self.dwell = 0.0
        self.last_tick = None
        self.final_observed = False
        self.rest_window = 0

    def change(self, **kw):
        next_state = dict(self.state, **kw)
        self.store.save(next_state)
        self.state = next_state

    def set_mode(self, mode):
        current = self.power.refresh()["mode"]
        if current != mode:
            current = self.power.charge(mode)["mode"]
        if current != mode:
            raise PowerError("Режим зарядки не підтверджено")
        self.mode = current

    def restore(self, reason):
        if self.state["stage"] != "restore":
            self.change(stage="restore", result=reason)
        self.set_mode(self.state["original"])
        if self.state["result"] == "done":
            now, _, _ = self.clock()
            self.change(stage="done", original="", last=datetime.fromtimestamp(now, timezone.utc).isoformat(),
                        last_before=self.state["before"], last_after=self.state["after"])
        else:
            self.change(stage="cancelled", original="")
        self.final_observed = False

    def run(self, action="poll"):
        self.error = ""
        try:
            if self.state is None:
                self.state = self.store.load()
            if action == "cancel" and self.state["stage"] not in ("idle", "done", "cancelled"):
                self.restore("cancelled")
            elif self.state["stage"] == "restore":
                self.restore(self.state["result"])
            self.sample = None
            self.sample = self.read()
            now, uptime, boot = self.clock()
            stage = self.state["stage"]
            if stage in ("idle", "done", "cancelled", "starting", "charge", "final_wait", "final"):
                self.mode = self.power.refresh()["mode"]
            if stage not in ("idle", "done", "cancelled") and not self.sample.safe:
                self.restore("temperature")
                raise ProgramError("Температура або напруга поза межами майстра. Зупинено.")
            if action == "start" and stage in ("idle", "done", "cancelled"):
                if not self.sample.online or not self.sample.safe:
                    raise ProgramError("Підключіть зарядку та дочекайтеся нормальної температури.")
                self.change(stage="starting", original=self.mode, before=self.sample.full,
                            after=0, low_at=0.0, low_boot="", discharge_at=0.0, discharge_boot="", result="")
                self.set_mode("travel")
                self.change(stage="charge")
                self.dwell, self.last_tick = 0, None
            elif stage == "starting":
                if action == "resume" and self.sample.online:
                    self.set_mode("travel")
                    self.change(stage="charge")
                    self.dwell, self.last_tick = 0, None
            elif stage == "charge":
                if action == "resume" and self.sample.online:
                    self.set_mode("travel")
                    self.dwell, self.last_tick = 0, None
                tick = (uptime, boot)
                if self.mode == "travel" and self.sample.full_now:
                    if self.last_tick and self.last_tick[1] == boot and 0 <= uptime-self.last_tick[0] <= MAX_GAP:
                        self.dwell += uptime-self.last_tick[0]
                    else:
                        self.dwell = 0
                    self.last_tick = tick
                    if self.dwell >= DWELL:
                        self.change(stage="unplug")
                else:
                    self.dwell, self.last_tick = 0, None
            elif stage == "unplug" and not self.sample.online:
                self.change(stage="discharge", discharge_at=now, discharge_boot=boot)
            elif stage == "discharge":
                if self.state["discharge_boot"] != boot:
                    stamp = self.guard(self.state["discharge_boot"], self.state["discharge_at"], now)
                    if stamp:
                        self.change(stage="rest", low_at=stamp, low_boot=self.state["discharge_boot"])
                    elif self.state["low_boot"]:
                        self.change(stage="rest")
                    else:
                        self.restore("interrupted")
                elif self.sample.online:
                    self.restore("interrupted")
                elif self.sample.low and not self.state["low_at"]:
                    self.change(low_at=now, low_boot=boot)
                elif not self.sample.low and self.state["low_at"]:
                    self.change(low_at=0.0, low_boot="")
            elif stage == "rest":
                # This is an upper bound, not proof of actual off-time.
                # Time spent on the current boot never counts.
                self.rest_window = max(0, int(now-uptime-self.state["low_at"]))
                if action == "rest_confirm":
                    if (self.rest_window < REST or boot == self.state["low_boot"]):
                        raise ProgramError("Ще немає умов для підтвердження відпочинку.")
                    self.change(stage="final_wait")
            elif stage == "final_wait" and action == "resume":
                if not self.sample.online:
                    raise ProgramError("Спершу підключіть кабель.")
                self.set_mode("travel")
                self.change(stage="final")
                self.final_observed = True
            elif stage == "final":
                if not self.sample.online:
                    self.restore("interrupted")
                elif action == "resume":
                    self.set_mode("travel")
                    self.final_observed = True
                if self.state["stage"] == "final" and self.mode != "travel":
                    self.final_observed = False
                if self.state["stage"] == "final" and self.final_observed and self.mode == "travel" and self.sample.full_now:
                    self.change(after=self.sample.full)
                    self.restore("done")
            if self.state["stage"] == "rest":
                self.rest_window = max(0, int(now-uptime-self.state["low_at"]))
        except (OSError, ValueError, TypeError, KeyError, PowerError, RecursionError, OverflowError) as exc:
            self.error = str(exc) if isinstance(exc, (ProgramError, PowerError)) else "Дані батареї або стан майстра недоступні."
            self.dwell, self.last_tick = 0, None
            if self.state and self.state["stage"] == "final":
                self.final_observed = False
        return self.snapshot()

    def snapshot(self):
        s = self.state or fresh()
        sample = self.sample
        stage = s["stage"]
        return dict(stage=stage, locked=self.state is None or stage not in ("idle", "done", "cancelled"),
                    available=sample is not None, error=self.error, mode=self.mode,
                    capacity=sample.capacity if sample else -1, online=sample.online if sample else False,
                    safe=sample.safe if sample else False, full=sample.full//1000 if sample else -1,
                    design=sample.design//1000 if sample else -1, cycles=sample.cycles if sample else -1,
                    health=round(sample.full*100/sample.design, 1) if sample else -1,
                    temp=sample.temp/10 if sample else None, before=s["before"]//1000, after=s["after"]//1000,
                    last=s["last"], lastBefore=s["last_before"]//1000, lastAfter=s["last_after"]//1000,
                    dwell=min(DWELL, int(self.dwell)), restWindow=self.rest_window,
                    result=s["result"], finalObserved=self.final_observed)
