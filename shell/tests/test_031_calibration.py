# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure sysfs, clock and durable-mode tests; no real battery, helper or sleep."""
from pathlib import Path
from subprocess import CompletedProcess
from datetime import datetime
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from battery_calibration import (
    Calibration, Store, guard_shutdown, sample_sysfs, CHARGE_READ_GRACE, DWELL, REST, TOP_UP_GRACE, NAME, PARTS,
)
from power_model import PowerError

BOOT1 = "11111111-1111-4111-8111-111111111111"
BOOT2 = "22222222-2222-4222-8222-222222222222"


class FakePower:
    def __init__(self):
        self.mode = "default"
        self.calls = []
        self.fail = False
        self.fail_refresh = False
        self.refreshes = 0
        self.stopped = False

    def refresh(self):
        self.refreshes += 1
        if self.fail_refresh:
            raise PowerError("Помилка читання режиму")
        return {"mode": self.mode}

    def charge(self, mode):
        self.calls.append(mode)
        if self.fail:
            raise PowerError("Помилка помічника")
        self.mode = mode
        return self.refresh()

    def stop(self):
        self.stopped = True


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir(mode=0o700)
        self.sysfs = self.root / "sysfs"
        self.bat = self.sysfs / "bq27520-0"
        self.chg = self.sysfs / "bq25890-charger-0"
        self.bat.mkdir(parents=True)
        self.chg.mkdir()
        self.values(capacity=50, charge_full=2640000, charge_full_design=6190000,
                    cycle_count=101, voltage_now=3900000, current_now=300000,
                    status="Charging", temp=250)
        self.plug(True)
        self.power = FakePower()
        self.now, self.up, self.boot = 1796820000.123456, 1000, BOOT1
        self.store = Store(self.home)
        self.guard = lambda boot, since, now: 0
        self.engine = self.reopen()

    def values(self, **kw):
        for name, value in kw.items():
            (self.bat/name).write_text(str(value)+"\n")

    def plug(self, online):
        (self.chg/"online").write_text(str(int(online))+"\n")

    def reopen(self):
        return Calibration(self.store, self.power, lambda:sample_sysfs(self.sysfs),
                           lambda:(self.now,self.up,self.boot), self.guard, monotonic=lambda: self.up)

    def advance(self, seconds):
        self.now += seconds
        self.up += seconds
        return self.engine.run()

    def start(self):
        self.assertEqual(self.engine.run("start")["stage"],"charge")
        self.assertEqual(self.power.mode,"travel")

    def full(self):
        self.values(capacity=100,status="Full",voltage_now=4390000,current_now=0)
        self.engine.run()
        self.advance(DWELL)
        self.assertEqual(self.engine.snapshot()["stage"],"unplug")

    def discharge(self):
        self.plug(False)
        self.power.mode="default"  # daemon resets one-shot travel on unplug
        self.values(capacity=90,status="Discharging",voltage_now=4200000,current_now=-350000)
        self.assertEqual(self.engine.run()["stage"],"discharge")

    def test_complete_recovery_health_and_modes(self):
        self.power.mode="perm"
        d=self.engine.run()
        self.assertEqual((d["health"],d["full"],d["design"],d["cycles"]),(42.6,2640,6190,101))
        self.start()
        self.full()
        self.discharge()
        self.values(capacity=3,voltage_now=3606000)
        self.engine.run()
        self.now += REST+600
        self.up=60
        self.boot=BOOT2
        self.plug(True)
        self.values(status="Charging",current_now=200000)
        self.engine=self.reopen()
        self.assertEqual(self.engine.run()["stage"],"rest")
        self.assertEqual(self.engine.run("rest_confirm")["stage"],"final_wait")
        self.assertEqual(self.engine.run("resume")["stage"],"final")
        self.assertEqual(self.power.mode,"travel")
        self.values(capacity=100,charge_full=3355000,status="Full",voltage_now=4390000)
        d=self.engine.run()
        self.assertEqual((d["stage"],d["before"],d["after"],d["health"]),("done",2640,3355,54.2))
        self.assertEqual(self.power.mode,"perm")
        self.assertEqual(datetime.fromisoformat(d["last"]).microsecond, 0)
        self.assertEqual(self.reopen().run()["last"],d["last"])

    def test_full_dwell_survives_suspend_and_one_missed_observation(self):
        self.start()
        self.values(capacity=100,status="Full")
        self.engine.run()
        self.now -= 600  # wall-clock adjustment does not affect the dwell
        self.assertEqual(self.advance(3600)["dwell"], 3600)
        self.power.fail_refresh = True
        self.assertEqual(self.advance(15)["dwell"], 3600)
        self.power.fail_refresh = False
        self.assertEqual(self.advance(15)["dwell"], 3630)
        self.values(capacity=99, status="Charging")
        self.assertEqual(self.advance(15)["dwell"], 3630)
        self.values(capacity=100, status="Full")
        self.assertEqual(self.advance(15)["dwell"], 3660)
        self.assertEqual(self.advance(DWELL-3660)["stage"], "unplug")

    def test_top_up_grace_uses_elapsed_time_and_requires_full_to_finish(self):
        self.start()
        self.values(capacity=100, status="Full")
        self.engine.run()
        self.assertEqual(self.advance(DWELL-250)["dwell"], DWELL-250)
        self.values(capacity=99, status="Charging")
        self.advance(15)
        self.values(status="Not charging")
        self.assertEqual(self.advance(120)["dwell"], DWELL-250)
        self.assertEqual(self.advance(TOP_UP_GRACE-135)["stage"], "charge")
        self.values(capacity=100, status="Full")
        self.assertEqual(self.advance(15)["stage"], "unplug")

    def test_full_dwell_resets_after_long_top_up_or_drop_below_99(self):
        self.power.mode = "fast"
        self.start()
        self.values(capacity=100, status="Full")
        self.engine.run()
        self.advance(900)
        self.values(status="Not charging")
        self.assertEqual(self.advance(15)["dwell"], 900)
        self.values(status="Full")
        self.assertEqual(self.advance(TOP_UP_GRACE+1)["dwell"], 0)
        self.assertEqual(self.advance(900)["dwell"], 900)
        self.values(capacity=98, status="Charging")
        self.assertEqual(self.advance(15)["dwell"], 0)
        self.plug(False)
        self.assertEqual(self.advance(15)["result"], "interrupted")
        self.assertEqual(self.power.mode, "fast")

    def test_charge_restart_restores_mode_before_explicit_resume(self):
        self.power.mode = "fast"
        self.start()
        self.values(capacity=100, status="Full")
        self.engine.run()
        self.advance(900)
        self.power.fail = True
        self.engine=self.reopen()
        self.assertTrue(self.engine.run()["locked"])
        self.assertEqual(self.power.mode, "travel")
        self.power.fail = False
        d = self.engine.run()
        self.assertEqual((d["stage"], d["dwell"], d["mode"]), ("starting", 0, "fast"))
        self.assertEqual(self.engine.run("resume")["mode"],"travel")
        self.assertEqual(self.engine.run("cancel")["stage"],"cancelled")
        self.assertEqual(self.power.mode,"fast")

    def test_rest_does_not_count_time_on_current_boot(self):
        self.start()
        self.full()
        self.discharge()
        self.values(capacity=3,voltage_now=3606000)
        self.engine.run()
        self.now += 600
        self.up=60
        self.boot=BOOT2
        self.engine=self.reopen()
        self.assertEqual(self.engine.run()["stage"],"rest")
        self.advance(REST)
        self.assertEqual(self.engine.run("rest_confirm")["stage"],"rest")
        self.assertLess(self.engine.snapshot()["restWindow"],REST)

    def test_optional_guard_log_after_missed_low_sample(self):
        self.start()
        self.full()
        self.discharge()
        stamp=self.now+1000
        self.guard=lambda boot,since,now:stamp if boot==BOOT1 and since<=stamp<=now else 0
        self.now=stamp+REST+100
        self.up=60
        self.boot=BOOT2
        self.engine=self.reopen()
        self.assertEqual(self.engine.run()["stage"],"rest")
        self.assertEqual(self.engine.run("rest_confirm")["stage"],"final_wait")

    def test_cancel_recovers_after_failed_helper_and_restart(self):
        self.power.mode="fast"
        self.start()
        self.power.fail=True
        d=self.engine.run("cancel")
        self.assertEqual(d["stage"],"restore")
        self.assertTrue(d["locked"])
        self.power.fail=False
        self.engine=self.reopen()
        self.assertEqual(self.engine.run()["stage"],"cancelled")
        self.assertEqual(self.power.mode,"fast")

    def test_restore_intent_before_failed_travel(self):
        original_charge = self.power.charge
        def partial_write(mode):
            if mode == "travel":
                self.assertEqual(self.store.load()["stage"], "starting")
                self.assertEqual(self.store.load()["original"], "default")
                self.power.mode = mode
                raise PowerError("Немає підтвердження")
            return original_charge(mode)
        self.power.charge = partial_write
        self.assertEqual(self.engine.run("start")["stage"],"cancelled")
        self.assertEqual(self.power.mode, "default")

    def test_restart_recovers_saved_start_intent(self):
        self.store.save(dict(self.store.load(), stage="starting", original="default", before=2640000))
        self.power.mode = "travel"
        self.assertEqual(self.store.load()["original"],"default")
        self.assertEqual(self.engine.run()["mode"], "default")
        self.assertEqual(self.engine.run("cancel")["stage"],"cancelled")

    def test_bad_sensor_and_temperature(self):
        self.values(temp=500)
        d = self.engine.run("start")
        self.assertEqual(d["stage"],"idle")
        self.assertIn("45 °C", d["chargeBlock"])
        self.values(temp=250, voltage_now=4460000)
        d = self.engine.run("start")
        self.assertEqual(d["voltage"], 4.46)
        self.assertIn("3,00 до 4,45 В", d["chargeBlock"])
        self.assertEqual(self.power.calls,[])
        self.values(voltage_now=3900000)
        self.start()
        self.values(temp=500)
        self.assertEqual(self.engine.run()["stage"],"cancelled")
        self.assertEqual(self.power.mode,"default")
        self.values(capacity=101)
        self.assertFalse(self.engine.run()["available"])

    def test_permissions_atomic_under_umasks(self):
        for mask in (0o002,0o022):
            with self.subTest(mask=mask):
                previous=os.umask(mask)
                try:
                    self.start()
                    path=self.home.joinpath(*PARTS,NAME)
                    self.assertEqual(path.stat().st_mode&0o777,0o600)
                    previous_bytes=path.read_bytes()
                    with patch("builtin_programs.os.replace",side_effect=OSError("test")):
                        self.assertEqual(self.engine.run("cancel")["stage"],"charge")
                        self.assertEqual(self.power.mode, "default")
                    self.assertEqual(path.read_bytes(),previous_bytes)
                    self.assertEqual(self.engine.run()["stage"],"cancelled")
                finally:
                    os.umask(previous)

    def enter_rest(self):
        self.start()
        self.full()
        self.discharge()
        self.values(capacity=3,voltage_now=3606000)
        self.engine.run()
        self.now += REST+600
        self.up=60
        self.boot=BOOT2
        self.plug(True)
        self.values(status="Charging",current_now=200000)
        self.engine=self.reopen()
        self.assertEqual(self.engine.run()["stage"],"rest")

    def enter_final(self):
        self.enter_rest()
        self.assertEqual(self.engine.run("rest_confirm")["stage"],"final_wait")
        self.assertEqual(self.engine.run("resume")["stage"],"final")

    def test_final_disconnect_restores_mode_without_calibration_date(self):
        self.enter_final()
        self.plug(False)
        d=self.engine.run()
        self.assertEqual(d["stage"],"cancelled")
        self.assertEqual(d["result"],"interrupted")
        self.assertFalse(d["last"])
        self.assertEqual(self.power.mode,"default")

    def test_final_restart_requires_explicit_resume(self):
        self.enter_final()
        self.engine=self.reopen()
        self.values(capacity=100,status="Full",voltage_now=4390000)
        d=self.engine.run()
        self.assertEqual(d["stage"],"final")
        self.assertFalse(d["finalObserved"])
        self.assertEqual(self.power.mode, "default")
        self.assertEqual(self.engine.run("resume")["stage"],"done")
        self.assertEqual(self.power.mode,"default")

    def test_private_group_policy(self):
        self.home.chmod(0o775)
        with patch("builtin_programs.is_private_group",return_value=False):
            d=self.engine.run("start")
            self.assertTrue(d["locked"])
            self.assertEqual(self.power.calls,[])
        with patch("builtin_programs.is_private_group",return_value=True):
            self.start()
            self.assertEqual(self.engine.run("cancel")["stage"],"cancelled")

    def test_corrupt_state_never_changes_mode(self):
        self.store.save(self.store.load())
        path=self.home.joinpath(*PARTS,NAME)
        path.write_text('{"stage":"restore"}')
        d=self.reopen().run("start")
        self.assertTrue(d["locked"])
        self.assertIn(str(path), d["error"])
        self.assertEqual(self.power.calls,[])

    def test_current_now_is_optional(self):
        (self.bat / "current_now").unlink()
        self.assertTrue(self.engine.run()["available"])

    def test_new_low_updates_durable_timestamp(self):
        self.start()
        self.full()
        self.discharge()
        self.values(capacity=5)
        self.advance(15)
        self.assertEqual(self.store.load()["low_at"], self.now)
        self.engine = self.reopen()
        self.values(capacity=4)
        self.advance(30)
        self.assertEqual(self.store.load()["low_at"], self.now)
        self.assertEqual(self.store.load()["low_capacity"], 4)
        self.values(capacity=6)
        self.advance(15)
        self.assertFalse(self.store.load()["low_at"])
        self.assertIsNone(self.store.load()["low_capacity"])

    def test_loads_previous_state_format_and_date(self):
        state = self.store.load()
        self.store.save(state)
        del state["low_capacity"]
        state["last"] = "2026-12-09T12:34:56.123456+00:00"
        self.store.path.write_text(json.dumps(state))
        self.assertEqual(self.engine.run()["last"], state["last"])
        self.assertIsNone(self.store.load()["low_capacity"])

    def test_guard_shutdown_checks_journal_json(self):
        stamp = 1796820000
        row = dict(_BOOT_ID=BOOT1.replace("-", ""), __REALTIME_TIMESTAMP=str(stamp * 1000000),
                   MESSAGE="SHUTDOWN: on battery sklo=1% real=3% uv=3606000 online=0 ua=-350000")
        with patch("battery_calibration.subprocess.run") as run:
            run.return_value = CompletedProcess([], 0, json.dumps(row).encode())
            self.assertEqual(guard_shutdown(BOOT1, stamp-10, stamp+10), stamp)
            self.assertIn("--boot="+row["_BOOT_ID"], run.call_args.args[0])
            self.assertIn("sklo-battery-guard", run.call_args.args[0])
            self.assertEqual(guard_shutdown(BOOT1, stamp+1, stamp+10), 0)
            self.assertEqual(guard_shutdown(BOOT2, stamp-10, stamp+10), 0)
            row["MESSAGE"] = "SHUTDOWN: on charger without current"
            run.return_value.stdout = json.dumps(row).encode()
            self.assertEqual(guard_shutdown(BOOT1, stamp-10, stamp+10), 0)
            run.return_value.stdout = b'{"'
            self.assertEqual(guard_shutdown(BOOT1, stamp-10, stamp+10), 0)

    def test_discharge_interruption_and_reboot_without_low_reading(self):
        for reboot in (False, True):
            with self.subTest(reboot=reboot):
                self.power.mode = "fast"
                self.start()
                self.full()
                self.discharge()
                self.assertEqual(self.power.mode, "fast")
                if reboot:
                    self.boot, self.up = BOOT2, 60
                    self.engine = self.reopen()
                else:
                    self.plug(True)
                self.power.mode = "default"
                self.assertEqual(self.engine.run()["result"], "interrupted")
                self.assertEqual(self.power.mode, "fast")
                self.plug(True)

    def test_cold_does_not_interrupt_discharge_or_rest_but_blocks_final_charge(self):
        self.start()
        self.full()
        self.discharge()
        self.values(capacity=3, temp=99, voltage_now=3606000)
        self.assertEqual(self.engine.run()["stage"], "discharge")
        self.now += REST + 600
        self.boot, self.up = BOOT2, 60
        self.plug(True)
        self.engine = self.reopen()
        self.assertEqual(self.engine.run()["stage"], "rest")
        self.assertEqual(self.engine.run("rest_confirm")["stage"], "final_wait")
        d = self.engine.run("resume")
        self.assertEqual(d["stage"], "final_wait")
        self.assertIn("10 °C", d["chargeBlock"])
        self.assertEqual(self.power.mode, "default")
        self.values(temp=100)
        self.assertEqual(self.engine.run("resume")["stage"], "final")

    def test_external_mode_changes_restore_original_in_charging_stages(self):
        for enter in (self.start, self.enter_final):
            with self.subTest(enter=enter.__name__):
                self.power.mode = "fast"
                enter()
                self.power.mode = "perm"
                d = self.engine.run()
                self.assertEqual((d["stage"], d["result"], d["mode"]), ("cancelled", "mode", "fast"))

    def test_discharge_allows_daemon_default_and_restores_after_other_mode_change(self):
        self.power.mode = "fast"
        self.start()
        self.full()
        self.discharge()
        self.power.mode = "default"
        self.assertEqual(self.engine.run()["stage"], "discharge")
        self.power.mode = "perm"
        self.assertEqual(self.engine.run()["result"], "mode")
        self.assertEqual(self.power.mode, "fast")

    def test_final_continues_after_one_sensor_or_helper_error(self):
        self.enter_final()
        self.values(capacity=101)
        self.assertTrue(self.engine.run()["finalObserved"])
        self.values(capacity=99, status="Charging")
        self.assertTrue(self.engine.run()["finalObserved"])
        self.power.fail_refresh = True
        self.assertTrue(self.engine.run()["finalObserved"])
        self.power.fail_refresh = False
        self.values(capacity=100, status="Full")
        self.assertEqual(self.engine.run()["stage"], "done")

    def test_sustained_sensor_errors_during_final_charge_restore_original(self):
        self.enter_final()
        self.values(capacity=101)
        self.assertEqual(self.engine.run()["stage"], "final")
        for _ in range(5):
            self.assertTrue(self.advance(1)["finalObserved"])
        self.assertEqual(self.advance(CHARGE_READ_GRACE-6)["stage"], "final")
        d = self.advance(1)
        self.assertEqual((d["stage"], d["result"], d["mode"]), ("cancelled", "error", "default"))

    def test_failed_reads_pause_discharge_rest_and_final_wait(self):
        self.start()
        self.full()
        self.discharge()
        good_read = self.engine.read
        self.values(capacity=5, voltage_now=3606000)
        with patch.object(self.engine, "read", side_effect=OSError):
            for delay in (1, 1, CHARGE_READ_GRACE+1):
                d = self.advance(delay)
                self.assertEqual(d["stage"], "discharge")
                self.assertTrue(d["error"])
        self.engine.run()
        self.now += REST + 600
        self.boot, self.up = BOOT2, 60
        self.plug(True)
        self.values(status="Charging")
        self.assertEqual(self.engine.run()["stage"], "rest")
        for stage in ("rest", "final_wait"):
            self.power.fail_refresh = True
            for delay in (1, 1, CHARGE_READ_GRACE+1):
                d = self.advance(delay)
                self.assertEqual(d["stage"], stage)
                self.assertTrue(d["error"])
            self.power.fail_refresh = False
            self.assertEqual(self.engine.run()["stage"], stage)
            if stage == "rest":
                self.assertEqual(self.engine.run("rest_confirm")["stage"], "final_wait")
        self.assertIsNotNone(good_read())
        self.assertEqual(self.engine.run("resume")["stage"], "final")

    def test_failed_resume_on_saved_steps_restores_and_can_be_retried(self):
        for paused in ("starting", "final_wait", "final"):
            with self.subTest(stage=paused):
                self.engine.run("cancel")
                if paused == "starting":
                    self.start()
                    self.engine = self.reopen()
                else:
                    self.enter_rest()
                    self.engine.run("rest_confirm")
                    if paused == "final":
                        self.engine.run("resume")
                        self.engine = self.reopen()
                self.assertEqual(self.engine.run()["stage"], paused)
                # Set a distinct original so a partially successful write
                # needs a rollback in every subtest.
                self.assertEqual(self.power.mode, "default")
                charge = self.power.charge
                def partial_write(mode):
                    if mode == "travel":
                        self.power.mode = mode
                        raise PowerError("Немає підтвердження")
                    return charge(mode)
                with patch.object(self.power, "charge", side_effect=partial_write):
                    d = self.engine.run("resume")
                    self.assertEqual((d["stage"], d["mode"]), (paused, "default"))
                    self.assertEqual(self.store.load()["stage"], paused)
                    self.assertIn("Немає підтвердження", d["error"])
                self.assertEqual(self.engine.run("resume")["stage"],
                                 "charge" if paused == "starting" else "final")
                # The next subtest starts from a real charge sample.
                self.values(capacity=50, status="Charging", voltage_now=3900000)
                self.boot, self.up = BOOT1, 1000

    def test_failed_resume_retries_rollback_before_polling_for_progress(self):
        self.enter_rest()
        self.engine.run("rest_confirm")
        charge = self.power.charge
        def partial_write_and_failed_rollback(mode):
            if mode == "travel":
                self.power.mode = mode
            raise PowerError("Помилка помічника")
        with patch.object(self.power, "charge", side_effect=partial_write_and_failed_rollback):
            self.assertEqual(self.engine.run("resume")["stage"], "final_wait")
            self.assertEqual(self.power.mode, "travel")
            self.assertEqual(self.engine.run()["stage"], "final_wait")
        self.assertEqual(self.engine.run()["mode"], "default")
        self.assertEqual(self.engine.run("resume")["stage"], "final")

    def test_manual_mode_error_preserves_confirmed_status_and_can_retry(self):
        with patch.object(self.power, "refresh", side_effect=[{"mode": "default"}, PowerError("read")]):
            self.power.fail = True
            d = self.engine.run("mode", "fast")
        self.assertFalse(d["locked"])
        self.assertEqual(d["power"]["mode"], "default")
        self.assertEqual(d["powerError"], "Помилка помічника")
        self.power.fail = False
        self.assertEqual(self.engine.run("mode", "fast")["power"]["mode"], "fast")


if __name__=="__main__":
    unittest.main()
