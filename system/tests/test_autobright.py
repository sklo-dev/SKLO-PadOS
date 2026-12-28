# SPDX-License-Identifier: GPL-2.0-or-later
"""sklo-autobright: ручний рівень стає поправкою, а не перебивається кривою."""
import importlib.util
import tempfile
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "usr/local/sbin/sklo-autobright"


class Stop(Exception):
    pass


class AutobrightTests(unittest.TestCase):
    def setUp(self):
        loader = SourceFileLoader("sklo_autobright", str(SCRIPT))
        self.m = importlib.util.module_from_spec(importlib.util.spec_from_loader("sklo_autobright", loader))
        loader.exec_module(self.m)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in ("bl", "als", "keys", "run"):
            (self.root / name).mkdir()
        self.m.BL, self.m.KEYS_LED = str(self.root / "bl"), str(self.root / "keys")
        self.m.STATE, self.m.KEYS_STATE = str(self.root / "run/state"), str(self.root / "run/keys")
        self.m.CONF, self.m.OFF_FLAG = str(self.root / "conf"), str(self.root / "off")
        self.m.find_als = lambda: str(self.root / "als")
        self.m.syslog.syslog = lambda *a: None
        self.put("als/in_illuminance_scale", "1")
        self.put("bl/bl_power", 0)
        self.light(100)
        self.put("bl/brightness", 140)
        self.clock = 0.0

    def put(self, name, value):
        (self.root / name).write_text(str(value))

    def light(self, lux):
        self.put("als/in_illuminance_raw", lux)

    def level(self):
        return int((self.root / "bl/brightness").read_text())

    def run_steps(self, events, until):
        """events: {секунда: дія}; час іде лише через sleep служби."""
        events = dict(events)

        def sleep(seconds):
            self.clock += seconds
            for moment in sorted(events):
                if moment <= self.clock:
                    events.pop(moment)()
            if self.clock >= until:
                raise Stop
        self.m.time.sleep, saved = sleep, self.m.time.sleep
        self.m.time.monotonic, saved_clock = (lambda: self.clock), self.m.time.monotonic
        try:
            with self.assertRaises(Stop):
                self.m.main()
        finally:
            self.m.time.sleep, self.m.time.monotonic = saved, saved_clock

    def test_curve_followed_without_manual_choice(self):
        self.run_steps({5: lambda: self.light(5)}, 60)
        self.assertAlmostEqual(self.level(), 16, delta=3)

    def test_manual_level_stays_and_follows_light(self):
        seen = []
        self.run_steps({5: lambda: self.put("bl/brightness", 70),
                        40: lambda: seen.append(self.level()),
                        41: lambda: self.light(800)}, 90)
        self.assertEqual(seen, [70])
        self.assertAlmostEqual(self.level(), 128, delta=16)   # half of 255

    def test_choice_in_the_dark_is_kept_exactly(self):
        seen = []
        self.light(0)
        self.put("bl/brightness", 1)
        self.run_steps({5: lambda: self.put("bl/brightness", 76), 20: lambda: self.light(1),
                        40: lambda: seen.append(self.level()), 41: lambda: self.light(100)}, 90)
        self.assertEqual(seen, [76])
        self.assertGreater(self.level(), 200)

    def test_wake_level_is_not_a_choice(self):
        def off():
            self.put("bl/brightness", 0); self.put("bl/bl_power", 4)

        def on():
            self.put("bl/bl_power", 0); self.put("bl/brightness", 31)
        self.run_steps({5: off, 10: on}, 60)
        self.assertAlmostEqual(self.level(), 140, delta=17)

    def test_choice_during_ramp_wins(self):
        self.run_steps({5: lambda: self.light(800), 8.3: lambda: self.put("bl/brightness", 50)}, 60)
        self.assertLess(self.level(), 70)

    def test_bias_is_limited(self):
        self.assertEqual(self.m.biased(10, self.m.bias_for(255, 1)), 40)
        self.assertEqual(self.m.biased(40, self.m.bias_for(1, 255)), 10)


if __name__ == "__main__":
    unittest.main()
