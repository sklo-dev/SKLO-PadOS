# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure sysfs, clock and durable-mode tests; no real battery, helper or sleep."""
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch
from battery_calibration import Calibration, Store, sample_sysfs, DWELL, REST, NAME, PARTS
from power_model import PowerError

BOOT1 = "11111111-1111-4111-8111-111111111111"
BOOT2 = "22222222-2222-4222-8222-222222222222"


class FakePower:
    def __init__(self):
        self.mode = "default"
        self.calls = []
        self.fail = False

    def refresh(self):
        return {"mode": self.mode}

    def charge(self, mode):
        self.calls.append(mode)
        if self.fail:
            raise PowerError("Помилка помічника")
        self.mode = mode
        return self.refresh()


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
        self.now, self.up, self.boot = 1796820000, 1000, BOOT1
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
                           lambda:(self.now,self.up,self.boot), self.guard)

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
        for _ in range(DWELL//30):
            self.advance(30)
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
        self.assertTrue(d["last"])
        self.assertEqual(self.reopen().run()["last"],d["last"])

    def test_full_dwell_break_and_reboot_resume(self):
        self.start()
        self.values(capacity=100,status="Full")
        self.engine.run()
        self.advance(30)
        self.assertEqual(self.engine.snapshot()["dwell"],30)
        self.advance(120)
        self.assertEqual(self.engine.snapshot()["dwell"],0)
        self.plug(False)
        self.advance(30)
        self.assertEqual(self.engine.snapshot()["dwell"],0)
        self.power.mode="default"
        self.plug(True)
        self.engine=self.reopen()
        self.assertEqual(self.engine.run()["stage"],"charge")
        self.assertEqual(self.engine.run("resume")["mode"],"travel")
        self.assertEqual(self.engine.run("cancel")["stage"],"cancelled")
        self.assertEqual(self.power.mode,"default")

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
        self.power.fail=True
        self.assertEqual(self.engine.run("start")["stage"],"starting")
        self.assertEqual(self.store.load()["original"],"default")
        self.power.fail=False
        self.engine=self.reopen()
        self.assertEqual(self.engine.run("cancel")["stage"],"cancelled")

    def test_bad_sensor_and_temperature(self):
        self.values(temp=500)
        self.assertEqual(self.engine.run("start")["stage"],"idle")
        self.assertEqual(self.power.calls,[])
        self.values(temp=250)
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
                    self.assertEqual(path.read_bytes(),previous_bytes)
                    self.assertEqual(self.engine.run("cancel")["stage"],"cancelled")
                finally:
                    os.umask(previous)

    def enter_final(self):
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
        self.assertTrue(d["error"])
        self.assertEqual(self.power.calls,[])


if __name__=="__main__":
    unittest.main()
