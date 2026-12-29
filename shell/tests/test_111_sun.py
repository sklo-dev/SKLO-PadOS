# SPDX-License-Identifier: GPL-2.0-or-later
"""Тема «Авто» за сходом і заходом сонця."""
from datetime import datetime, timezone
from pathlib import Path
import os
import tempfile
import unittest
from zoneinfo import ZoneInfo

import sun

BERLIN = (52.5, 13.3667, "zone")
CET = ZoneInfo("Europe/Berlin")


def minutes(text):
    return int(text[:2]) * 60 + int(text[3:])


class SunTests(unittest.TestCase):
    def day(self, y, m, d, zone=CET):
        return datetime(y, m, d, 12, tzinfo=zone).timestamp()

    def test_times_match_almanac(self):
        # Берлін (альманах): 21.12 — 08:15 / 15:54; 21.06 — 04:43 / 21:33; 20.03 — 06:10 / 18:20.
        for date, rise, sets in (((2026, 12, 21), "08:15", "15:54"), ((2026, 6, 21), "04:43", "21:33"),
                                 ((2026, 3, 20), "06:10", "18:20")):
            got = sun.times(self.day(*date), BERLIN, CET)
            self.assertLessEqual(abs(minutes(got["rise"]) - minutes(rise)), 4, (date, got))
            self.assertLessEqual(abs(minutes(got["set"]) - minutes(sets)), 4, (date, got))

    def test_tone_and_polar_day(self):
        self.assertEqual(sun.tone(self.day(2026, 12, 28), BERLIN), "day")
        self.assertEqual(sun.tone(datetime(2026, 12, 28, 22, tzinfo=CET).timestamp(), BERLIN), "night")
        north = (78.2, 15.6, "zone")
        for month, value in ((6, "day"), (12, "night")):
            stamp = self.day(2026, month, 21, timezone.utc)
            self.assertEqual(sun.times(stamp, north, timezone.utc), {"rise": "", "set": ""})
            self.assertEqual(sun.tone(stamp, north), value)

    def test_place_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "etc").mkdir()
            self.assertIsNone(sun.place(root))
            self.assertIsNone(sun.SunClock(root).tone())
            self.assertEqual(sun.SunClock(root).info(), {})
            os.symlink("/usr/share/zoneinfo/America/New_York", root / "etc/localtime")
            (root / "usr/share/zoneinfo").mkdir(parents=True)
            (root / "usr/share/zoneinfo/zone.tab").write_text(
                "# код\tкоординати\tпояс\nDE\t+5230+01322\tEurope/Berlin\nUS\t+404251-0740023\tAmerica/New_York\tEastern\n")
            lat, lon, source = sun.place(root)
            self.assertEqual(source, "zone")
            self.assertAlmostEqual(lat, 40.714, 2)
            self.assertAlmostEqual(lon, -74.006, 2)
            (root / "etc/geolocation").write_text("48.14 # широта\n11.58\n0\n1000\n")
            self.assertEqual(sun.place(root), (48.14, 11.58, "place"))
            for bad in ("nan\n1\n", "91\n0\n", "текст\n", "48\n", ""):
                (root / "etc/geolocation").write_text(bad)
                self.assertEqual(sun.place(root)[2], "zone", bad)

    def test_clock_rereads_place_and_survives_time_jump(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / "etc").mkdir()
            now = [self.day(2026, 12, 28)]
            clock = sun.SunClock(root, wall=lambda: now[0], zone=lambda: CET)
            self.assertIsNone(clock.tone())
            (root / "etc/geolocation").write_text("52.5\n13.4\n")
            self.assertIsNone(clock.tone())
            now[0] -= 60
            self.assertEqual(clock.tone(), "day")
            self.assertEqual(clock.info()["source"], "place")


if __name__ == "__main__":
    unittest.main()
