# SPDX-License-Identifier: GPL-2.0-or-later
"""Review regressions, compressed MT B frames, and the service loop offline."""
from contextlib import ExitStack
import copy
import io
import json
import random
import struct
import unittest
from unittest.mock import Mock, patch

from test_gestures import CONFIG, ROOT, Fixture, g


class SwipeThresholdTests(unittest.TestCase):
    points = [(550, 650), (670, 730), (790, 810), (910, 890)]

    def test_touchdown_roll_then_30mm_swipe(self):
        for n in (3, 4):
            with self.subTest(fingers=n):
                f = Fixture()
                f.cfg["actions"][f"swipe{n}_left"] = "workspace next_on_output"
                f.down(0, self.points[:1])
                # ~2.5 mm along X with 1.8 mm sideways would lock a false
                # direction at the old tap threshold before all fingers land.
                f.move(20, [(518, 673)])
                f.down(30, self.points[1:n], first=1)
                f.move(200, [(x-384, y) for x, y in self.points[:n]])
                f.up(220, range(n))
                self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_release_coasting_5mm_in_20ms(self):
        for n in (3, 4):
            with self.subTest(fingers=n):
                f = Fixture()
                f.cfg["actions"][f"swipe{n}_left"] = "workspace next_on_output"
                f.down(0, self.points[:n])
                f.move(180, [(x-384, y) for x, y in self.points[:n]])
                f.up(200, [0])
                f.move(210, [(x-448, y) for x, y in self.points[1:n]], first=1)
                f.up(220, range(1, n))
                self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_release_reversal_sideways_excess_distance_or_time_rejected(self):
        for dx, dy, end in ((64, 0, 220), (0, 64, 220), (-110, 0, 220), (-64, 0, 281)):
            with self.subTest(dx=dx, dy=dy, end=end):
                f = Fixture()
                f.down(0, self.points[:3])
                f.move(180, [(x-384, y) for x, y in self.points[:3]])
                f.up(200, [0])
                f.move(end-1, [(x-384+dx, y+dy) for x, y in self.points[1:3]], first=1)
                f.up(end, [1, 2])
                self.assertEqual(f.calls, [])

    def test_tap_move_threshold_does_not_change_swipe(self):
        f = Fixture()
        f.cfg["thresholds"]["tap_move_mm"] = 0.1
        f.down(0, self.points[:1])
        f.move(20, [(548, 652)])
        f.down(30, self.points[1:3], first=1)
        f.move(180, [(x-384, y) for x, y in self.points[:3]])
        f.up(200, [0])
        f.move(210, [(x-448, y) for x, y in self.points[1:3]], first=1)
        f.up(220, [1, 2])
        self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_swipe_thresholds_control_direction_and_release(self):
        for threshold, value in (("swipe_direction_mm", 2), ("swipe_turn_angle_deg", 1),
                                 ("swipe_reverse_mm", 1), ("swipe_release_mm", 4),
                                 ("swipe_release_ms", 10)):
            with self.subTest(threshold=threshold):
                f = Fixture()
                f.cfg["thresholds"][threshold] = value
                f.down(0, self.points[:3])
                f.move(20, [(x-32, y+23) for x, y in self.points[:3]])
                f.move(100, [(x-110, y+23) for x, y in self.points[:3]])
                f.move(180, [(x-384, y) for x, y in self.points[:3]])
                if threshold == "swipe_reverse_mm":
                    f.move(190, [(x-358, y) for x, y in self.points[:3]])
                f.up(200, [0])
                f.move(210, [(x-448, y) for x, y in self.points[1:3]], first=1)
                f.up(220, [1, 2])
                self.assertEqual(f.calls, [])


class ProtocolTests(unittest.TestCase):
    def assert_clean(self, f):
        self.assertTrue(all(s.tracking == -1 for s in f.stream.slots.values()))
        self.assertEqual(f.stream.previous, {})
        self.assertFalse(f.stream.bad)
        self.assertFalse(f.stream.changed)
        self.assertFalse(f.stream.dropped)
        self.assertFalse(f.stream.needs_snapshot)
        self.assertIsNone(f.stream.pending_since)
        self.assertFalse(f.rec.blocked)
        self.assertEqual(f.rec.contacts, {})
        self.assertEqual(f.rec.previous, set())
        self.assertEqual(f.rec.lift_points, {})
        self.assertIsNone(f.rec.first)
        self.assertIsNone(f.rec.first_lift)
        self.assertIsNone(f.rec.last)

    def test_new_contact_after_first_lift_recovers(self):
        for slot, tracking, lifted in ((1, 24, 1), (2, 159, 0)):
            with self.subTest(key=(slot, tracking)):
                f = Fixture()
                f.down(0, SwipeThresholdTests.points[:3])
                f.up(150, [lifted])
                # Slot 1 was released. Slot 2 is replaced without a -1.
                f.frame(160, [(3,47,slot), (3,57,tracking)], split=True)
                self.assertTrue(f.rec.blocked)
                self.assertEqual(f.rec.contacts, {})
                self.assertEqual(f.rec.lift_points, {})
                f.up(180, [0, 1, 2])
                self.assert_clean(f)
                self.assertEqual(f.calls, [])
                f.swipe(3, -300, 0)
                self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_incomplete_lift_snapshot_discards_candidate(self):
        f = Fixture()
        f.down(0, SwipeThresholdTests.points[:3])
        f.up(150, [0])
        del f.rec.lift_points[(1, 101)]
        f.up(180, [1, 2])
        self.assert_clean(f)
        self.assertEqual(f.calls, [])

    def test_random_protocol_frames_clear_on_all_up(self):
        for seed in range(32):
            with self.subTest(seed=seed):
                rng, f = random.Random(seed), Fixture()
                for ms in range(120):
                    events = []
                    for _ in range(rng.randrange(6)):
                        events.append((3, 47, rng.choice([0, 1, 2, 3, 4, 5])))
                        code, value = rng.choice([
                            (57, rng.choice([-2, -1, -1, 24, 159, 160, 161])),
                            (53, rng.choice([-1, 400, 800, 1537])),
                            (54, rng.choice([-1, 500, 1000, 2049])),
                        ])
                        events.append((3, code, value))
                    if rng.randrange(20) == 0:
                        events.insert(rng.randrange(len(events) + 1), (0, 3, 0))
                    f.frame(ms, events, split=rng.choice([True, False]))
                    if f.stream.needs_snapshot:
                        slots = {i: g.Slot(rng.choice([-1, -1, 24, 159]), 400, 500)
                                 for i in range(5)}
                        f.stream.resync(rng.randrange(5), slots)
                    if all(s.tracking == -1 for s in f.stream.slots.values()):
                        self.assert_clean(f)
                f.up(120, range(5))
                self.assert_clean(f)
                f.calls.clear()
                f.swipe(3, -300, 0)
                self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_current_slot_and_retained_coordinates_on_reuse(self):
        f = Fixture()
        # Current slot initially zero, and remains one after this frame.
        f.frame(0, [(3,57,100), (3,53,384), (3,54,512),
                    (3,47,1), (3,57,101), (3,53,768), (3,54,1024)], split=True)
        f.frame(100, [(3,57,-1), (3,47,0), (3,57,-1)])
        self.assertEqual(f.commands[0], "seat seat0 cursor set 288 384")
        f.calls.clear()
        # X/Y are unchanged in both reused slots; do not send them again.
        f.frame(200, [(3,57,200), (3,47,1), (3,57,201)])
        f.frame(300, [(3,57,-1), (3,47,0), (3,57,-1)])
        self.assertEqual(f.commands[0], "seat seat0 cursor set 288 384")

    def test_compressed_swipe_x_only_and_motion_in_release_frame(self):
        f = Fixture()
        f.down(0, [(550,650), (670,730), (790,810)])  # current slot 2
        f.frame(200, [(3,53,490), (3,57,-1), (3,47,1), (3,53,370), (3,57,-1),
                      (3,47,0), (3,53,250), (3,57,-1)])
        self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_y_only_motion_in_release_frame_rejects_tap(self):
        f = Fixture()
        f.down(0, [(384,512), (768,1024)])
        f.frame(100, [(3,54,1080), (3,57,-1), (3,47,0), (3,57,-1)])
        self.assertEqual(f.calls, [])

    def test_outside_coordinates_active_and_last_release_recover(self):
        for axis, value in ((53,-1), (53,1537), (54,-1), (54,2049)):
            for releasing in (False, True):
                with self.subTest(axis=axis, value=value, releasing=releasing):
                    f = Fixture()
                    f.down(0, [(384,512), (768,1024)])
                    events = [(3,axis,value)]
                    if releasing:
                        events += [(3,57,-1), (3,47,0), (3,57,-1)]
                    f.frame(50, events)
                    self.assertEqual(f.rec.blocked, not releasing)
                    if not releasing:
                        f.up(100, [0,1])
                    self.assertEqual(f.calls, [])
                    f.down(200, [(384,512), (768,1024)])
                    f.up(350, [0,1])
                    self.assertEqual(len(f.commands), 3)

    def test_invalid_slot_and_tracking_request_snapshot(self):
        for code, value in ((47,-1), (47,5), (57,-2)):
            with self.subTest(code=code, value=value):
                f = Fixture()
                f.down(0, [(384,512), (768,1024)])
                f.frame(50, [(3,code,value)])
                self.assertTrue(f.stream.needs_snapshot)
                self.assertTrue(f.rec.blocked)
                self.assertEqual(f.calls, [])

    def test_duplicate_tracking_ids_reject_cycle(self):
        f = Fixture()
        f.frame(0, [(3,57,100), (3,53,384), (3,54,512),
                    (3,47,1), (3,57,100), (3,53,768), (3,54,1024)])
        self.assertTrue(f.rec.blocked)
        f.up(100, [0,1])
        self.assertEqual(f.calls, [])
        f.down(200, [(384,512), (768,1024)])
        f.up(350, [0,1])
        self.assertEqual(len(f.commands), 3)

    def test_device_read_syn_dropped_drains_and_snapshots(self):
        f = Fixture()
        f.down(0, [(384,512), (768,1024)])
        device = object.__new__(g.Device)
        device.fd, device.stream = 42, f.stream
        data = (f.event(50,0,3,0) + f.event(50,3,57,-1)
                + f.event(50,0,0,0) + f.event(60,3,57,999))
        slots = {i:g.Slot() for i in range(5)}
        with patch.object(g.os, "read", side_effect=[data, b"queued stale data", BlockingIOError()]) as read, \
             patch.object(g, "snapshot", return_value=(0,slots)) as snap, \
             patch.object(g.select, "select", return_value=([],[],[])), patch.object(g, "log"):
            device.read()
        self.assertEqual(read.call_count, 3)
        snap.assert_called_once_with(42,0,4)
        self.assertIsNone(f.stream.pending_since)
        self.assertFalse(f.rec.blocked)
        self.assertFalse(f.stream.needs_snapshot)
        self.assertEqual(f.stream.buffer, b"")
        self.assertEqual(f.calls, [])
        f.tap()
        self.assertEqual(len(f.commands), 3)


class IPCAndConfigTests(unittest.TestCase):
    def test_transport_failure_is_private_and_recoverable(self):
        for sent in (False,True):
            for stage in ("geometry", "set", "press"):
                with self.subTest(sent=sent,stage=stage):
                    f = Fixture()
                    normal = f.request
                    def request(kind,value=""):
                        failing = ((stage == "geometry" and kind == g.GET_OUTPUTS)
                                   or (stage != "geometry" and f"cursor {stage}" in value))
                        if failing:
                            f.calls.append((kind,value))
                            raise g.IPCError(sent)
                        return normal(kind,value)
                    f.request = request
                    f.tap()
                    if stage == "geometry":
                        self.assertEqual(f.commands, [])
                        self.assertEqual(len(f.calls),2)
                    elif stage == "set":
                        self.assertEqual(len(f.commands),1 if sent else 2)
                    else:
                        self.assertEqual(f.commands[-1], "seat seat0 cursor release button3")
                        self.assertEqual(sum("cursor press" in c for c in f.commands),1 if sent else 2)
                    expected = ("результат команди sway невідомий; без повтору"
                                if sent and stage!="geometry" else "помилка IPC sway; служба продовжує роботу")
                    self.assertIn(expected,f.logs)
                    self.assertNotIn("sensitive", " ".join(f.logs))
                    f.calls.clear()
                    f.request = normal
                    f.down(200, [(384,512), (768,1024)])
                    f.up(350, [0,1])
                    self.assertEqual(len(f.commands), 3)

    def test_flipped_and_inactive_outputs_rejected(self):
        for transform in ("flipped", "flipped-90", "flipped-180", "flipped-270"):
            f = Fixture()
            f.output[0]["transform"] = transform
            with self.subTest(transform=transform), self.assertRaises(ValueError):
                g.parse_geometry(f.output, "DSI-1")
            f.tap()
            self.assertEqual(f.commands, [])
        f = Fixture()
        f.output[0]["active"] = False
        with self.assertRaises(ValueError):
            g.parse_geometry(f.output, "DSI-1")
        f.tap()
        self.assertEqual(f.commands, [])

    def test_invalid_config_constraints_before_serve(self):
        configs = [{"actions":{"swipe3_left":"rightclick"}},
                   {"actions":{}, "thresholds":{"tap_start_ms":201,"tap_duration_ms":200}}]
        for key in ("swipe_direction_mm", "swipe_turn_angle_deg", "swipe_reverse_mm",
                    "swipe_release_ms", "swipe_release_mm"):
            for value in (0, True, 10000):
                configs.append({"actions":{}, "thresholds":{key:value}})
        for cfg in configs:
            with self.subTest(cfg=cfg), patch.object(g, "open", create=True,
                    return_value=io.StringIO(json.dumps(cfg))), \
                 patch.object(g, "serve") as serve, patch.object(g, "find_device") as find, \
                 patch.object(g, "log"):
                self.assertEqual(g.main(["--config","unused"]), 2)
                serve.assert_not_called()
                find.assert_not_called()


class Clock:
    def __init__(self):
        self.now, self.suspended = 0, 0

    def monotonic(self):
        return self.now

    def boottime(self, clock):
        assert clock == g.time.CLOCK_BOOTTIME
        return self.now + self.suspended


class LoopDevice:
    _resnapshot = g.Device.resnapshot

    def __init__(self, fixture, clock, states):
        self.fd, self.stream = 42, fixture.stream
        if self.stream.pending_since is not None:
            self.stream.pending_since = clock.now
        self.read = Mock()
        self.close = Mock()
        self.snapshots = 0
        self.states = iter(states)

    def resnapshot(self):
        self._resnapshot()
        self.snapshots += 1


class ServeTests(unittest.TestCase):
    def run_loop(self, devices, paths, clock, steps):
        steps = iter(steps)
        logs = []
        def select(fds, write, error, timeout):
            if timeout == 0:
                return [],[],[]  # snapshot is stable
            self.assertEqual(timeout, 0.25)
            try:
                delay, slept, ready = next(steps)
            except StopIteration:
                raise KeyboardInterrupt
            clock.now += delay
            clock.suspended += slept
            return (fds if ready else []),[],[]
        def snap(fd, low, high):
            active = next(d for d in devices if not d.close.called)
            return next(active.states)
        with ExitStack() as stack:
            stack.enter_context(patch.object(g, "Device", side_effect=devices))
            find = stack.enter_context(patch.object(g, "find_device", side_effect=paths))
            stack.enter_context(patch.object(g, "Sway"))
            worker = stack.enter_context(patch.object(g, "ActionWorker")).return_value
            stack.enter_context(patch.object(g, "log", side_effect=logs.append))
            stack.enter_context(patch.object(g.time, "monotonic", side_effect=clock.monotonic))
            stack.enter_context(patch.object(g.time, "clock_gettime", side_effect=clock.boottime))
            sleep = stack.enter_context(patch.object(g.time, "sleep", side_effect=lambda n: setattr(clock,"now",clock.now+n)))
            stack.enter_context(patch.object(g.select, "select", side_effect=select))
            stack.enter_context(patch.object(g.os, "read", side_effect=BlockingIOError))
            stack.enter_context(patch.object(g, "snapshot", side_effect=snap))
            with self.assertRaises(KeyboardInterrupt):
                g.serve(CONFIG)
        return logs, find, sleep, worker

    @staticmethod
    def empty():
        return 0, {i:g.Slot() for i in range(5)}

    def test_missing_disappearing_and_reappearing_device(self):
        clock = Clock()
        f = Fixture()
        a, b = [LoopDevice(f,clock,[]) for _ in range(2)]
        a.read.side_effect = OSError("private path")
        b.read.side_effect = f.tap
        logs, find, sleep, worker = self.run_loop([a,b], [None,"old","new"],clock,
                                                 [(0.1,0,True), (0.1,0,True)])
        self.assertEqual(find.call_count, 3)
        self.assertEqual(sleep.call_count, 2)
        a.close.assert_called_once()
        b.close.assert_called_once()
        self.assertEqual(logs.count("сенсор знайдено"), 2)
        self.assertIn("сенсор зник або стан недоступний; повторний пошук", logs)
        self.assertNotIn("private", " ".join(logs))
        self.assertEqual(len(f.commands), 3)
        worker.discard_pending.assert_called_once_with()

    def test_resume_snapshots_before_reading_and_allows_next_gesture(self):
        clock, f = Clock(), Fixture()
        f.down(0, [(384,512), (768,1024)])
        device = LoopDevice(f,clock,[self.empty()])
        device.read.side_effect = f.tap
        logs, _, _, worker = self.run_loop([device],["sensor"],clock,
                                           [(0.1,1,True), (0.1,0,True)])
        self.assertEqual(device.snapshots, 1)
        device.read.assert_called_once()
        self.assertIn("відновлення після сну", logs)
        self.assertEqual(len(f.commands), 3)
        device.close.assert_called_once()
        worker.discard_pending.assert_called_once_with()

    def test_hidden_release_timeout_for_active_blocked_and_stale_slots(self):
        for state in ("active", "blocked", "slots", "blocked_without_slots"):
            with self.subTest(state=state):
                clock, f = Clock(), Fixture()
                f.down(0, [(384,512), (768,1024)])
                if state == "blocked":
                    f.rec.reset(blocked=True)
                elif state == "slots":
                    f.rec.reset()
                elif state == "blocked_without_slots":
                    f.stream.resync(*self.empty())
                    f.stream.feed(f.event(30, g.EV_SYN, g.SYN_DROPPED, 0))
                device = LoopDevice(f,clock,[self.empty()])
                def next_gesture():
                    self.assertFalse(f.rec.blocked)
                    self.assertTrue(all(s.tracking == -1 for s in f.stream.slots.values()))
                    f.tap()
                device.read.side_effect = next_gesture
                self.run_loop([device],["sensor"],clock,[(1.3,0,False),(0.1,0,True)])
                self.assertEqual(device.snapshots, 1)
                self.assertEqual(len(f.commands), 3)
                self.assertIsNone(f.stream.pending_since)

    def test_continuous_input_does_not_postpone_stale_slot_snapshot(self):
        for state in ("active", "blocked"):
            with self.subTest(state=state):
                clock, f = Clock(), Fixture()
                f.down(0, [(384,512)], first=4)
                if state == "blocked":
                    f.frame(30, [(3,57,222)])
                    self.assertTrue(f.rec.blocked)
                device = LoopDevice(f, clock, [self.empty()])

                def read():
                    if device.snapshots:
                        f.swipe(3, -300, 0)
                    else:
                        # The observed slot never lifts, and the fd stays readable.
                        f.frame(clock.now*1000, [(3,47,4), (3,53,400)])

                device.read.side_effect = read
                self.run_loop([device], ["sensor"], clock, [(0.23,0,True)] * 7)
                self.assertEqual(device.snapshots, 1)
                self.assertEqual(device.read.call_count, 7)
                self.assertIsNone(f.stream.pending_since)
                self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_unexpected_recognition_exception_resnapshots_and_continues(self):
        for error in (KeyError("private input"), OSError("private input")):
            with self.subTest(error=type(error).__name__):
                clock, f = Clock(), Fixture()
                f.down(0, [(384,512), (768,1024)])
                device = LoopDevice(f, clock, [self.empty()])

                def broken_read():
                    with patch.object(f.rec, "frame", side_effect=error):
                        f.up(150, [0, 1])

                def read():
                    if device.snapshots:
                        f.swipe(3, -300, 0)
                    else:
                        broken_read()

                device.read.side_effect = read
                logs, find, _, _ = self.run_loop([device], ["sensor"], clock,
                                                [(0.1,0,True), (0.1,0,True)])
                self.assertIn(f"помилка розпізнавання жесту ({type(error).__name__}); "
                              "відновлення стану", logs)
                self.assertNotIn("private", " ".join(logs))
                self.assertEqual(device.snapshots, 1)
                find.assert_called_once()
                self.assertEqual(f.commands, ["workspace next_on_output"])

    def test_device_error_during_recognition_recovery_reconnects(self):
        clock, first, second = Clock(), Fixture(), Fixture()
        a = LoopDevice(first, clock, [])
        b = LoopDevice(second, clock, [])
        a.resnapshot = Mock(side_effect=OSError("private sensor error"))

        def broken_read():
            with patch.object(first.rec, "frame", side_effect=KeyError("private input")):
                first.down(0, [(384,512)])

        a.read.side_effect = broken_read
        b.read.side_effect = lambda: second.swipe(3, -300, 0)
        logs, find, _, _ = self.run_loop([a, b], ["old", "new"], clock,
                                        [(0.1,0,True), (0.1,0,True)])
        self.assertIn("помилка розпізнавання жесту (KeyError); відновлення стану", logs)
        self.assertIn("сенсор зник або стан недоступний; повторний пошук", logs)
        self.assertNotIn("private", " ".join(logs))
        a.resnapshot.assert_called_once()
        a.close.assert_called_once()
        self.assertEqual(find.call_count, 2)
        self.assertEqual(second.commands, ["workspace next_on_output"])

    def test_held_contact_refreshes_timeout_instead_of_polling_every_tick(self):
        clock, f = Clock(), Fixture()
        f.down(0, [(384,512)])
        held = (0, copy.deepcopy(f.stream.slots))
        device = LoopDevice(f,clock,[held,held])
        self.run_loop([device],["sensor"],clock,[(1.3,0,False), (0.25,0,False),
                      (0.25,0,False), (0.25,0,False), (0.25,0,False), (0.3,0,False)])
        self.assertEqual(device.snapshots, 2)
        self.assertAlmostEqual(f.stream.pending_since, 2.6)
        self.assertTrue(f.rec.blocked)
        self.assertEqual(f.calls, [])

    def test_idle_without_contacts_does_not_snapshot(self):
        clock, f = Clock(), Fixture()
        device = LoopDevice(f,clock,[])
        self.run_loop([device],["sensor"],clock,[(2,0,False),(2,0,False)])
        self.assertEqual(device.snapshots, 0)

    def test_permission_error_has_fixed_message_without_path(self):
        logs = []
        with patch.object(g, "Device", side_effect=PermissionError("private path")), \
             patch.object(g, "find_device", return_value="private path"), \
             patch.object(g, "Sway"), patch.object(g, "ActionWorker"), \
             patch.object(g, "log", side_effect=logs.append), \
             patch.object(g.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                g.serve(CONFIG)
        self.assertIn("бракує прав читання сенсора; повторний пошук", logs)
        self.assertNotIn("сенсор недоступний; повторний пошук", logs)
        self.assertNotIn("private", " ".join(logs))

    def test_root_refused_before_loop_or_device_but_check_allowed(self):
        args = ["--config",str(ROOT/"sklo-gestures.example.json")]
        with patch.object(g.os, "geteuid", return_value=0), patch.object(g, "serve") as serve, \
             patch.object(g, "find_device") as find, patch.object(g, "log") as log:
            self.assertEqual(g.main(args), 2)
            log.assert_called_with("запускайте службу без root")
            self.assertEqual(g.main(args+["--check"]), 0)
        serve.assert_not_called()
        find.assert_not_called()


class DeviceClockTests(unittest.TestCase):
    def test_monotonic_clock_ioctl_and_quiet_fallback(self):
        for error in (None, OSError("private driver error")):
            with self.subTest(error=error):
                bits = sum(1 << k for k in (47,53,54,57)).to_bytes(8,"little")
                with patch.object(g.os,"open",return_value=42), \
                     patch.object(g.os,"close") as close, \
                     patch.object(g,"query",side_effect=[g.SENSOR.encode()+b"\0",bits]), \
                     patch.object(g,"abs_info",side_effect=[(0,0,4,0,0,0),
                                  (0,0,1536,0,0,0),(0,0,2048,0,0,0)]), \
                     patch.object(g.fcntl,"ioctl",side_effect=error) as ioctl, \
                     patch.object(g.Device,"resnapshot") as snapshot, patch.object(g,"log") as log:
                    device = g.Device("unused",CONFIG,Mock())
                    ioctl.assert_called_once_with(42,0x400445a0,struct.pack("i",g.time.CLOCK_MONOTONIC))
                    snapshot.assert_called_once()
                    log.assert_not_called()
                    device.close()
                    close.assert_called_once_with(42)

    def test_open_permission_error_preserved(self):
        with patch.object(g.os,"open",side_effect=PermissionError("private")), \
             patch.object(g.os,"close") as close:
            with self.assertRaises(PermissionError):
                g.Device("unused",CONFIG,Mock())
            close.assert_not_called()
