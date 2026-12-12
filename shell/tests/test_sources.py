# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only hardware-source tests with temporary synthetic sysfs/procfs."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))
from sources import AMBIENT_MAX_AGE, AMBIENT_STATE, Sources, Tone, clock_data, entries


class Fixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.sources = Sources(self.root)

    def put(self, rel, val):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(val), encoding="utf-8")
        return p

    def battery(self, percent, status, online):
        self.put("sys/class/power_supply/test-battery/type", "Battery")
        self.put("sys/class/power_supply/test-battery/capacity", percent)
        self.put("sys/class/power_supply/test-battery/status", status)
        self.put("sys/class/power_supply/test-usb/type", "USB")
        self.put("sys/class/power_supply/test-usb/online", online)
        return self.sources.battery()

    def wifi(self, state, link):
        (self.root / "sys/class/net/example0/wireless").mkdir(parents=True, exist_ok=True)
        self.put("sys/class/net/example0/operstate", state)
        self.put("proc/net/wireless", "Inter-| sta\n face | link\nother0: 0000 70. -30. -95.\n"
                 f" example0: 0000 {link} -50. -90. 0 0 0 0 0 0\n")
        return self.sources.wifi()

    def radio(self, soft, hard):
        self.put("sys/class/rfkill/rfkill9/type", "bluetooth")
        self.put("sys/class/rfkill/rfkill9/soft", soft)
        self.put("sys/class/rfkill/rfkill9/hard", hard)
        return self.sources.bluetooth()

    def test_battery_all_states_and_boundaries(self):
        for percent, status, online, state, severity in [
            (84,"Discharging",0,"battery","normal"),
            (21,"Discharging",0,"battery","normal"),
            (20,"Discharging",0,"battery","low"),
            (11,"Discharging",0,"battery","low"),
            (10,"Discharging",0,"battery","critical"),
            (0,"Discharging",0,"battery","critical"),
            (64,"Charging",1,"charging","normal"),
            (64,"Charging",0,"charging","normal"),
            (10,"Charging",1,"charging","critical"),
            (80,"Not charging",1,"plug","normal"),
            (100,"Full",1,"plug","normal"),
            (100,"Full",0,"battery","normal"),
            (80,"Not charging",0,"battery","normal"),
        ]:
            with self.subTest(percent=percent,status=status,online=online):
                self.assertEqual(self.battery(percent,status,online),
                                 dict(state=state,percent=percent,severity=severity))

    def test_battery_unknown(self):
        self.assertEqual(self.sources.battery()["state"],"unknown")
        for percent,status,online in [
            ("garbage","Discharging",0),(-1,"Discharging",0),
            (101,"Discharging",0),(90,"Unknown",0),(90,"nonsense",0),
            (80,"Full","garbage"),
        ]:
            with self.subTest(percent=percent,status=status,online=online):
                self.assertEqual(self.battery(percent,status,online)["state"],"unknown")

    def test_battery_missing_and_reappearing(self):
        self.battery(84,"Discharging",0)
        p = self.root / "sys/class/power_supply/test-battery/capacity"
        p.unlink()
        self.assertEqual(self.sources.battery()["state"],"unknown")
        self.put("sys/class/power_supply/test-battery/capacity",75)
        self.assertEqual(self.sources.battery()["percent"],75)
        # Type, not a hardcoded device name.
        p.parent.rename(p.parent.with_name("another-name"))
        self.assertEqual(self.sources.battery()["percent"],75)

    def test_battery_mains_and_multiple_devices(self):
        self.battery(80,"Not charging",0)
        self.put("sys/class/power_supply/ac/type","Mains")
        self.put("sys/class/power_supply/ac/online",1)
        self.assertEqual(self.sources.battery()["state"],"plug")
        self.put("sys/class/power_supply/another/type","Battery")
        self.assertEqual(self.sources.battery()["state"],"unknown")

    def test_tablet_battery_with_hid_device_battery(self):
        expected = self.battery(84, "Discharging", 0)
        for key, value in {"type": "Battery", "scope": "Device", "capacity": 10,
                           "status": "Discharging"}.items():
            self.put("sys/class/power_supply/hid-keyboard-battery/" + key, value)
        # Both older batteries (no scope) and explicit System are supported.
        self.assertEqual(self.sources.battery(), expected)
        scope = self.put("sys/class/power_supply/test-battery/scope", "System")
        self.assertEqual(self.sources.battery(), expected)
        scope.write_text("unexpected")
        self.assertEqual(self.sources.battery()["state"], "unknown")

    def test_unreadable_scope_is_unknown(self):
        self.battery(84, "Discharging", 0)
        original = Path.read_text
        def read(path, *args, **kwargs):
            if path.name == "scope":
                raise PermissionError("scope")
            return original(path, *args, **kwargs)
        with patch.object(Path, "read_text", read):
            self.assertEqual(self.sources.battery()["state"], "unknown")

    def test_directory_errors_are_not_absence(self):
        for error in (PermissionError("denied"), OSError("I/O error"), NotADirectoryError("not a directory")):
            with self.subTest(error=type(error).__name__), patch.object(Path, "iterdir", side_effect=error):
                with self.assertRaises(type(error)):
                    entries(self.root)
                self.assertEqual(self.sources.battery()["state"], "unknown")
                self.assertEqual(self.sources.wifi()["state"], "unknown")
                self.assertEqual(self.sources.bluetooth(), "unknown")
        with patch.object(Path, "iterdir", side_effect=FileNotFoundError("missing")):
            self.assertEqual(entries(self.root), [])
            self.assertEqual(self.sources.bluetooth(), "absent")
        (self.root / "sys/class/rfkill").mkdir(parents=True)
        self.assertEqual(self.sources.bluetooth(), "absent")

    def test_full_without_charger_device(self):
        import shutil
        self.battery(100,"Full",0)
        shutil.rmtree(self.root/"sys/class/power_supply/test-usb")
        self.assertEqual(self.sources.battery(),dict(state="battery",percent=100,severity="normal"))
        (self.root/"sys/class/power_supply/unreadable-type").mkdir()
        self.assertEqual(self.sources.battery()["state"],"unknown")

    def test_full_no_readable_online_is_unknown(self):
        self.battery(100,"Full",1)
        (self.root/"sys/class/power_supply/test-usb/online").unlink()
        self.assertEqual(self.sources.battery()["state"],"unknown")

    def test_wifi_quality(self):
        for quality,arcs in [(0,0),(1,1),(23,1),(24,2),(35,2),(46,2),(47,3),(70,3),("35.",2)]:
            with self.subTest(quality=quality):
                self.assertEqual(self.wifi("up",quality),dict(state="up",arcs=arcs))

    def test_wifi_down_and_missing(self):
        self.assertEqual(self.sources.wifi(),dict(state="unknown",arcs=0))
        self.assertEqual(self.wifi("down","bad"),dict(state="down",arcs=0))
        (self.root/"sys/class/net/example0/operstate").unlink()
        self.assertEqual(self.sources.wifi()["state"],"unknown")

    def test_wifi_invalid_quality(self):
        for quality in (-1,71,"bad","NaN","inf"):
            with self.subTest(quality=quality):
                self.assertEqual(self.wifi("up",quality)["state"],"unknown")
        (self.root/"proc/net/wireless").unlink()
        self.assertEqual(self.sources.wifi()["state"],"unknown")

    def test_wifi_up_without_matching_wireless_line(self):
        self.wifi("up", 70)
        self.put("proc/net/wireless", "Inter-| sta\nother0: 0000 70. -30. -95.\n")
        self.assertEqual(self.sources.wifi(), dict(state="unknown", arcs=0))

    def test_bluetooth_states(self):
        self.assertEqual(self.sources.bluetooth(),"absent")
        for soft,hard,result in [(1,0,"off"),(0,1,"off"),(1,1,"off"),(0,0,"on"),(0,"bad","unknown")]:
            with self.subTest(soft=soft,hard=hard):
                self.assertEqual(self.radio(soft,hard),result)
        (self.root/"sys/class/rfkill/rfkill9/type").unlink()
        self.assertEqual(self.sources.bluetooth(),"unknown")

    def test_bluetooth_non_bluetooth_ignored(self):
        self.put("sys/class/rfkill/rfkill1/type","wlan")
        self.put("sys/class/rfkill/rfkill1/soft",0)
        self.put("sys/class/rfkill/rfkill1/hard",0)
        self.assertEqual(self.sources.bluetooth(),"absent")

    def test_multiple_bluetooth_radios(self):
        self.radio(1, 0)
        self.put("sys/class/rfkill/rfkill2/type", "bluetooth")
        for soft, hard, expected in ((1, 0, "off"), (0, 0, "on"), (0, "bad", "unknown")):
            with self.subTest(soft=soft, hard=hard):
                self.put("sys/class/rfkill/rfkill2/soft", soft)
                self.put("sys/class/rfkill/rfkill2/hard", hard)
                self.assertEqual(self.sources.bluetooth(), expected)
        self.radio(0, 0)
        self.assertEqual(self.sources.bluetooth(), "on")
        self.radio(1, 0)
        self.put("sys/class/rfkill/rfkill2/hard", 1)
        self.put("sys/class/rfkill/rfkill-unclassified/type", "")
        (self.root / "sys/class/rfkill/rfkill-unclassified/type").unlink()
        self.assertEqual(self.sources.bluetooth(), "unknown")

    def test_screen_generation_reader_and_fallback(self):
        self.assertIsNone(self.sources.screen_generation())
        path=self.put("run/sklo-powerkey/screen-gen","123456789\n")
        path.parent.chmod(0o755)
        path.chmod(0o644)
        self.assertEqual(self.sources.screen_generation(),123456789)
        for value in ("-1\n","1 2\n","9"*100,"1","1\n2\n"):
            path.write_text(value)
            self.assertIsNone(self.sources.screen_generation())
        path.write_text("42\n")
        path.chmod(0o666)
        self.assertIsNone(self.sources.screen_generation())
        path.unlink()
        elsewhere=self.put("unrelated","42\n")
        path.symlink_to(elsewhere)
        self.assertIsNone(self.sources.screen_generation())
        path.unlink()
        os.mkfifo(path)
        self.assertIsNone(self.sources.screen_generation())

    def test_ambient_uses_only_service_state_even_with_iio_present(self):
        prefix = "sys/bus/iio/devices/iio:device17/"
        self.put(prefix + "in_illuminance_raw", 40000)
        self.put(prefix + "in_illuminance_scale", .001)
        self.assertIsNone(self.sources.ambient_lux())
        self.put(AMBIENT_STATE, "lux=616.6 want=242 cur=235\n")
        self.assertEqual(self.sources.ambient_lux(), 616.6)
        self.put(AMBIENT_STATE, "lux=0.0 want=1 cur=2\n")
        self.assertEqual(self.sources.ambient_lux(), 0)

    def test_ambient_state_rejects_malformed_and_oversized_records(self):
        for data in (b"", b"lux=616.6 want=242", b"lux=616.6 want=242 cur=235",
                     b"lux=NaN want=242 cur=235\n", b"lux=-1.0 want=242 cur=235\n",
                     b"lux=1.0 want=? cur=235\n", b"lux=1.0 want=2 cur=3\n\xff",
                     b"lux=" + b"9" * 130 + b".0 want=242 cur=235\n"):
            with self.subTest(data=data):
                path = self.put(AMBIENT_STATE, "")
                path.write_bytes(data)
                self.assertIsNone(self.sources.ambient_lux())

    def test_ambient_state_rejects_stale_and_future_mtimes(self):
        path = self.put(AMBIENT_STATE, "lux=616.6 want=242 cur=235\n")
        mtime = path.stat().st_mtime
        with patch("sources.time.time", return_value=mtime + AMBIENT_MAX_AGE):
            self.assertEqual(self.sources.ambient_lux(), 616.6)
        for now in (mtime - 1, mtime + AMBIENT_MAX_AGE + 1):
            with self.subTest(now=now), patch("sources.time.time", return_value=now):
                self.assertIsNone(self.sources.ambient_lux())

    def test_ambient_state_refuses_symlink_and_fifo(self):
        target = self.put("run/elsewhere", "lux=616.6 want=242 cur=235\n")
        state = self.root / AMBIENT_STATE
        state.parent.mkdir()
        state.symlink_to(target)
        self.assertIsNone(self.sources.ambient_lux())
        state.unlink()
        os.mkfifo(state)
        self.assertIsNone(self.sources.ambient_lux())


class ToneTests(unittest.TestCase):
    def test_first_sample(self):
        for lux,expected in [(40,"day"),(100,"day"),(39,"night"),(10,"night"),(None,"night")]:
            self.assertEqual(Tone().update(lux,0),expected)

    def test_exact_hold_both_directions(self):
        t = Tone()
        self.assertEqual(t.update(0,0),"night")
        self.assertEqual(t.update(40,2),"night")
        self.assertEqual(t.update(50,21.999),"night")
        self.assertEqual(t.update(40,22),"day")
        self.assertEqual(t.update(10,24),"day")
        self.assertEqual(t.update(9,43.999),"day")
        self.assertEqual(t.update(10,44),"night")

    def test_oscillation_resets_hold(self):
        t = Tone()
        t.update(9,0)
        for i in range(2,100,2):
            self.assertEqual(t.update(40 if i%4==0 else 39,i),"night")
        t = Tone()
        t.update(80,0)
        for i in range(2,100,2):
            self.assertEqual(t.update(10 if i%4==0 else 11,i),"day")

    def test_middle_band_preserves_tone(self):
        t=Tone()
        t.update(80,0)
        self.assertEqual(t.update(20,100),"day")
        t=Tone()
        t.update(0,0)
        self.assertEqual(t.update(20,100),"night")

    def test_loss_resets_pending_but_not_tone(self):
        t=Tone()
        t.update(50,0)
        t.update(0,2)
        self.assertEqual(t.update(None,21),"day")
        self.assertEqual(t.update(0,22),"day")
        self.assertEqual(t.update(0,41),"day")
        self.assertEqual(t.update(0,42),"night")
        self.assertEqual(t.update(None,100),"night")

    def test_manual_ignores_sensor(self):
        for mode in ("day","night"):
            t=Tone(mode)
            for i,lux in enumerate((0,100,None,0,100)):
                self.assertEqual(t.update(lux,i*100),mode)

    def test_custom_thresholds(self):
        t=Tone(day_lux=60,night_lux=5,hold_s=4)
        self.assertEqual(t.update(40,0),"night")
        self.assertEqual(t.update(60,1),"night")
        self.assertEqual(t.update(60,5),"day")
        self.assertEqual(t.update(5,6),"day")
        self.assertEqual(t.update(5,10),"night")


class ClockTests(unittest.TestCase):
    def test_clock_and_date(self):
        for hour in range(24):
            for minute in (0,1,9,10,59):
                self.assertEqual(clock_data(datetime(2026,1,5,hour,minute)),
                                 {"clock":f"{hour:02}:{minute:02}","date":"Понеділок, 5 січня"})

    def test_midnight_and_minute(self):
        self.assertEqual(clock_data(datetime(2026,12,1,23,59,59)),
                         {"clock":"23:59","date":"Вівторок, 1 грудня"})
        self.assertEqual(clock_data(datetime(2026,12,2,0,0)),
                         {"clock":"00:00","date":"Середа, 2 грудня"})


if __name__ == "__main__":
    unittest.main()
