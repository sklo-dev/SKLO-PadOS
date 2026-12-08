# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic native evdev records; no real input device or compositor."""
import copy
import importlib.machinery
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "sklo-gestures"
loader = importlib.machinery.SourceFileLoader("sklo_gestures", str(SCRIPT))
spec = importlib.util.spec_from_loader(loader.name, loader)
g = importlib.util.module_from_spec(spec)
sys.modules[loader.name] = g
loader.exec_module(g)
CONFIG = g.load_config(ROOT / "sklo-gestures.example.json")
AXES = g.Axes(0, 1536, 0, 2048)


class Fixture:
    def __init__(self, transform="normal", scale=2, offset=(0, 0),
                 axes=AXES, dry_run=False, fail=None):
        self.cfg = copy.deepcopy(CONFIG)
        self.calls = []
        self.logs = []
        self.axes = axes
        self.fail = fail
        self.transform = transform
        w, h = ((2048, 1536) if transform in ("90", "270") else (1536, 2048))
        self.output = [{
            "name": "DSI-1", "active": True, "scale": scale,
            "transform": transform, "rect": {"x": offset[0], "y": offset[1],
                                             "width": round(w/scale), "height": round(h/scale)}
        }]
        self.sway = g.Sway(self.cfg, dry_run, True, self.run, self.logs.append, preferences=lambda:dict(g.GESTURE_DEFAULTS,swipe4_up=True))
        self.rec = g.Recognizer(self.cfg, True, self.logs.append)
        self.stream = g.EventStream(axes, 0, 4, self.rec, self.sway.handle)

    def run(self, args, **kwargs):
        self.calls.append(args)
        assert not kwargs.get("shell")
        assert kwargs["timeout"] > 0
        if self.fail == "absent":
            raise FileNotFoundError("sensitive exception")
        if "-t" in args:
            return subprocess.CompletedProcess(args, 0, json.dumps(self.output), "")
        if self.fail == "press" and "cursor press" in args[-1]:
            return subprocess.CompletedProcess(args, 1, "", "sensitive output")
        if self.fail == "set" and "cursor set" in args[-1]:
            return subprocess.CompletedProcess(args, 0, '[{"success":false,"error":"sensitive"}]', "")
        return subprocess.CompletedProcess(args, 0, '[{"success":true}]', "")

    @property
    def commands(self):
        return [a[-1] for a in self.calls if "--" in a]

    @staticmethod
    def event(ms, typ, code, val):
        us = int(ms*1000)
        return g.EVENT.pack(100+us//1000000, us%1000000, typ, code, val)

    def frame(self, ms, changes=(), split=False):
        data = b"".join(self.event(ms, *e) for e in changes)
        data += self.event(ms, g.EV_SYN, g.SYN_REPORT, 0)
        if split:
            for i in range(0, len(data), 13):
                self.stream.feed(data[i:i+13])
        else:
            self.stream.feed(data)

    def down(self, ms, points, first=0, split=False):
        events = []
        for i, (x, y) in enumerate(points, first):
            events += [(3, 47, i), (3, 57, 100+i), (3, 53, x), (3, 54, y)]
        self.frame(ms, events, split)

    def move(self, ms, points, first=0):
        events = []
        for i, (x, y) in enumerate(points, first):
            events += [(3, 47, i), (3, 53, x), (3, 54, y)]
        self.frame(ms, events)

    def up(self, ms, slots):
        self.frame(ms, [e for i in slots for e in [(3, 47, i), (3, 57, -1)]])

    def tap(self):
        self.down(0, [(384, 512), (768, 1024)], split=True)
        self.up(150, [0, 1])

    def swipe(self, n, dx, dy):
        points = [(550+i*120, 650+i*80) for i in range(n)]
        self.down(0, points)
        self.move(200, [(x+dx, y+dy) for x, y in points])
        self.up(240, range(n))


class GestureTests(unittest.TestCase):
    def assert_no_calls(self, f):
        self.assertEqual(f.calls, [])

    def check_click(self, f, x, y):
        f.tap()
        self.assertEqual(f.calls, [
            ["swaymsg", "-r", "-t", "get_outputs"],
            ["swaymsg", "-r", "--", f"seat seat0 cursor set {x} {y}"],
            ["swaymsg", "-r", "--", "seat seat0 cursor press button3"],
            ["swaymsg", "-r", "--", "seat seat0 cursor release button3"],
        ])
        self.assertIn("tap2", f.logs)

    def test_tap2_portrait_scale_2(self):
        self.check_click(Fixture(), 288, 384)

    def test_tap2_transform_90(self):
        self.check_click(Fixture("90"), 640, 288)

    def test_tap2_transform_270(self):
        self.check_click(Fixture("270"), 384, 480)

    def test_tap2_transform_180_and_offset(self):
        self.check_click(Fixture("180", offset=(-768, 30)), -288, 670)

    def test_tap2_scale_1_nonzero_axes(self):
        f = Fixture(scale=1, axes=g.Axes(100, 1636, 200, 2248))
        f.down(0, [(484, 712), (868, 1224)])
        f.up(150, [0, 1])
        self.assertEqual(f.commands[0], "seat seat0 cursor set 576 768")

    def test_tap2_inclusive_boundaries(self):
        f = Fixture()
        f.down(0, [(384, 512)])
        f.down(100, [(768, 1024)], 1)
        f.move(120, [(422, 512), (806, 1024)])  # < 3 mm
        f.up(180, [0])
        f.up(200, [1])
        self.assertEqual(len(f.commands), 3)

    def test_swipe3_left(self):
        f = Fixture()
        f.swipe(3, -300, 0)
        self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_swipe3_right(self):
        f = Fixture()
        f.swipe(3, 300, 0)
        self.assertEqual(f.commands, ["workspace prev_on_output"])

    def test_swipe4_up(self):
        f = Fixture()
        f.swipe(4, 0, -300)
        self.assertEqual(f.commands, ['workspace "дім"'])

    def test_swipe_transform_90(self):
        f = Fixture("90")
        f.swipe(3, 0, 300)
        self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_swipe_transform_270(self):
        f = Fixture("270")
        f.swipe(3, 0, -300)
        self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_one_finger(self):
        f = Fixture()
        f.down(0, [(384, 512)])
        f.up(120, [0])
        self.assert_no_calls(f)

    def test_two_finger_scroll(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.move(60, [(384, 612), (768, 1124)])
        f.up(140, [0, 1])
        self.assert_no_calls(f)

    def test_two_finger_delayed(self):
        f = Fixture()
        f.down(0, [(384, 512)])
        f.down(101, [(768, 1024)], 1)
        f.up(190, [0, 1])
        self.assert_no_calls(f)

    def test_two_finger_hold(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.up(201, [0, 1])
        self.assert_no_calls(f)

    def test_two_finger_move_four_mm(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.move(50, [(435, 512), (819, 1024)])  # 3.984375 mm
        f.up(150, [0, 1])
        self.assert_no_calls(f)

    def test_two_finger_pinch_and_return(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.move(50, [(435, 512), (717, 1024)])
        f.move(90, [(384, 512), (768, 1024)])
        f.up(150, [0, 1])
        self.assert_no_calls(f)

    def test_five_fingers(self):
        f = Fixture()
        f.swipe(5, -300, 0)
        self.assert_no_calls(f)

    def test_swipe_mixed_directions(self):
        f = Fixture()
        f.down(0, [(550, 650), (670, 730), (790, 810)])
        f.move(150, [(250, 650), (970, 730), (490, 810)])
        f.up(180, [0, 1, 2])
        self.assert_no_calls(f)

    def test_swipe_reverse_then_end_in_same_direction(self):
        f = Fixture()
        f.down(0, [(550, 650), (670, 730), (790, 810)])
        f.move(100, [(250, 650), (370, 730), (490, 810)])
        f.move(140, [(400, 650), (520, 730), (640, 810)])
        f.move(180, [(250, 650), (370, 730), (490, 810)])
        f.up(220, [0, 1, 2])
        self.assert_no_calls(f)

    def test_swipe_diagonal_mixed_axis(self):
        f = Fixture()
        f.swipe(3, -300, -300)
        self.assertEqual(f.commands, [])

    def test_bad_cycle_does_not_accumulate_contact_ids(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.frame(30, [(3,47,0), (3,57,222)])
        self.assertTrue(f.rec.blocked)
        self.assertEqual(f.rec.contacts, {})
        f.up(150, [0, 1])
        self.assert_no_calls(f)
        f.down(200, [(384, 512), (768, 1024)])
        f.up(350, [0, 1])
        self.assertEqual(len(f.commands), 3)

    def test_swipe_early_lift(self):
        f = Fixture()
        f.down(0, [(550, 650), (670, 730), (790, 810)])
        f.move(50, [(540, 650), (660, 730), (780, 810)])
        f.up(70, [0])
        f.move(150, [(370, 730), (490, 810)], 1)
        f.up(190, [1, 2])
        self.assert_no_calls(f)

    def test_swipe_long_hold(self):
        f = Fixture()
        f.down(0, [(550, 650), (670, 730), (790, 810)])
        f.move(1001, [(250, 650), (370, 730), (490, 810)])
        f.up(1050, [0, 1, 2])
        self.assert_no_calls(f)

    def test_swipe_strict_threshold(self):
        f = Fixture()
        f.swipe(3, -160, 0)  # exactly 80 logical px, not greater
        self.assertEqual(f.commands, [])

    def test_syn_dropped(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.stream.feed(f.event(50, 0, 3, 0))
        f.up(80, [0, 1])
        self.assertTrue(f.stream.needs_snapshot)
        self.assert_no_calls(f)
        f.stream.resync(0, {i:g.Slot() for i in range(5)})
        f.tap()
        self.assertEqual(len(f.commands), 3)

    def test_resync_with_active_contacts(self):
        f = Fixture()
        slots = {i:g.Slot() for i in range(5)}
        slots[0] = g.Slot(100, 384, 512)
        slots[1] = g.Slot(101, 768, 1024)
        f.stream.resync(0, slots)
        f.up(100, [0, 1])
        self.assert_no_calls(f)
        f.down(200, [(384, 512), (768, 1024)])
        f.up(350, [0, 1])
        self.assertEqual(len(f.commands), 3)

    def test_replacement_same_slot(self):
        f = Fixture()
        f.down(0, [(384, 512), (768, 1024)])
        f.frame(50, [(3,47,0), (3,57,-1), (3,57,222)])
        f.up(150, [0, 1])
        self.assert_no_calls(f)

    def test_timestamp_backwards(self):
        f = Fixture()
        f.down(100, [(384, 512), (768, 1024)])
        f.up(50, [0, 1])
        self.assert_no_calls(f)

    def test_dry_run_no_action_or_coordinates_in_log(self):
        f = Fixture(dry_run=True)
        f.tap()
        self.assertEqual(f.commands, [])
        self.assertIn("tap2", f.logs)
        self.assertIn("<x> <y>", " ".join(f.logs))
        self.assertNotIn("288 384", " ".join(f.logs))

    def test_missing_sway_not_fatal(self):
        f = Fixture(fail="absent")
        f.tap()
        self.assertEqual(f.commands, [])
        self.assertNotIn("sensitive", " ".join(f.logs))
        f.fail = None
        f.down(200, [(384, 512), (768, 1024)])
        f.up(350, [0, 1])
        self.assertEqual(len(f.commands), 3)

    def test_release_attempt_after_press_failure(self):
        f = Fixture(fail="press")
        f.tap()
        self.assertEqual(f.commands[-1], "seat seat0 cursor release button3")
        self.assertNotIn("sensitive", " ".join(f.logs))

    def test_no_press_after_failed_cursor_set(self):
        f = Fixture(fail="set")
        f.tap()
        self.assertEqual(f.commands, ["seat seat0 cursor set 288 384"])

    def test_missing_output(self):
        f = Fixture()
        f.output = []
        f.tap()
        self.assertEqual(f.commands, [])

    def test_config_command_as_single_argument(self):
        f = Fixture()
        action = 'workspace "example space"'
        f.cfg["actions"]["swipe3_left"] = action
        f.swipe(3, -300, 0)
        self.assertEqual(f.calls[-1], ["swaymsg", "-r", "--", action])


class ConfigAndDiscoveryTests(unittest.TestCase):
    def write(self, text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "config.json"
        path.write_text(text, encoding="utf-8")
        return path

    def test_invalid_json_exits_before_device(self):
        path = self.write("{invalid")
        with patch.object(g, "serve") as serve, patch.object(g, "find_device") as find:
            self.assertNotEqual(g.main(["--config", str(path)]), 0)
            serve.assert_not_called()
            find.assert_not_called()
        p = subprocess.run([sys.executable, str(SCRIPT), "--config", str(path)],
                           capture_output=True, text=True, timeout=5)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("помилка налаштувань", p.stderr)

    def test_unknown_keys(self):
        for text in ('{"actions":{},"unknown":1}',
                     '{"actions":{"tap5":"rightclick"}}',
                     '{"actions":{},"thresholds":{"unknown":1}}'):
            with self.subTest(text=text):
                with self.assertRaises(g.ConfigError):
                    g.load_config(self.write(text))

    def test_duplicate_and_invalid_values(self):
        for text in ('{"actions":{},"actions":{}}',
                     '{"actions":{},"thresholds":{"tap_move_mm":true}}',
                     '{"actions":{},"thresholds":{"tap_move_mm":NaN}}',
                     '{"actions":{"tap2":""}}',
                     '{"actions":{},"seat":"bad; command"}'):
            with self.subTest(text=text):
                with self.assertRaises(g.ConfigError):
                    g.load_config(self.write(text))

    def test_extreme_numeric_threshold_rejected(self):
        path = self.write('{"actions":{},"thresholds":{"tap_move_mm":' + '9'*400 + '}}')
        with self.assertRaises(g.ConfigError):
            g.load_config(path)

    def test_snapshot_retries_if_new_frame_arrives(self):
        # Device methods use only disposable fixtures/mocks here.
        device = object.__new__(g.Device)
        device.fd = 42
        f = Fixture()
        device.stream = f.stream
        old = (0, {i:g.Slot() for i in range(5)})
        new_slots = {i:g.Slot() for i in range(5)}
        new_slots[0] = g.Slot(555, 384, 512)
        with patch.object(g.os, "read", side_effect=BlockingIOError), \
             patch.object(g, "snapshot", side_effect=[old, (0,new_slots)]) as snap, \
             patch.object(g.select, "select", side_effect=[([42],[],[]), ([],[],[])]):
            device.resnapshot()
        self.assertEqual(snap.call_count, 2)
        self.assertTrue(f.rec.blocked)
        self.assertEqual(f.stream.slots[0].tracking, 555)

    def test_device_open_flags_and_keyboard_rejection(self):
        # Even if the sysfs path raced, verify the opened name and close.
        with patch.object(g.os, "open", return_value=42) as op, \
             patch.object(g.os, "close") as close, \
             patch.object(g, "query", side_effect=[(g.SENSOR+" Keyboard").encode()+b"\x00",bytes(8)]):
            with self.assertRaises(OSError):
                g.Device("/dev/input/event99", CONFIG, None)
        flags = op.call_args.args[1]
        self.assertEqual(flags & g.os.O_ACCMODE, g.os.O_RDONLY)
        self.assertTrue(flags & g.os.O_NONBLOCK)
        close.assert_called_once_with(42)

    def test_discovery_only_exact_sensor_name(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, value in (("event11", g.SENSOR), ("event12", g.SENSOR+" Keyboard"),
                                ("event3", "Other keyboard")):
                p = root/name/"device"
                p.mkdir(parents=True)
                (p/"name").write_text(value)
            self.assertEqual(g.find_device(root, Path("/dev/input")), Path("/dev/input/event11"))
            (root/"event11").rename(root/"event42")
            self.assertEqual(g.find_device(root, Path("/dev/input")), Path("/dev/input/event42"))
            p = root/"event7"/"device"
            p.mkdir(parents=True)
            (p/"name").write_text(g.SENSOR)
            self.assertIsNone(g.find_device(root))


if __name__ == "__main__":
    unittest.main()
