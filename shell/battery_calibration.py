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
TOP_UP_GRACE = 300
CHARGE_READ_GRACE = 60
REST = 18000
INACTIVE = ("idle", "done", "cancelled")
MIN_CHARGE_TEMP = 100
MAX_TEMP = 450
MIN_VOLTAGE = 3000000
MAX_VOLTAGE = 4450000
STAGES = ("idle", "starting", "charge", "unplug", "discharge", "rest",
          "final_wait", "final", "restore", "done", "cancelled")
PARTS = (".config", "sklo-shell")
NAME = "battery-calibration.json"
STATE_ERRORS = (OSError, ValueError, TypeError, KeyError, PowerError, RecursionError, OverflowError)


@dataclass(frozen=True)
class Sample:
    capacity: int
    full: int
    design: int
    cycles: int
    voltage: int
    status: str
    temp: int
    online: bool

    @property
    def voltage_ok(self):
        return MIN_VOLTAGE <= self.voltage <= MAX_VOLTAGE

    @property
    def charge_block(self):
        if not self.voltage_ok:
            return "Для калібрування напруга має бути від 3,00 до 4,45 В."
        if self.temp < MIN_CHARGE_TEMP:
            return "Батарея холодна. Дочекайтеся щонайменше 10 °C перед заряджанням."
        if self.temp > MAX_TEMP:
            return "Батарея гаряча. Дочекайтеся, поки вона охолоне до 45 °C."
        if not self.online:
            return "Підключіть кабель зарядки."
        return ""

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
                  integer("voltage_now", 1, 6000000),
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
                last="", last_before=0, last_after=0, low_at=0.0, low_boot="", low_capacity=None,
                discharge_at=0.0, discharge_boot="", result="")


def validate(s):
    if type(s) is not dict or s.keys() != fresh().keys() or type(s["version"]) is not int or s["version"] != 1:
        raise ProgramError("Некоректний стан калібрування")
    if s["stage"] not in STAGES or s["original"] not in ("", *MODES):
        raise ProgramError("Некоректний етап калібрування")
    if s["stage"] not in INACTIVE and (not s["original"] or not s["before"]):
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
    capacity = s["low_capacity"]
    if capacity is not None and (type(capacity) is not int or not 0 <= capacity <= 100 or not s["low_at"]):
        raise ProgramError("Некоректний низький заряд")
    if s["stage"] in ("discharge", "rest", "final_wait", "final") and not s["discharge_boot"]:
        raise ProgramError("Немає запису початку розряду")
    if s["stage"] in ("rest", "final_wait", "final") and not s["low_boot"]:
        raise ProgramError("Немає запису низького заряду")
    if type(s["last"]) is not str or len(s["last"]) > 32:
        raise ProgramError("Некоректна дата")
    if s["last"]:
        datetime.fromisoformat(s["last"])
    if s["result"] not in ("", "done", "cancelled", "interrupted", "temperature", "voltage", "mode", "error"):
        raise ProgramError("Некоректний підсумок")
    if s["stage"] == "restore" and not s["result"]:
        raise ProgramError("Немає причини відновлення")
    return s


class Store:
    def __init__(self, home):
        self.home = Path(home)

    @property
    def path(self):
        return self.home.joinpath(*PARTS, NAME)

    def load(self):
        try:
            with directory(self.home, PARTS) as fd:
                data, _ = read_file(fd, NAME, 8192)
            state = json.loads(data, object_pairs_hook=unique_pairs)
            if isinstance(state, dict):
                state.setdefault("low_capacity", None)
            return validate(state)
        except FileNotFoundError:
            return fresh()

    def save(self, state):
        data = json.dumps(validate(state), ensure_ascii=False, allow_nan=False).encode("utf-8") + b"\n"
        with directory(self.home, PARTS, True) as fd:
            atomic_write(fd, NAME, data)


class Calibration:
    """Single worker owns state and helper. Intent is durable before a mode write."""
    def __init__(self, store, power, read=sample_sysfs, clock=clocks, guard=guard_shutdown,
                 *, monotonic=time.monotonic):
        self.store, self.power, self.read, self.clock, self.guard = store, power, read, clock, guard
        self.monotonic = monotonic
        self.state = None
        self.sample = None
        self.status = None
        self.error = ""
        self.power_error = ""
        self.dwell = 0.0
        self.full_since = None
        self.top_up_since = None
        self.read_failed_at = None
        self.final_observed = False
        self.rest_window = 0
        self._recovering = False
        self._restore_reason = ""

    @property
    def mode(self):
        return self.status["mode"] if self.status else ""

    @property
    def charging(self):
        stage = self.state["stage"]
        return stage in ("charge", "unplug") or (stage == "final" and self.final_observed)

    def change(self, **kw):
        next_state = dict(self.state, **kw)
        self.store.save(next_state)
        self.state = next_state

    def _refresh_mode(self):
        self._status_checked = True
        self.status = None
        try:
            self.status = self.power.refresh()
        except PowerError as exc:
            self.power_error = str(exc)
            raise

    def set_mode(self, mode, *, refresh_on_error=False):
        if not self._status_checked:
            try:
                self._refresh_mode()
            except PowerError:
                # The write may still work when the status request fails.
                pass
        if self.mode != mode:
            previous = self.status
            self.status = None
            try:
                self.status = self.power.charge(mode)
                if self.mode != mode:
                    raise PowerError("Режим зарядки не підтверджено")
            except PowerError as exc:
                if refresh_on_error:
                    try:
                        self._refresh_mode()
                    except PowerError:
                        self.status = previous
                self.power_error = str(exc)
                raise
        self.power_error = ""

    def _reset_dwell(self):
        self.full_since = None
        self.top_up_since = None
        self.dwell = 0.0

    def restore(self, reason):
        self._restore_reason = reason
        self._reset_dwell()
        self.final_observed = False
        try:
            if self.state["stage"] != "restore":
                self.change(stage="restore", result=reason)
        finally:
            # The original is already durable. Restore it even if saving
            # this transition fails, and retry before any further operation.
            self.set_mode(self.state["original"])
        if self.state["result"] == "done":
            now, _, _ = self.clock()
            self.change(stage="done", original="",
                        last=datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds"),
                        last_before=self.state["before"], last_after=self.state["after"])
        else:
            self.change(stage="cancelled", original="")
        self._restore_reason = ""
        self._recovering = False

    def _recover_mode(self):
        self.set_mode(self.state["original"])
        if self.state["stage"] in ("charge", "unplug"):
            self.change(stage="starting")
        self._recovering = False

    def _report_error(self, exc):
        self.error = (str(exc) if isinstance(exc, (ProgramError, PowerError))
                      else "Не вдалося прочитати дані батареї або зберегти стан майстра.")

    def _abort_on_error(self):
        try:
            self.restore("error")
        except STATE_ERRORS as exc:
            self._report_error(exc)

    def run(self, action="poll", mode=None):
        self.error = self.power_error = ""
        self._status_checked = False
        if self.state is None:
            try:
                self.state = self.store.load()
            except STATE_ERRORS:
                self.error = f"Не вдалося прочитати стан калібрування. Перевірте файл {self.store.path}"
                return self.snapshot()
            self._recovering = self.state["stage"] not in INACTIVE

        try:
            if self.state["stage"] == "restore":
                self.restore(self.state["result"])
            elif self._restore_reason:
                self.restore(self._restore_reason)
            elif action == "cancel" and self.state["stage"] not in INACTIVE:
                self.restore("cancelled")
            elif self._recovering:
                self._recover_mode()
        except STATE_ERRORS as exc:
            self._report_error(exc)
            return self.snapshot()

        # Settings and the wizard share this worker. Manual mode changes
        # are independent of sysfs and cannot race a calibration command.
        if action == "mode" and self.state["stage"] in INACTIVE and mode in MODES:
            try:
                self.set_mode(mode, refresh_on_error=True)
            except PowerError as exc:
                self._report_error(exc)
                return self.snapshot()
        self.sample = None
        try:
            try:
                if not self._status_checked:
                    self._refresh_mode()
            finally:
                self.sample = self.read()
            now, uptime, boot = self.clock()
        except STATE_ERRORS as exc:
            self._report_error(exc)
            if self.charging:
                failed_at = self.monotonic()
                if self.read_failed_at is None:
                    self.read_failed_at = failed_at
                elif failed_at - self.read_failed_at >= CHARGE_READ_GRACE:
                    self._abort_on_error()
            return self.snapshot()

        self.read_failed_at = None
        try:
            self._advance(action, now, uptime, boot)
        except STATE_ERRORS as exc:
            self._report_error(exc)
            if self.state["stage"] not in INACTIVE and not (self._restore_reason or self._recovering):
                self._abort_on_error()
        return self.snapshot()

    def _advance(self, action, now, uptime, boot):
        stage = self.state["stage"]
        sample = self.sample
        if stage in INACTIVE:
            if action == "start":
                if sample.charge_block:
                    self.error = sample.charge_block
                    return
                self.change(stage="starting", original=self.mode, before=sample.full,
                            after=0, low_at=0.0, low_boot="", low_capacity=None,
                            discharge_at=0.0, discharge_boot="", result="")
                self.set_mode("travel")
                self.change(stage="charge")
            return

        charging = self.charging
        if not sample.voltage_ok:
            self.restore("voltage")
        elif sample.temp > MAX_TEMP or (charging and sample.online and sample.temp < MIN_CHARGE_TEMP):
            self.restore("temperature")
        elif stage in ("charge", "final") and not sample.online:
            self.restore("interrupted")
        elif charging and sample.online and self.mode != "travel":
            self.restore("mode")
        elif not charging and self.mode not in (self.state["original"], "default"):
            # The daemon can choose default on a cable transition, elapsed
            # unplug time, or startup. Other mode changes are external.
            self.restore("mode")
        elif action == "resume" and not charging and stage in ("starting", "final_wait", "final"):
            if sample.charge_block:
                self.error = sample.charge_block
                return
            try:
                self.set_mode("travel")
            except PowerError as exc:
                # The write may have succeeded before confirmation failed.
                self._recovering = True
                self._status_checked = False
                self._recover_mode()
                self._report_error(exc)
                return
            if stage == "starting":
                self.change(stage="charge")
            else:
                if stage == "final_wait":
                    self.change(stage="final")
                self.final_observed = True
                self._finish_final()
        elif stage == "charge":
            self._observe_full(uptime, boot)
        elif stage == "unplug" and not sample.online:
            self.change(stage="discharge", discharge_at=now, discharge_boot=boot)
            self._recovering = True
            self._recover_mode()
        elif stage == "discharge":
            self._observe_discharge(now, boot)
        elif stage == "rest" and action == "rest_confirm":
            self.rest_window = max(0, int(now-uptime-self.state["low_at"]))
            if self.rest_window < REST or boot == self.state["low_boot"]:
                self.error = "Ще немає умов для підтвердження відпочинку."
            else:
                self.change(stage="final_wait")
        elif stage == "final":
            self._finish_final()
        if self.state["stage"] == "rest":
            self.rest_window = max(0, int(now-uptime-self.state["low_at"]))

    def _observe_full(self, uptime, boot):
        if self.full_since and (self.full_since[1] != boot or uptime < self.full_since[0]):
            self._reset_dwell()
        if self.top_up_since is not None and uptime - self.top_up_since > TOP_UP_GRACE:
            self._reset_dwell()
        if self.sample.full_now:
            if self.full_since is None:
                self.full_since = (uptime, boot)
            self.top_up_since = None
            self.dwell = uptime - self.full_since[0]
            if self.dwell >= DWELL:
                self.change(stage="unplug")
        elif self.sample.capacity >= 99 and self.sample.status in ("Full", "Charging", "Not charging"):
            if self.full_since is not None and self.top_up_since is None:
                self.top_up_since = uptime
        else:
            self._reset_dwell()

    def _observe_discharge(self, now, boot):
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
        elif self.sample.low:
            previous = self.state["low_capacity"]
            if previous is None or self.sample.capacity < previous:
                self.change(low_at=now, low_boot=boot, low_capacity=self.sample.capacity)
        elif self.state["low_at"]:
            self.change(low_at=0.0, low_boot="", low_capacity=None)

    def _finish_final(self):
        if self.final_observed and self.sample.full_now:
            self.change(after=self.sample.full)
            self.restore("done")

    def snapshot(self):
        s = self.state or fresh()
        sample = self.sample
        stage = s["stage"]
        return dict(stage=stage, locked=self.state is None or stage not in INACTIVE,
                    available=sample is not None, error=self.error, mode=self.mode,
                    power=self.status or {}, powerError=self.power_error,
                    capacity=sample.capacity if sample else -1, online=sample.online if sample else False,
                    chargeBlock=sample.charge_block if sample else "",
                    full=sample.full//1000 if sample else -1,
                    design=sample.design//1000 if sample else -1, cycles=sample.cycles if sample else -1,
                    health=round(sample.full*100/sample.design, 1) if sample else -1,
                    temp=sample.temp/10 if sample else None, voltage=sample.voltage/1000000 if sample else None,
                    before=s["before"]//1000, after=s["after"]//1000,
                    last=s["last"], lastBefore=s["last_before"]//1000, lastAfter=s["last_after"]//1000,
                    dwell=min(DWELL, int(self.dwell)), restWindow=self.rest_window,
                    result=s["result"], finalObserved=self.final_observed)
