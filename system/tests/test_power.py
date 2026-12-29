# SPDX-License-Identifier: GPL-2.0-or-later
import importlib.machinery
import importlib.util
import fcntl
import errno
import json
import os
from pathlib import Path
import signal
import tempfile
from threading import Event, Thread
from time import perf_counter
import unittest
from unittest.mock import patch
import struct
import subprocess
import stat
import sys

SBIN = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "usr", "local", "sbin"))
sys.path.insert(0, SBIN)
sys.path.insert(0, os.path.join(os.path.dirname(SBIN), 'lib', 'sklo'))
import sklo_volume
import sklo_audio_keys

if Path(sklo_volume.__file__).resolve() != Path(SBIN).resolve().parent / 'lib/sklo/sklo_volume.py':
    raise ImportError(f'expected repository sklo_volume, got {sklo_volume.__file__}')

from sklo_power_state import BusyDiagnostic, DEFAULTS, PowerConfig, PowerState, WakeRequest, SuspendTransaction, LOGIN, MANAGER, request_sleep

loader = importlib.machinery.SourceFileLoader('powerkey', os.path.join(SBIN, 'sklo-powerkey'))
spec = importlib.util.spec_from_loader(loader.name, loader)
powerkey = importlib.util.module_from_spec(spec)
loader.exec_module(powerkey)


class TouchPublicationTests(unittest.TestCase):
    def test_clock_mapping(self):
        self.assertEqual(powerkey.touch_stamp(10, 0, wall_ns=10_200_000_000,
                                              boot_ns=2_000_000_000), 1_800_000_000)
        for sec, usec in ((0, 0), (11, 0), (9, 0), (10, 1_000_000)):
            self.assertIsNone(powerkey.touch_stamp(sec, usec, wall_ns=10_200_000_000,
                                                   boot_ns=2_000_000_000))

    def test_atomic_private_directory_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(powerkey, 'REQUEST_DIR', tmp):
            os.chmod(tmp, 0o755)
            path = Path(tmp) / 'touch'
            self.assertTrue(powerkey.publish_touch(123))
            self.assertEqual(path.read_bytes(), b'123\n')
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
            with path.open('rb') as previous:
                self.assertTrue(powerkey.publish_touch(456))
                self.assertEqual(previous.read(), b'123\n')
            self.assertEqual(path.read_bytes(), b'456\n')
            with patch.object(powerkey.os, 'replace', side_effect=OSError('failure')):
                self.assertFalse(powerkey.publish_touch(789))
            self.assertEqual(path.read_bytes(), b'456\n')
            self.assertEqual(list(Path(tmp).iterdir()), [path])
            os.chmod(tmp, 0o777)
            self.assertFalse(powerkey.publish_touch(999))

    def test_tap_file_is_separate(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(powerkey, 'REQUEST_DIR', tmp):
            os.chmod(tmp, 0o755)
            self.assertTrue(powerkey.publish_touch(1))
            self.assertTrue(powerkey.publish_tap(2))
            self.assertEqual({p.name: p.read_bytes() for p in Path(tmp).iterdir()},
                             {'touch': b'1\n', 'tap': b'2\n'})

    def test_only_a_short_still_single_finger_is_a_tap(self):
        def play(*events):
            touch, taps = powerkey.Touch(123), []
            for usec, frame in events:
                for typ, code, value in (*frame, (0, 0, 0)):
                    touch.event(typ, code, value)
                    touch.track_tap(typ, code, value, 10, usec)
                    if touch.tap_down is not None:
                        taps.append(touch.tap_down)
            return taps
        down = lambda ident, x, y: ((3, 57, ident), (3, 53, x), (3, 54, y), (1, 330, 1))
        up = ((3, 57, -1), (1, 330, 0))
        first = (1000, down(1, 500, 900))
        self.assertEqual(play(first, (90_000, up)), [(10, 1000)])
        self.assertEqual(play(first, (50_000, ((3, 53, 520),)), (90_000, up)), [(10, 1000)])
        self.assertEqual(play(first, (50_000, ((3, 54, 800),)), (90_000, up)), [])  # scroll
        self.assertEqual(play(first, (400_000, up)), [])  # hold
        self.assertEqual(play(first, (30_000, ((3, 47, 1), (3, 57, 2))),
                              (60_000, ((3, 57, -1),)), (90_000, ((3, 47, 0), *up))), [])
        # A new contact elsewhere is not movement of the previous one.
        self.assertEqual(play(first, (90_000, up), (300_000, down(2, 100, 100)), (350_000, up)),
                         [(10, 1000), (10, 300_000)])

    def test_rate_dark_grab_and_pending(self):
        from types import SimpleNamespace
        clock = [1_000_000_000]
        writes = []
        entered, release = Event(), Event()
        def writer(stamp):
            writes.append(stamp)
            entered.set()
            release.wait(2)
        publisher = powerkey.TouchPublisher(clock=lambda: clock[0], writer=writer)
        tracker = SimpleNamespace(grabbed=False, contact_started=True)
        def finish():
            release.set()
            end = perf_counter() + 2
            while publisher.busy and perf_counter() < end:
                powerkey.time.sleep(.001)
            self.assertFalse(publisher.busy)
            entered.clear()
            release.clear()
        try:
            with patch.object(powerkey.time, 'time_ns', side_effect=lambda: 10_000_000_000+clock[0]):
                self.assertFalse(publisher.offer(tracker, False, 11, 0))
                tracker.grabbed = True
                self.assertFalse(publisher.offer(tracker, True, 11, 0))
                tracker.grabbed = False
                tracker.contact_started = False
                self.assertFalse(publisher.offer(tracker, True, 11, 0))
                tracker.contact_started = True
                self.assertTrue(publisher.offer(tracker, True, 11, 0))
                self.assertTrue(entered.wait(2))
                clock[0] += 200_000_000
                self.assertFalse(publisher.offer(tracker, True, 11, 200000))
                finish()
                clock[0] += 99_000_000
                self.assertFalse(publisher.offer(tracker, True, 11, 299000))
                clock[0] += 1_000_000
                self.assertTrue(publisher.offer(tracker, True, 11, 300000))
                self.assertTrue(entered.wait(2))
                finish()
            self.assertEqual(writes, [1_000_000_000, 1_300_000_000])
        finally:
            release.set()
            publisher.close()

    def test_touch_worker_start_failure_disables_only_publication(self):
        from types import SimpleNamespace
        with patch.object(powerkey.Thread, 'start', side_effect=RuntimeError('no worker')):
            pub = powerkey.TouchPublisher()
        self.assertTrue(pub.closed)
        self.assertFalse(pub.offer(SimpleNamespace(grabbed=False, contact_started=True), True, 1, 0))
        pub.close()

    def test_stalled_touch_worker_does_not_hold_interpreter(self):
        # A real child interpreter must exit despite a writer blocked forever.
        script = """
import importlib.machinery, importlib.util, sys, threading, time
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
sys.path.insert(0, sys.argv[2])
loader = importlib.machinery.SourceFileLoader('powerkey', sys.argv[1]+'/sklo-powerkey')
spec = importlib.util.spec_from_loader(loader.name, loader)
p = importlib.util.module_from_spec(spec)
loader.exec_module(p)
entered = threading.Event()
def writer(stamp):
    entered.set()
    threading.Event().wait()
pub = p.TouchPublisher(writer=writer)
stamp = time.time_ns()
assert pub.offer(SimpleNamespace(grabbed=False, contact_started=True), True,
                 stamp//1000000000, stamp%1000000000//1000)
assert entered.wait(1)
pub.close()
print('closed', flush=True)
"""
        result = subprocess.run([sys.executable, "-B", "-c", script, SBIN,
                                 str(Path(SBIN).parent / 'lib/sklo')],
                                capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "closed")


class BusyDiagnosticTests(unittest.TestCase):
    def test_duration_reasons_and_global_rate_limit(self):
        logs = []
        diagnostic = BusyDiagnostic(logs.append)
        diagnostic.observe(0, True, 120, ('contacts',))
        diagnostic.observe(119.99, True, 120, ('contacts',))
        self.assertEqual(logs, [])
        diagnostic.observe(120, True, 120, ('contacts', 'menu'))
        diagnostic.observe(121, True, 120, ('contacts',))
        diagnostic.observe(122, True, 120, ())
        diagnostic.observe(130, True, 120, ('power key held',))
        diagnostic.observe(250, True, 120, ('power key held',))
        diagnostic.observe(719.99, True, 120, ('power key held',))
        self.assertEqual(logs, ['screen off blocked by busy: contacts, menu'])
        diagnostic.observe(720, True, 120, ('power key held', 'chord'))
        self.assertEqual(logs[-1], 'screen off blocked by busy: power key held, chord')
        self.assertEqual(len(logs), 2)
        diagnostic.observe(2000, False, 120, ('contacts',))
        diagnostic.observe(3000, True, 0, ('contacts',))
        self.assertEqual(len(logs), 2)


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.state = PowerState(0, False)
        self.config = dict(DEFAULTS)

    def test_idle_120_seconds_battery_and_charger(self):
        for charging in (False, True):
            with self.subTest(charging=charging):
                state = PowerState(0, charging)
                self.assertIsNone(state.tick(119.99, self.config))
                self.assertEqual(state.tick(120, self.config), 'off')
                self.assertEqual(state.off_since, 120)

    def test_activity_resets_idle(self):
        for now in range(100, 1000, 100):
            self.state.activity(now)
            self.assertIsNone(self.state.tick(now + 99, self.config))
        self.assertEqual(self.state.tick(1020, self.config), 'off')

    def test_menu_and_held_input_prevent_blank(self):
        self.assertIsNone(self.state.tick(1000, self.config, busy=True))
        self.assertTrue(self.state.on)
        self.assertIsNone(self.state.tick(1119, self.config))
        self.assertEqual(self.state.tick(1120, self.config), 'off')

    def test_idle_off_then_suspend_after_300(self):
        self.state.tick(120, self.config)
        self.assertIsNone(self.state.tick(419.99, self.config))
        self.assertEqual(self.state.tick(420, self.config), 'suspend')

    def test_button_off_then_suspend(self):
        self.state.off(10)
        self.assertIsNone(self.state.tick(309.99, self.config))
        self.assertEqual(self.state.tick(310, self.config), 'suspend')

    def test_never_suspend_on_charger(self):
        self.state.charger(True, 1)
        self.state.off(10)
        for now in (310, 1000, 100000):
            self.assertIsNone(self.state.tick(now, self.config))
            self.assertFalse(self.state.on)

    def test_plug_wakes_unplug_keeps_dark_and_switches_policy(self):
        self.state.off(1)
        self.assertTrue(self.state.charger(True, 10))
        self.assertTrue(self.state.on)
        self.assertEqual(self.state.last_activity, 10)
        self.state.tick(130, self.config)
        self.assertIsNone(self.state.tick(430, self.config))
        self.assertTrue(self.state.charger(False, 500))
        self.assertFalse(self.state.on)
        self.assertEqual(self.state.off_since, 500)
        self.assertIsNone(self.state.tick(799.99, self.config))
        self.assertEqual(self.state.tick(800, self.config), 'suspend')

    def test_unplug_while_awake_keeps_idle_deadline(self):
        self.state.charger(True, 1)
        self.assertTrue(self.state.charger(False, 100))
        self.assertEqual(self.state.last_activity, 1)
        self.assertIsNone(self.state.tick(120.99, self.config))
        self.assertEqual(self.state.tick(121, self.config), 'off')
        self.assertEqual(self.state.tick(421, self.config), 'suspend')

    def test_unplug_dark_screen_gets_full_interval_without_repeated_reset(self):
        self.state.charger(True, 1)
        self.state.off(120)
        self.state.charger(False, 121)
        self.assertFalse(self.state.on)
        self.assertFalse(self.state.charger(False, 400))
        self.assertIsNone(self.state.tick(420.99, self.config))
        self.assertEqual(self.state.tick(421, self.config), 'suspend')

    def test_unchanged_charger_does_not_reset_idle(self):
        self.assertFalse(self.state.charger(False, 119))
        self.assertEqual(self.state.tick(120, self.config), 'off')

    def test_physical_button_and_resume_wake_reset_idle(self):
        for wake in ('activity', 'wake'):
            self.state.off(1)
            getattr(self.state, wake)(1000)
            self.assertTrue(self.state.on)
            self.assertIsNone(self.state.off_since)
            self.assertIsNone(self.state.tick(1119, self.config))
            self.assertEqual(self.state.tick(1120, self.config), 'off')

    def test_zero_disables_idle_but_not_button_sleep(self):
        self.config['SCREEN_OFF_AFTER'] = 0
        self.assertIsNone(self.state.tick(100000, self.config))
        self.state.off(100000)
        self.assertEqual(self.state.tick(100300, self.config), 'suspend')

    def test_live_timeout_change(self):
        self.config['SCREEN_OFF_AFTER'] = 10
        self.assertEqual(self.state.tick(10, self.config), 'off')
        self.config['SLEEP_AFTER'] = 20
        self.assertEqual(self.state.tick(30, self.config), 'suspend')

    def test_unknown_charger_blocks_suspend_without_fabricated_wake(self):
        self.state.off(1)
        self.assertFalse(self.state.charger(None, 2))
        self.assertFalse(self.state.on)
        self.assertIsNone(self.state.tick(1000, self.config))
        self.assertFalse(self.state.charger(False, 1001))
        self.assertEqual(self.state.tick(1001, self.config), 'suspend')


class WakeRequestTests(unittest.TestCase):
    def test_file_consumed_once_and_checks_throttled(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'wake')
            request = WakeRequest(path)
            self.assertFalse(request.poll(0))
            with open(path, 'w') as stream:
                stream.write('contents are ignored')
            self.assertFalse(request.poll(0.99))
            self.assertTrue(os.path.exists(path))
            self.assertTrue(request.poll(1))
            self.assertFalse(os.path.exists(path))
            self.assertFalse(request.poll(2))

    def test_removal_error_does_not_consume_request_or_crash(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'wake')
            with open(path, 'w'): pass
            logs = []
            request = WakeRequest(path, logs.append)
            with patch('sklo_power_state.os.unlink', side_effect=PermissionError('denied')) as remove:
                self.assertFalse(request.poll(0))
                self.assertFalse(request.poll(0.5))
                self.assertEqual(remove.call_count, 1)
                self.assertEqual(remove.call_args.args, ('wake',))
                self.assertIsInstance(remove.call_args.kwargs['dir_fd'], int)
                self.assertFalse(request.poll(1))
            self.assertTrue(os.path.isfile(path))
            self.assertEqual(len(logs), 1)

    def test_creates_directory_0755_despite_umask(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = os.path.join(directory, 'runtime')
            old_mask = os.umask(0o077)
            try:
                request = WakeRequest(os.path.join(runtime, 'wake'))
            finally:
                os.umask(old_mask)
            self.assertTrue(request.enabled)
            self.assertEqual(stat.S_IMODE(os.stat(runtime).st_mode), 0o755)
            self.assertEqual(os.stat(runtime).st_uid, os.geteuid())

    def test_existing_directory_permissions_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            os.chmod(directory, 0o700)
            request = WakeRequest(os.path.join(directory, 'wake'))
            self.assertTrue(request.enabled)
            self.assertEqual(stat.S_IMODE(os.stat(directory).st_mode), 0o700)

    def test_invalid_directory_or_symlink_disables_requests(self):
        for kind in ('file', 'symlink'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                runtime = os.path.join(directory, 'runtime')
                if kind == 'file':
                    with open(runtime, 'w'): pass
                else:
                    os.symlink(directory, runtime)
                    with open(os.path.join(directory, 'wake'), 'w'): pass
                logs = []
                request = WakeRequest(os.path.join(runtime, 'wake'), logs.append)
                self.assertFalse(request.enabled)
                self.assertFalse(request.poll(0))
                self.assertFalse(request.poll(1))
                self.assertEqual(len(logs), 1)
                if kind == 'symlink':
                    self.assertTrue(os.path.isfile(os.path.join(directory, 'wake')))

    def test_untrusted_runtime_directory_disables_requests(self):
        for mode in (0o775, 0o777):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as directory:
                os.chmod(directory, mode)
                path = os.path.join(directory, 'wake')
                with open(path, 'w'): pass
                request = WakeRequest(path)
                self.assertFalse(request.enabled)
                self.assertFalse(request.poll(0))
                self.assertTrue(os.path.isfile(path))
        with tempfile.TemporaryDirectory() as directory:
            with patch('sklo_power_state.os.geteuid', return_value=os.stat(directory).st_uid+1):
                self.assertFalse(WakeRequest(os.path.join(directory, 'wake')).enabled)

    def test_062b_directory_becomes_world_writable_after_start(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"wake"
            logs=[]
            request=WakeRequest(str(path),logs.append)
            path.write_text("fixture")
            os.chmod(directory,0o777)
            self.assertFalse(request.poll(0))
            self.assertFalse(request.poll(1))
            self.assertEqual(path.read_text(),"fixture")
            self.assertEqual(logs,["wake directory unavailable or unsafe; disabled"])

    def test_nonregular_request_logs_once_and_can_be_replaced_by_file(self):
        for kind in ('directory', 'symlink', 'fifo'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as directory:
                path = os.path.join(directory, 'wake')
                if kind == 'directory': os.mkdir(path)
                elif kind == 'symlink': os.symlink('target', path)
                else: os.mkfifo(path)
                logs = []
                request = WakeRequest(path, logs.append)
                for now in range(3): self.assertFalse(request.poll(now))
                self.assertEqual(len(logs), 1)
                self.assertTrue(os.path.lexists(path))
                if kind == 'directory': os.rmdir(path)
                else: os.unlink(path)
                with open(path, 'w'): pass
                self.assertTrue(request.poll(3))

    def test_replaced_runtime_directory_symlink_disables_poll(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = os.path.join(directory, 'runtime')
            logs = []
            request = WakeRequest(os.path.join(runtime, 'wake'), logs.append)
            os.rmdir(runtime)
            os.symlink(directory, runtime)
            with open(os.path.join(directory, 'wake'), 'w'): pass
            self.assertFalse(request.poll(0))
            self.assertFalse(request.poll(1))
            self.assertTrue(os.path.isfile(os.path.join(directory, 'wake')))
            self.assertEqual(len(logs), 1)


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, 'power.conf')
        self.logs = []
        self.config = PowerConfig(self.path, self.logs.append)

    def write(self, text):
        with open(self.path, 'w') as stream:
            stream.write(text)
        # Explicit timestamp avoids dependence on filesystem time resolution.
        stamp = os.stat(self.path).st_mtime_ns + 1000000000
        os.utime(self.path, ns=(stamp, stamp))

    def test_missing_file_defaults_and_logs_once(self):
        self.assertTrue(self.config.reload(0))
        self.assertEqual(self.config.values, DEFAULTS)
        count = len(self.logs)
        self.assertFalse(self.config.reload(2))
        self.assertEqual(len(self.logs), count)

    def test_comments_missing_key_and_invalid_values(self):
        for text in ('garbage\nSCREEN_OFF_AFTER=-1\nSLEEP_AFTER=no',
                     'SCREEN_OFF_AFTER=1.5\nSLEEP_AFTER=0',
                     '# empty config\n'):
            with self.subTest(text=text):
                self.write(text)
                config = PowerConfig(self.path, self.logs.append)
                config.reload(0)
                self.assertEqual(config.values, DEFAULTS)
                self.assertTrue(self.logs)

    def test_reload_throttled_and_mtime_detected(self):
        self.write('SCREEN_OFF_AFTER=15 # seconds\nSLEEP_AFTER = 25\n')
        self.config.reload(0)
        self.assertEqual(self.config.values, {'SCREEN_OFF_AFTER': 15, 'SLEEP_AFTER': 25, 'LID_WAKE': 0})
        self.write('SCREEN_OFF_AFTER=0\nSLEEP_AFTER=50\n')
        with patch('sklo_power_state.os.stat', side_effect=AssertionError('checked too early')):
            self.assertFalse(self.config.reload(1.99))
        self.assertTrue(self.config.reload(2))
        self.assertEqual(self.config.values, {'SCREEN_OFF_AFTER': 0, 'SLEEP_AFTER': 50, 'LID_WAKE': 0})
        self.assertFalse(self.config.reload(4))
        os.remove(self.path)
        self.assertTrue(self.config.reload(6))
        self.assertEqual(self.config.values, DEFAULTS)

    def test_environment_path(self):
        with patch.dict(os.environ, {'SKLO_POWER_CONF': self.path}):
            self.assertEqual(PowerConfig().path, self.path)

    def test_lid_wake_values_and_live_application(self):
        lid = powerkey.LidWake()
        with patch.object(powerkey.os.path, 'exists', return_value=True), \
             patch.object(powerkey, 'wr', return_value=True) as write:
            for now, raw, expected in ((0, '0', 0), (2, '1', 1), (4, '1', 1),
                                       (6, '2', 0), (8, '-1', 0), (10, 'yes', 0),
                                       (12, '1.0', 0), (14, '', 0), (16, '1', 1)):
                with self.subTest(raw=raw):
                    self.write('LID_WAKE=' + raw + '\n')
                    self.assertTrue(self.config.reload(now))
                    self.assertEqual(self.config.values['LID_WAKE'], expected)
                    lid.apply(self.config.values['LID_WAKE'], now)
            self.assertEqual(write.call_args_list, [
                unittest.mock.call(powerkey.LID_WAKEUP, value)
                for value in ('disabled', 'enabled', 'disabled', 'enabled')])
        self.assertTrue(any('config LID_WAKE: missing/invalid; using 0' in msg for msg in self.logs))

    def test_lid_wake_missing_sysfs_logs_once(self):
        with patch.object(powerkey.os.path, 'exists', return_value=False), \
             patch.object(powerkey, 'wr') as write, patch.object(powerkey, 'log') as log:
            lid = powerkey.LidWake()
            for value in (0, 0, 1, 0): lid.apply(value)
            write.assert_not_called()
            log.assert_called_once_with(f'lid wakeup unavailable: {powerkey.LID_WAKEUP}')

    def test_062_lid_write_retries_only_after_failure_and_interval(self):
        lid=powerkey.LidWake()
        with patch.object(powerkey.os.path, 'exists', return_value=True), \
             patch.object(powerkey, 'wr', side_effect=[False, True]) as write:
            lid.apply(1,0); self.assertIsNone(lid.value)
            lid.apply(1,4.9); self.assertEqual(write.call_count,1)
            lid.apply(1,5); self.assertEqual(lid.value,1)
            lid.apply(1,10); self.assertEqual(write.call_count,2)

    def test_bad_encoding_does_not_crash(self):
        with open(self.path, 'wb') as stream:
            stream.write(b'\xff')
        self.config.reload(0)
        self.assertEqual(self.config.values, DEFAULTS)


class TouchTests(unittest.TestCase):
    def setUp(self):
        self.touch = powerkey.Touch(123)
        self.touch.grabbed = True
        self.touch.button = False
        self.ioctl = patch.object(powerkey.fcntl, 'ioctl', side_effect=self.free_ioctl).start()
        self.ready = patch.object(powerkey.select, 'select', return_value=([], [], [])).start()
        self.addCleanup(patch.stopall)

    @staticmethod
    def free_ioctl(fd, request, buf, *args):
        if request == powerkey.EVIOCGRAB: return 0
        if request == powerkey.evread_ioctl(0x23, 8):
            buf[:] = (1 << powerkey.ABS_MT_SLOT).to_bytes(8, 'little')
        elif request == powerkey.evread_ioctl(0x18, 96):
            buf[:] = bytes(96)
        elif request == powerkey.evread_ioctl(0x40 + powerkey.ABS_MT_SLOT, 24):
            buf[:] = struct.pack('6i', 0, 0, 0, 0, 0, 0)
        elif request == powerkey.evread_ioctl(0x0a, 8):
            buf[:] = struct.pack('2i', powerkey.ABS_MT_TRACKING_ID, -1)
        else:
            raise AssertionError(request)
        return 0

    def assert_released_and_resynced(self):
        calls = self.ioctl.call_args_list
        grab = unittest.mock.call(123, powerkey.EVIOCGRAB, 0)
        self.assertEqual(calls.count(grab), 1)
        index = calls.index(grab)
        snapshot = [powerkey.evread_ioctl(0x18, 96),
                    powerkey.evread_ioctl(0x40 + powerkey.ABS_MT_SLOT, 24),
                    powerkey.evread_ioctl(0x0a, 8)]
        self.assertEqual([call.args[1] for call in calls[index-3:index]], snapshot)
        self.assertEqual([call.args[1] for call in calls[index+1:]], snapshot)
        self.assertFalse(self.touch.touching())

    def event(self, typ, code, value):
        return self.touch.event(typ, code, value)

    def test_key_state_keeps_grab_through_release_frame(self):
        self.assertTrue(self.event(1, 158, 1))
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        self.assertFalse(self.event(1, 158, 2))
        self.assertFalse(self.event(1, 158, 0))
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        self.event(0, 0, 0)
        self.ready.return_value = ([123], [], [])
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        self.ready.return_value = ([], [], [])
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)
        self.assert_released_and_resynced()

    def test_awake_key_activity_without_grab(self):
        self.touch.grabbed = False
        self.assertTrue(self.event(1, 139, 1))
        self.event(1, 139, 0)
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)
        self.ioctl.assert_not_called()

    def test_tool_keys_alone_do_not_wake(self):
        for code in powerkey.CONTACT_KEYS - {powerkey.BTN_TOUCH}:
            self.assertFalse(self.event(1, code, 1))
            self.assertFalse(self.event(1, code, 0))
        self.assertFalse(self.touch.keys_down)

    def test_all_keys_and_contacts_must_release(self):
        for code in (139, 158): self.event(1, code, 1)
        self.event(1, powerkey.BTN_TOUCH, 1)
        for code in (139, 158):
            self.event(1, code, 0)
            self.event(0, 0, 0)
            self.touch.release_if_idle()
            self.assertTrue(self.touch.grabbed)
        self.event(1, powerkey.BTN_TOUCH, 0)
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)

    def test_keyboard_snapshot_and_dropped_events_keep_held_key_grabbed(self):
        held = True
        def ioctl(fd, request, buf, *args):
            if request == powerkey.evread_ioctl(0x18, 96):
                if held: buf[158 // 8] |= 1 << (158 % 8)
            elif request == powerkey.evread_ioctl(0x23, 8):
                buf[:] = bytes(8)
            elif request != powerkey.EVIOCGRAB:
                self.fail('keyboard must not query absinfo or slots')
        self.ioctl.side_effect = ioctl
        self.touch.grab()
        self.assertEqual(self.touch.keys_down, {158})
        self.event(0, 3, 0)
        self.assertTrue(self.event(0, 0, 0))
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        held = False
        self.event(1, 158, 0)
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)
        self.assertFalse(self.touch.touching())

    def test_056_snapshot_failure_does_not_partially_clear_state(self):
        self.touch.button = True
        self.touch.keys_down = {158}
        self.touch.slots = {0: 42}
        self.touch.has_slots = True
        before = (self.touch.button, self.touch.keys_down.copy(), self.touch.slots.copy(),
                  self.touch.slot, self.touch.has_slots)
        for failed_request in (powerkey.evread_ioctl(0x18, 96),
                               powerkey.evread_ioctl(0x40 + powerkey.ABS_MT_SLOT, 24),
                               powerkey.evread_ioctl(0x0a, 8)):
            def ioctl(fd, request, buf, *args):
                if request == failed_request:
                    raise OSError(errno.EIO, 'fixture read failed')
                return self.free_ioctl(fd, request, buf, *args)
            self.ioctl.side_effect = ioctl
            with self.assertRaises(OSError):
                self.touch.snapshot()
            self.assertEqual((self.touch.button, self.touch.keys_down, self.touch.slots,
                              self.touch.slot, self.touch.has_slots), before)
            self.assertTrue(self.touch.touching())
        self.ioctl.side_effect = self.free_ioctl
        self.touch.snapshot()
        self.assertFalse(self.touch.touching())

    def test_056_grab_and_ungrab_snapshot_lost_release_without_events(self):
        self.touch.grabbed = False
        active = True
        def ioctl(fd, request, buf, *args):
            result = self.free_ioctl(fd, request, buf, *args)
            if active and request == powerkey.evread_ioctl(0x18, 96):
                buf[158 // 8] |= 1 << (158 % 8)
            if active and request == powerkey.evread_ioctl(0x0a, 8):
                buf[:] = struct.pack('2i', powerkey.ABS_MT_TRACKING_ID, 42)
            return result
        self.ioctl.side_effect = ioctl
        self.touch.grab()
        self.assertTrue(self.touch.touching())
        self.assertEqual(self.touch.keys_down, {158})
        self.assertEqual(self.touch.slots, {0: 42})
        active = False
        self.touch.release()
        self.assertFalse(self.touch.grabbed)
        self.assertFalse(self.touch.touching())
        self.assertEqual(self.touch.slots, {0: -1})
        self.assertFalse(self.touch.keys_down)
        self.assertFalse(self.touch.button)

    def test_056_per_device_quiet_time_and_queued_events(self):
        clock = 0
        with patch.object(powerkey.time, 'monotonic', side_effect=lambda: clock):
            a, b = powerkey.Touch(123), powerkey.Touch(124)
            a.event(1, 158, 1)
            clock = 5
            b.event(1, 158, 1)
            clock = 9.99
            self.assertFalse(a.resync_if_stale(clock))
            clock = 10
            self.ready.return_value = ([123], [], [])
            self.assertFalse(a.resync_if_stale(clock))
            self.ready.return_value = ([], [], [])
            self.assertTrue(a.resync_if_stale(clock))
            self.assertFalse(a.touching())
            self.assertFalse(b.resync_if_stale(clock))
            self.assertTrue(b.touching())
            clock = 15
            self.assertTrue(b.resync_if_stale(clock))
            self.assertFalse(b.touching())
            self.assertEqual([c.args[0] for c in self.ioctl.call_args_list
                              if c.args[1] == powerkey.evread_ioctl(0x18, 96)], [123, 124])

    def test_snapshot_multitouch_mutable_ioctl_buffers(self):
        def ioctl(fd, request, buf, mutate):
            self.assertEqual((fd, mutate), (123, True))
            if request == powerkey.evread_ioctl(0x23, 8):
                buf[:] = (1 << powerkey.ABS_MT_SLOT).to_bytes(8, 'little')
            elif request == powerkey.evread_ioctl(0x18, 96):
                buf[powerkey.BTN_TOUCH // 8] = 1 << (powerkey.BTN_TOUCH % 8)
            elif request == powerkey.evread_ioctl(0x40 + powerkey.ABS_MT_SLOT, 24):
                buf[:] = struct.pack('6i', 3, 2, 4, 0, 0, 0)
            elif request == powerkey.evread_ioctl(0x0a, 16):
                self.assertEqual(struct.unpack('i', buf[:4]), (powerkey.ABS_MT_TRACKING_ID,))
                buf[:] = struct.pack('4i', powerkey.ABS_MT_TRACKING_ID, -1, 81, 82)
            else: self.fail(f'unexpected ioctl {request}')
        self.ioctl.side_effect = ioctl
        self.touch.snapshot()
        self.assertTrue(self.touch.button)
        self.assertTrue(self.touch.has_slots)
        self.assertEqual(self.touch.slot, 3)
        self.assertEqual(self.touch.slots, {2: -1, 3: 81, 4: 82})
        self.event(3, powerkey.ABS_MT_TRACKING_ID, -1)
        self.assertEqual(self.touch.slots, {2: -1, 3: -1, 4: 82})

    def test_regrab_held_finger_refreshes_snapshot_without_second_grab(self):
        active = True
        self.touch.snapshot = unittest.mock.Mock(side_effect=lambda: setattr(
            self.touch, 'slots', {0: 7} if active else {0: -1}))
        self.touch.has_slots = True
        self.touch.grab()
        self.ioctl.assert_not_called()
        self.assertTrue(self.touch.touching())
        self.event(3, 53, 100)
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        active = False
        self.event(3, powerkey.ABS_MT_TRACKING_ID, -1)
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)
        self.assertEqual(self.touch.snapshot.call_count, 3)
        self.assertFalse(self.touch.touching())

    def test_snapshot_single_touch_fallback_mutable_ioctl_buffer(self):
        for active in (True, False):
            with self.subTest(active=active):
                def ioctl(fd, request, buf, mutate):
                    if request == powerkey.evread_ioctl(0x18, 96):
                        buf[powerkey.BTN_TOUCH // 8] = (1 << (powerkey.BTN_TOUCH % 8)) if active else 0
                    elif request == powerkey.evread_ioctl(0x23, 8):
                        buf[:] = (0x1000003).to_bytes(8, 'little')
                    else:
                        self.fail(f'single touch queried unsupported axis: {request}')
                self.ioctl.side_effect = ioctl
                self.touch.snapshot()
                self.assertEqual(self.touch.button, active)
                self.assertFalse(self.touch.has_slots)
                self.assertEqual(self.touch.slots, {})

    def test_056b_stylus_tool_proximity_is_tracked_and_reconciled(self):
        clock=0
        held={320}
        def ioctl(fd,request,buf,*args):
            if request == powerkey.evread_ioctl(0x23,8):
                buf[:] = (0x1000003).to_bytes(8,'little')
            elif request == powerkey.evread_ioctl(0x18,96):
                buf[:] = bytes(96)
                for key in held: buf[key//8] |= 1 << (key%8)
            elif request != powerkey.EVIOCGRAB:
                self.fail('stylus must not query MT state')
        self.ioctl.side_effect=ioctl
        with patch.object(powerkey.time,'monotonic',side_effect=lambda:clock):
            self.touch.snapshot()
            self.assertTrue(self.touch.touching())
            self.assertFalse(self.event(1,320,1)) # hover alone emits no activity
            self.event(0,0,0)
            self.assertEqual(self.touch.tools_down,{320})
            clock=10
            self.assertTrue(self.touch.resync_if_stale(clock))
            self.assertTrue(self.touch.touching())
            held.clear()
            clock=15
            self.assertTrue(self.touch.resync_if_stale(clock))
            self.assertFalse(self.touch.touching())
            self.touch.release_if_idle()
            self.assertFalse(self.touch.grabbed)

    def test_held_contact_consumed_through_release_frame(self):
        self.assertTrue(self.event(1, powerkey.BTN_TOUCH, 1))
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        self.event(1, powerkey.BTN_TOUCH, 0)
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)  # wait for final SYN_REPORT
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)
        self.assert_released_and_resynced()

    def test_multitouch_all_fingers_must_lift(self):
        for slot in (0, 1):
            self.event(3, powerkey.ABS_MT_SLOT, slot)
            self.event(3, powerkey.ABS_MT_TRACKING_ID, slot + 10)
        self.event(3, powerkey.ABS_MT_TRACKING_ID, -1)
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        self.event(3, powerkey.ABS_MT_SLOT, 0)
        self.event(3, powerkey.ABS_MT_TRACKING_ID, -1)
        self.event(0, 0, 0)
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)

    def test_pending_batch_prevents_early_release(self):
        self.event(0, 0, 0)
        self.ready.return_value = ([123], [], [])
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)
        self.event(1, powerkey.BTN_TOUCH, 1)
        self.event(0, 0, 0)
        self.ready.return_value = ([], [], [])
        self.touch.release_if_idle()
        self.assertTrue(self.touch.grabbed)

    def test_button_wake_with_no_contacts_releases(self):
        self.touch.release_if_idle()
        self.assertFalse(self.touch.grabbed)

    def test_dropped_events_resync_without_grabbing_awake_device(self):
        self.touch.grabbed = False
        with patch.object(self.touch, 'snapshot') as snapshot:
            self.event(0, 3, 0)  # SYN_DROPPED
            self.assertFalse(self.event(1, powerkey.BTN_TOUCH, 1))
            self.event(0, 0, 0)
            snapshot.assert_called_once_with()
            self.assertTrue(self.touch.frame_complete)
            self.assertFalse(self.touch.grabbed)
            self.ioctl.assert_not_called()

    def test_grab_snapshot_failure_releases(self):
        self.touch.grabbed = False
        with patch.object(self.touch, 'snapshot', side_effect=OSError('gone')):
            with self.assertRaises(OSError):
                self.touch.grab()
        self.assertFalse(self.touch.grabbed)
        self.assertEqual(self.ioctl.call_args_list, [
            unittest.mock.call(123, powerkey.EVIOCGRAB, 1),
            unittest.mock.call(123, powerkey.EVIOCGRAB, 0),
        ])


class DiscoveryTests(unittest.TestCase):
    def test_all_ftsc_interfaces_are_touch_trackers_and_grabbed(self):
        names = ('FTSC1000:00 Touchscreen', 'FTSC1000:00 UNKNOWN', 'FTSC1000:00 Keyboard')
        roots = [f'/fake/input{i}' for i in range(len(names))]
        paths = {f'/dev/input/event{i}': root for i, root in enumerate(roots)}

        def globbing(pattern):
            if pattern == '/sys/class/input/input*': return roots
            return [f'{root}/event{i}' for i, root in enumerate(roots)
                    if pattern == root + '/event*']

        def read(path, default=''):
            if path.endswith('/name'): return names[roots.index(path[:-5])]
            return '0'

        with patch.object(powerkey.glob, 'glob', side_effect=globbing), \
             patch.object(powerkey, 'rd', side_effect=read), \
             patch.object(powerkey.os, 'open', side_effect=(123, 124, 125)), \
             patch.object(powerkey.Touch, 'snapshot'), \
             patch.object(powerkey.fcntl, 'ioctl') as ioctl, patch.object(powerkey, 'log'):
            self.assertEqual(powerkey.find_inputs(), ([], paths))
            inputs = powerkey.Inputs(0)
            inputs.refresh(0, True)
            self.assertEqual(len(inputs.devices), 3)
            self.assertTrue(all(d['touch'] and not d['touch'].grabbed for d in inputs.devices.values()))
            inputs.grab_touch()
            self.assertTrue(all(d['touch'].grabbed for d in inputs.devices.values()))
            self.assertEqual(ioctl.call_args_list, [
                unittest.mock.call(fd, powerkey.EVIOCGRAB, 1) for fd in (123, 124, 125)])

    def test_056b_exact_tablet_capabilities_discovery_and_grab(self):
        # /proc/bus/input/devices from the 12.12 hardware report, exactly.
        fixtures = {
            11: ("FTSC1000:00 2808:509C", "2", "1b", "400 0 0 0 0 0", "3273800000000003"),
            12: ("FTSC1000:00 2808:509C UNKNOWN", "0", "1b", "c03 0 0 0 0 0", "1000003"),
            13: ("FTSC1000:00 2808:509C Keyboard", "0", "100013", "40000800 2000000000000000 0", "0"),
        }
        roots = {f'/fake/input{fd}': fd for fd in fixtures}
        def globbing(pattern):
            if pattern == '/sys/class/input/input*': return list(roots)
            return [f'{root}/event{fd}' for root, fd in roots.items() if pattern == root+'/event*']
        def read(path, default=''):
            for root, fd in roots.items():
                if path.startswith(root+'/'):
                    return dict(zip(('name','properties','capabilities/ev','capabilities/key','capabilities/abs'),
                                    fixtures[fd])).get(path[len(root)+1:], default)
            return default
        requests = []
        def ioctl(fd, request, buf, *args):
            requests.append((fd, request))
            axes = int(fixtures[fd][4], 16)
            if request == powerkey.EVIOCGRAB: return 0
            if request == powerkey.evread_ioctl(0x23, 8):
                buf[:] = axes.to_bytes(8, 'little')
            elif request == powerkey.evread_ioctl(0x18, 96):
                buf[:] = bytes(96)
            elif request == powerkey.evread_ioctl(0x40+powerkey.ABS_MT_SLOT, 24):
                # evdev's zero absinfo for unsupported axes is NOT a capability.
                buf[:] = struct.pack('6i', 0, 0, 1, 0, 0, 0) if fd==11 else bytes(24)
            elif request == powerkey.evread_ioctl(0x0a, 12):
                if fd != 11: raise OSError(errno.EINVAL, 'no MT slots')
                buf[:] = struct.pack('3i', powerkey.ABS_MT_TRACKING_ID, -1, -1)
            else: self.fail(f'unexpected ioctl {request}')
        with patch.object(powerkey.glob,'glob',side_effect=globbing),              patch.object(powerkey,'rd',side_effect=read),              patch.object(powerkey.os,'open',side_effect=lambda path, flags:int(path.split('event')[-1])),              patch.object(powerkey.os,'close') as close,              patch.object(powerkey.fcntl,'ioctl',side_effect=ioctl),              patch.object(powerkey.select,'select',return_value=([],[],[])),              patch.object(powerkey,'log') as log:
            keys, touch = powerkey.find_inputs()
            self.assertEqual(keys, [])
            self.assertEqual(set(touch), {f'/dev/input/event{fd}' for fd in fixtures})
            inputs = powerkey.Inputs(0)
            self.assertFalse(inputs.refresh(0, True))
            self.assertEqual(set(inputs.devices), set(fixtures))
            self.assertEqual([inputs.devices[fd]['touch'].mt_supported for fd in fixtures], [True,False,False])
            self.assertEqual(len(inputs.grab_touch(automatic=True)),3)
            self.assertFalse(inputs.refresh(2, False))
            self.assertFalse(inputs.failed)
            for fd in fixtures:
                self.assertTrue(inputs.devices[fd]['touch'].grabbed)
                if fd!=11:
                    self.assertNotIn((fd,powerkey.evread_ioctl(0x40+powerkey.ABS_MT_SLOT,24)), requests)
                    self.assertNotIn((fd,powerkey.evread_ioctl(0x0a,12)), requests)
            close.assert_not_called()
            self.assertFalse(any('waking screen' in c.args[0] for c in log.call_args_list))

    def test_late_devices_removed_and_reopened(self):
        inputs = powerkey.Inputs(0)
        with patch.object(powerkey, 'find_inputs', return_value=([], {})) as find, \
             patch.object(powerkey.os, 'open', return_value=123) as opening, \
             patch.object(powerkey.os, 'close') as closing, \
             patch.object(powerkey, 'log'):
            inputs.refresh(0, True)
            find.return_value = (['fake-power'], {})
            inputs.refresh(1, True)
            opening.assert_not_called()
            inputs.refresh(2, True)
            self.assertEqual(inputs.devices[123]['path'], 'fake-power')
            find.return_value = ([], {})
            inputs.refresh(4, True)
            closing.assert_called_once_with(123)
            self.assertFalse(inputs.devices)
            find.return_value = (['fake-power'], {})
            inputs.refresh(60, True)
            self.assertEqual(inputs.next_scan, 90)
            self.assertEqual(opening.call_count, 2)

    def test_grab_second_sensor_failure_rolls_back_first(self):
        inputs = powerkey.Inputs(0)
        first, second = powerkey.Touch(123), powerkey.Touch(124)
        inputs.devices = {123: {'path': 'first', 'touch': first},
                          124: {'path': 'second', 'touch': second}}
        def ioctl(fd, request, value):
            if fd == 124 and value == 1: raise OSError('busy')
        with patch.object(powerkey.fcntl, 'ioctl', side_effect=ioctl) as calls, \
             patch.object(first, 'snapshot'), patch.object(powerkey, 'log'):
            with self.assertRaises(OSError): inputs.grab_touch()
        self.assertFalse(first.grabbed)
        self.assertFalse(second.grabbed)
        self.assertEqual(calls.call_args_list[-1], unittest.mock.call(123, powerkey.EVIOCGRAB, 0))

    def test_snapshot_immediately_on_open_without_grab(self):
        inputs = powerkey.Inputs(0)
        with patch.object(powerkey, 'find_inputs', return_value=([], {'touch': '/fake'})), \
             patch.object(powerkey.os, 'open', return_value=123), \
             patch.object(powerkey.Touch, 'snapshot') as snapshot, \
             patch.object(powerkey.Touch, 'grab') as grab, \
             patch.object(powerkey, 'rd', return_value='0'), patch.object(powerkey, 'log'):
            inputs.refresh(0, True)
        snapshot.assert_called_once_with()
        grab.assert_not_called()

    def test_startup_restores_only_blanked_backlight(self):
        for state, expected in ((('4', '0'), '31'), (('0', '0'), '31'),
                                (('4', '72'), '72'), (('0', '72'), None), (('', ''), None)):
            with self.subTest(bl_power=state[0], brightness=state[1]), tempfile.TemporaryDirectory() as tmp:
                backlight = Path(tmp)
                paths = [backlight / 'bl_power', backlight / 'brightness']
                if state != ('', ''):
                    for path, value in zip(paths, state):
                        path.write_text(value)
                with patch.object(powerkey, 'BL', tmp), \
                     patch.object(powerkey, 'KEYS_LED', str(backlight / 'absent-led')), \
                     patch.object(powerkey, 'log'):
                    screen = powerkey.Screen(None)
                if state == ('', ''):
                    self.assertIsNone(screen.on)
                else:
                    self.assertIs(screen.on, True)
                if expected is not None:
                    self.assertEqual([path.read_text() for path in paths], ['0', expected])
                elif state != ('', ''):
                    self.assertEqual(tuple(path.read_text() for path in paths), state)
                else:
                    self.assertFalse(any(path.exists() for path in paths))

    @patch.object(powerkey,"publish_screen_generation",return_value=True)
    def test_056b_screen_off_write_failures_restore_both_values_and_grabs(self, generation):
        for failed in ('brightness','bl_power'):
            with self.subTest(failed=failed):
                values = {'brightness':'72','bl_power':'0'}
                calls = []
                acquired = [(124, object())]
                inputs = unittest.mock.Mock()
                inputs.grab_touch.return_value = acquired
                def write(path, value):
                    name = path.split('/')[-1]
                    calls.append((name,str(value)))
                    values[name] = str(value)  # simulate partial successful write
                    return not (name == failed and str(value) in ('0','4')
                                and ((name=='brightness' and value==0) or (name=='bl_power' and value==4)))
                with patch.object(powerkey,'rd',side_effect=lambda path,*a:values.get(path.split('/')[-1],'')),                      patch.object(powerkey,'wr',side_effect=write),                      patch.object(powerkey.os.path,'exists',return_value=False),                      patch.object(powerkey,'log') as log:
                    screen=powerkey.Screen(inputs)
                    self.assertFalse(screen.off(automatic=True))
                    self.assertTrue(screen.on)
                    self.assertEqual(values,{'brightness':'72','bl_power':'0'})
                    inputs.grab_touch.assert_called_once_with(automatic=True)
                    inputs.rollback_grabs.assert_called_once_with(acquired)
                    self.assertFalse(any(c.args[0]=='screen off' for c in log.call_args_list))
                    self.assertEqual(calls[-2:],[('bl_power','0'),('brightness','72')])

    def test_056b_unknown_backlight_state_never_grabs_or_writes(self):
        for values in ({'brightness':'','bl_power':'0'}, {'brightness':'72','bl_power':'unknown'}):
            inputs = unittest.mock.Mock()
            with self.subTest(values=values), patch.object(powerkey,'rd',side_effect=lambda p,*a:values.get(p.split('/')[-1],'')), \
                 patch.object(powerkey,'wr') as write, patch.object(powerkey.os.path,'exists',return_value=False), \
                 patch.object(powerkey,'log') as log:
                screen = powerkey.Screen(inputs)
                self.assertIsNone(screen.on)
                self.assertFalse(screen.off(automatic=True))
                self.assertIsNone(screen.on)
                inputs.grab_touch.assert_not_called()
                write.assert_not_called()
                log.assert_any_call('screen off cancelled: cannot read previous backlight state')

    @patch.object(powerkey,"publish_screen_generation",return_value=True)
    def test_056b_failed_rollback_retains_grabs_until_wake(self, generation):
        inputs=unittest.mock.Mock()
        inputs.grab_touch.return_value=[(124,object())]
        values={'brightness':'72','bl_power':'0'}
        failed=True
        def write(path,value):
            name=path.split('/')[-1]
            values[name]=str(value)
            return not (failed and name=='brightness')
        with patch.object(powerkey,'rd',side_effect=lambda p,*a:values.get(p.split('/')[-1],'')),              patch.object(powerkey,'wr',side_effect=write),              patch.object(powerkey.os.path,'exists',return_value=False), patch.object(powerkey,'log'):
            screen=powerkey.Screen(inputs)
            self.assertFalse(screen.off())
            self.assertIsNone(screen.on)
            inputs.rollback_grabs.assert_not_called()
            self.assertFalse(screen.wake())
            self.assertIsNone(screen.on)
            self.assertEqual(values,{'brightness':'0','bl_power':'4'})
            failed=False
            self.assertTrue(screen.wake())
            self.assertTrue(screen.on)
            self.assertEqual(values,{'brightness':'72','bl_power':'0'})

    def test_late_led_logs_missing_once_and_initializes(self):
        with patch.object(powerkey.os.path, 'exists', return_value=False) as exists, \
             patch.object(powerkey, 'rd', side_effect=lambda path,*a: '72' if path.endswith('/brightness') else '0'), \
             patch.object(powerkey, 'wr') as write, \
             patch.object(powerkey, 'log') as log, \
             patch.object(powerkey, 'keys_level', return_value=45), \
             patch.object(powerkey.time, 'monotonic', return_value=0) as clock:
            screen = powerkey.Screen(None)
            screen.update_led()
            write.assert_not_called()
            self.assertEqual(log.call_count, 1)
            exists.return_value = True
            screen.update_led()
            write.assert_not_called()
            clock.return_value = 1
            screen.update_led()
            write.assert_any_call(powerkey.KEYS_LED + '/brightness', 45)
            self.assertEqual(log.call_count, 2)


class VolumeWorkerTests(unittest.TestCase):
    def test_worker_recovers_after_busy_and_unexpected_exception(self):
        for error in ('busy', 'RuntimeError'):
            with self.subTest(error=error), tempfile.TemporaryDirectory() as temporary:
                path = Path(temporary) / 'volume'
                volume = sklo_volume.Volume(path, os.geteuid(), os.getegid())
                lock = os.open(path.with_name('volume.lock'), os.O_CREAT | os.O_RDWR, 0o600)
                failed, stored = Event(), Event()
                commands = []

                def log(message):
                    if message == f'volume step failed: {error}':
                        failed.set()

                def execute(argv, *, timeout):
                    commands.append(argv)
                    if error == 'RuntimeError' and len(commands) == 1:
                        raise RuntimeError('unexpected mixer failure')
                    if argv == sklo_volume.STORE_COMMAND:
                        stored.set()

                worker = powerkey.VolumeWorker()
                with patch.object(powerkey, 'Volume', return_value=volume), \
                     patch.object(powerkey, 'execute', side_effect=execute), \
                     patch.object(powerkey, 'log', side_effect=log):
                    try:
                        if error == 'busy':
                            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        worker.queue(1)
                        self.assertTrue(failed.wait(1), f'{error} was not logged')
                        self.assertFalse(path.exists())
                        fcntl.flock(lock, fcntl.LOCK_UN)
                        worker.queue(-1)
                        self.assertTrue(stored.wait(1), 'next step did not store')
                    finally:
                        worker.shutdown()
                        os.close(lock)
                self.assertEqual(path.read_bytes(), b'10')
                self.assertEqual(commands[-2:], [sklo_volume.mixer_command(10), sklo_volume.STORE_COMMAND])

    def test_sigterm_discards_pending_steps_and_waits_for_current_step(self):
        started, release, shutdown_started, returned = Event(), Event(), Event(), Event()
        commands, returned_while_blocked = [], []
        executor = powerkey.ThreadPoolExecutor(max_workers=1)
        shutdown = executor.shutdown

        def watch_shutdown(**kwargs):
            shutdown_started.set()
            shutdown(**kwargs)

        def release_mixer():
            if shutdown_started.wait(3):
                returned_while_blocked.append(returned.wait(0.05))
            release.set()

        def execute(argv, *, timeout):
            commands.append(argv)
            if len(commands) == 1:
                started.set()
                if not release.wait(5):
                    raise TimeoutError('mixer was not released')

        def loop(queue_volume_step, volume_busy):
            queue_volume_step(1)
            self.assertTrue(started.wait(1), 'mixer did not start')
            self.assertTrue(volume_busy())
            queue_volume_step(1)
            queue_volume_step(1)
            signal.raise_signal(signal.SIGTERM)

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'volume'
            volume = sklo_volume.Volume(path, os.geteuid(), os.getegid())
            other = Thread(target=release_mixer)
            previous = signal.signal(signal.SIGTERM, powerkey.terminate)
            other.start()
            try:
                with patch.dict(os.environ, SKLO_AUDIO_PIPEWIRE='0'), \
                     patch.object(powerkey, 'ThreadPoolExecutor', return_value=executor), \
                     patch.object(executor, 'shutdown', side_effect=watch_shutdown), \
                     patch.object(powerkey, 'Volume', return_value=volume), \
                     patch.object(powerkey, 'execute', side_effect=execute), \
                     patch.object(powerkey, 'clear_power_menu'), patch.object(powerkey, 'log'), \
                     patch.object(powerkey, 'run_loop', side_effect=loop):
                    with self.assertRaises(SystemExit) as stopped:
                        powerkey.main()
                self.assertEqual(stopped.exception.code, 0)
                self.assertEqual(path.read_bytes(), b'12')
            finally:
                returned.set()
                other.join()
                signal.signal(signal.SIGTERM, previous)
        self.assertEqual(returned_while_blocked, [False])
        self.assertEqual(commands, [sklo_volume.mixer_command(12), sklo_volume.STORE_COMMAND])


class BoundedCommandTests(unittest.TestCase):
    def test_timeout_missing_or_nonzero_command(self):
        for argv in (['/usr/local/bin/sklo-battery'], ['setfont'], ['setterm']):
            for error in (OSError('missing'), subprocess.TimeoutExpired(argv,2), None):
                with self.subTest(argv=argv,error=error),                      patch.object(powerkey.subprocess,'run',side_effect=error,
                                  return_value=subprocess.CompletedProcess(argv,1)),                      patch.object(powerkey,'log') as log:
                    self.assertIsNone(powerkey.bounded_command(argv))
                    powerkey.subprocess.run.assert_called_once_with(argv,timeout=2)
                    log.assert_called_once()

    def test_text_menu_stays_available_after_command_failure(self):
        menu=powerkey.Menu()
        with patch.object(powerkey,'current_vt',return_value='4'),              patch.object(powerkey,'graphical_session',return_value=False),              patch.object(powerkey,'open',unittest.mock.mock_open(),create=True) as op,              patch.object(powerkey,'rd',return_value='0'),              patch.object(powerkey,'airplane_state',return_value=False),              patch.object(powerkey.subprocess,'run',side_effect=subprocess.TimeoutExpired('fixture',2)) as run,              patch.object(powerkey,'switch_vt',return_value=True) as switch, patch.object(powerkey,'log'):
            menu.open()
            self.assertTrue(menu.active)
            self.assertEqual(switch.call_args.args, ('8',))
            self.assertLessEqual(switch.call_args.kwargs['timeout'], 1.0)
            self.assertEqual([c.args[0][0] for c in run.call_args_list],
                             ['setfont','setterm','/usr/local/bin/sklo-battery'])
            self.assertTrue(all(0 < c.kwargs['timeout'] <= .6 for c in run.call_args_list))
            self.assertTrue(any('Стан батареї недоступний' in c.args[0]
                                for c in op().write.call_args_list))


    def test_056v_menu_commands_share_budget_including_vt_rollback(self):
        from types import SimpleNamespace
        clock=SimpleNamespace(now=0.)
        calls=[]
        def slow(argv,timeout,**kwargs):
            calls.append((argv[0],timeout))
            clock.now += timeout
            raise subprocess.TimeoutExpired(argv,timeout)
        menu=powerkey.Menu(return_executor=InlineExecutor())
        with patch.object(powerkey,'current_vt',return_value='4'), \
             patch.object(powerkey,'graphical_session',return_value=False), \
             patch.object(powerkey,'active_vt',return_value='8'), \
             patch.object(powerkey,'open',unittest.mock.mock_open(),create=True), \
             patch.object(powerkey,'rd',return_value='0'), \
             patch.object(powerkey,'airplane_state',return_value=False), \
             patch.object(powerkey.os.path,'exists',return_value=True), \
             patch.object(powerkey.time,'monotonic',side_effect=lambda:clock.now), \
             patch.object(powerkey.subprocess,'run',side_effect=slow), patch.object(powerkey,'log'):
            menu.open()
        self.assertFalse(menu.active)
        self.assertEqual([c[0] for c in calls],['setfont','setterm','/usr/local/bin/sklo-battery','chvt','chvt'])
        self.assertLessEqual(clock.now,powerkey.MENU_COMMAND_BUDGET)
        self.assertLessEqual(sum(c[1] for c in calls),powerkey.MENU_COMMAND_BUDGET)



class InlineExecutor:
    def submit(self, fn, *args):
        from concurrent.futures import Future
        future = Future()
        try:
            future.set_result(fn(*args))
        except Exception as error:
            future.set_exception(error)
        return future

    def shutdown(self, **kwargs):
        pass


class MainLoopTests(unittest.TestCase):
    def run_loop(self, frames, real_inputs=False, discovery=None, open_failure=None, grab_failure=None,
                 config_override=None, wake_at=None, snapshot_failure=None, graphical_menu=False,
                 background_volume=False, volume_events=None, screenshot=False,
                 tablet_inputs=False, race=None, wake_failure=None, suspend_failure=None,
                 unknown_wake=False, sleep_status_at=None, resume_count_at=None, suspend_result=None):
        """Frames: (time, events, charger, slept[, snapshot contact]).

        Events are (key, value) or (fd, type, code, value). Real Inputs and
        Touch use fake evdev descriptors and mutable ioctl snapshot buffers.
        """
        from types import SimpleNamespace
        from contextlib import ExitStack
        clock = SimpleNamespace(now=0, charger='0', slept=0, data={}, contact=False,
                                keys={}, slots={}, current_slot={})
        self.loop_logs, self.charger_reads, self.ask_checks = [], [], []
        self.refresh_states, self.wake_checks, self.wake_removed, self.suspend_times = [], [], [], []
        self.grab_calls, self.sysfs_writes, self.cleared_requests = [], [], []
        self.snapshot_calls, self.power_snapshots, self.wake_attempt_times = [], [], []
        self.generation_times=[]
        screen = SimpleNamespace(on=True)
        menu = powerkey.Menu() if graphical_menu else SimpleNamespace(active=False, t0=0, returning=False, poll_return=lambda now: None)
        history = []

        def off(automatic=False):
            if real_inputs:
                try:
                    if inputs.grab_touch(automatic=automatic) is None: return False
                except OSError: return False
            screen.on = False
            history.append(('off', clock.now))
            return True

        def wake():
            self.wake_attempt_times.append(clock.now)
            if wake_failure and wake_failure(clock.now):
                if unknown_wake: screen.on = None
                return False
            screen.on = True
            history.append(('wake', clock.now))
            return True

        def menu_open(*args):
            menu.active, menu.t0 = True, clock.now
            history.append(('menu', clock.now))

        screen.off, screen.wake, screen.update_led = off, wake, lambda: None
        if not graphical_menu:
            menu.open = menu_open
            menu.close = lambda: setattr(menu, 'active', False)
            menu.confirm = lambda: history.append(('confirm', clock.now))
            menu.move = lambda direction: history.append(('move', direction))
        frames = iter(frames)

        def enqueue(event):
            stamp = 0
            if len(event) == 5:
                fd, typ, code, value, stamp = event
                stamp += 1700000000
            else:
                fd, typ, code, value = event if len(event) == 4 else (123, 1, *event)
            if typ == 1:
                keys = clock.keys.setdefault(fd, set())
                if value: keys.add(code)
                else: keys.discard(code)
            elif typ == 3:
                if code == powerkey.ABS_MT_SLOT: clock.current_slot[fd] = value
                elif code == powerkey.ABS_MT_TRACKING_ID:
                    clock.slots.setdefault(fd, {})[clock.current_slot.get(fd, 1)] = value
            clock.data[fd] = clock.data.get(fd, b'') + powerkey.EV.pack(int(stamp), round((stamp-int(stamp))*1000000), typ, code, value)
        clock.enqueue = enqueue

        def select_frame(*args):
            if args[-1] == 0:
                if race: race('select', clock, tuple(args[0]), None)
                return ([fd for fd in args[0] if clock.data.get(fd)], [], [])
            frame = next(frames)
            clock.now, events, clock.charger, clock.slept = frame[:4]
            for event in events: enqueue(event)
            if len(frame) > 4:
                contact = frame[4]
                if isinstance(contact, dict):
                    keys = set(contact.get('keys', ()))
                    button = contact.get('button', False)
                    active = contact.get('slot', False)
                    if 'physical_keys' in contact:
                        clock.keys[123] = set(contact['physical_keys'])
                    if 'power' in contact:
                        if contact['power']: clock.keys.setdefault(123, set()).add(powerkey.KEY_POWER)
                        else: clock.keys.setdefault(123, set()).discard(powerkey.KEY_POWER)
                else:
                    keys, button, active = set(), contact, contact
                if button: keys.add(powerkey.BTN_TOUCH)
                clock.keys[124] = keys
                clock.slots[124] = {1: 42 if active else -1}
            return ([fd for fd in args[0] if clock.data.get(fd)], [], [])

        def read_events(fd, size):
            data = clock.data.get(fd, b'')
            if not data: raise BlockingIOError()
            clock.data[fd] = data[size:]
            return data[:size]

        if real_inputs:
            inputs = powerkey.Inputs(0)
        else:
            inputs = SimpleNamespace(devices={123: {'path': 'fake-key', 'touch': None}}, refresh=lambda *args: None, touch_unavailable=False)
        self.loop_inputs = inputs
        original_refresh = inputs.refresh
        def refresh(now, on):
            self.refresh_states.append((now, on))
            return original_refresh(now, on)
        inputs.refresh = refresh

        def find():
            present = discovery(clock.now) if discovery else True
            if tablet_inputs:
                return ['fake-key'], ({f'/dev/input/event{fd}': f'/fake/input{fd}' for fd in (11, 12, 13)}
                                      if present else {})
            return ['fake-key'], {'fake-touch': '/fake/input'} if present else {}

        def opening(path, flags):
            if path == 'fake-touch' and open_failure and open_failure(clock.now):
                raise OSError('open failed')
            if tablet_inputs and path.startswith('/dev/input/event'):
                return int(path.removeprefix('/dev/input/event'))
            return 124 if path == 'fake-touch' else 123

        def ioctl(fd, request, buf, *args):
            if race: race('ioctl', clock, fd, (request, buf if request == powerkey.EVIOCGRAB else None))
            if request == powerkey.EVIOCGRAB:
                self.grab_calls.append((clock.now, fd, buf))
                if buf == 1 and grab_failure and grab_failure(clock.now):
                    raise OSError('grab failed')
                return 0
            axes = {11: 0x3273800000000003, 12: 0x1000003, 13: 0}.get(fd, 1 << powerkey.ABS_MT_SLOT)
            if request == powerkey.evread_ioctl(0x18, 96):
                (self.power_snapshots if fd == 123 else self.snapshot_calls).append((clock.now, fd))
            if fd != 123 and snapshot_failure and snapshot_failure(clock.now):
                raise OSError('snapshot failed')
            if request == powerkey.evread_ioctl(0x23, 8):
                buf[:] = axes.to_bytes(8, 'little')
            elif request == powerkey.evread_ioctl(0x18, 96):
                buf[:] = bytes(96)
                for key in clock.keys.get(fd, ()):
                    buf[key // 8] |= 1 << (key % 8)
            elif request == powerkey.evread_ioctl(0x40 + powerkey.ABS_MT_SLOT, 24):
                # Linux may return zero absinfo even without the axis.
                buf[:] = (struct.pack('6i', 1, 0, 1, 0, 0, 0) if axes >> powerkey.ABS_MT_SLOT & 1
                          else bytes(24))
            elif request == powerkey.evread_ioctl(0x0a, 12):
                if not axes >> powerkey.ABS_MT_SLOT & 1:
                    raise OSError(errno.EINVAL, 'no MT slots')
                slots = clock.slots.get(fd, {})
                buf[:] = struct.pack('3i', powerkey.ABS_MT_TRACKING_ID,
                                     slots.get(0, -1), slots.get(1, -1))
            else: raise AssertionError(request)
            return 0

        def read_status(path, *args):
            if path == powerkey.CHG_ONLINE:
                self.charger_reads.append(clock.now)
                return clock.charger
            if path == powerkey.SUSPEND_SUCCESS:
                return str(resume_count_at(clock.now)) if resume_count_at else ''
            return ''

        def remove_request(path):
            self.assertEqual(path, '/run/sklo-powerkey/wake')
            if wake_at is not None and clock.now >= wake_at and not self.wake_removed:
                self.wake_removed.append(path)
                return
            raise FileNotFoundError(path)

        real_lstat = os.lstat

        def lstat(path):
            if volume_events is not None and path == volume_events.directory:
                return real_lstat(path)
            if path == '/run/sklo-powerkey':
                return os.stat_result((stat.S_IFDIR | 0o755,) + (0,) * 9)
            self.assertEqual(path, '/run/sklo-powerkey/wake')
            self.wake_checks.append(clock.now)
            if wake_at is None or clock.now < wake_at or self.wake_removed:
                raise FileNotFoundError(path)
            return os.stat_result((stat.S_IFREG | 0o644,) + (0,) * 9)

        def exists(path):
            if path == powerkey.LID_WAKEUP: return True
            self.ask_checks.append((path, clock.now))
            return False
        next_wake_check = float('-inf')
        def wake_poll(now):
            nonlocal next_wake_check
            if now < next_wake_check: return False
            next_wake_check = now + 1
            self.wake_checks.append(now)
            if wake_at is not None and now >= wake_at and not self.wake_removed:
                self.wake_removed.append('/run/sklo-powerkey/wake')
                return True
            return False
        def probe():
            if sleep_status_at is not None:
                return sleep_status_at(clock.now, bool(self.suspend_times))
            # Existing regression fixtures model a submitted sleep as pending
            # until a kernel resume is observed, not an arbitrary time limit.
            return 'busy' if self.suspend_times and not clock.slept else 'idle'
        config = config_override or SimpleNamespace(values=dict(DEFAULTS), reload=lambda now: None)
        with ExitStack() as stack:
            for name, value in (
                ('Inputs', lambda now: inputs), ('Screen', lambda inputs: screen),
                ('Menu', lambda: menu), ('PowerConfig', lambda **kwargs: config),
                ('rd', read_status), ('log', self.loop_logs.append),
                ('wr', lambda path, value: self.sysfs_writes.append((path, value)) or True),
                ('WakeRequest', lambda **kwargs: SimpleNamespace(poll=wake_poll)),
                ('SuspendTransaction', lambda **kwargs: SuspendTransaction(**kwargs, probe=probe, submit=request_sleep, executor=InlineExecutor())),
                ('clear_shell_charge_requests', lambda: self.cleared_requests.append(clock.now)),
                ('clear_power_menu', lambda: None),
                ('screenshot_session_available', lambda: screenshot),
                ('publish_screenshot', lambda: history.append(('screenshot', clock.now))),
            ):
                stack.enter_context(patch.object(powerkey, name, value))
            stack.enter_context(patch.dict(os.environ, SKLO_AUDIO_PIPEWIRE='1' if volume_events else '0'))
            if volume_events is not None:
                stack.enter_context(patch.object(sklo_audio_keys, 'VolumeEvents', return_value=volume_events))
                for name in ('VolumeWorker', 'Volume', 'execute'):
                    stack.enter_context(patch.object(powerkey, name, side_effect=AssertionError(name)))
            elif not background_volume:
                worker = SimpleNamespace(queue=lambda delta: history.append(('volume', 11 + delta)),
                                         busy=lambda: False, shutdown=lambda: None)
                stack.enter_context(patch.object(powerkey, 'VolumeWorker', return_value=worker))
            if graphical_menu:
                def publish(event):
                    history.append(('power-menu', event))
                    return True
                stack.enter_context(patch.object(powerkey, 'current_vt', return_value='4'))
                stack.enter_context(patch.object(powerkey, 'graphical_session', return_value=True))
                stack.enter_context(patch.object(powerkey, 'publish_power_menu', side_effect=publish))
                stack.enter_context(patch.object(powerkey, 'switch_vt', side_effect=AssertionError('live VT')))
                stack.enter_context(patch.object(menu, 'draw', side_effect=AssertionError('console draw')))
            if real_inputs:
                stack.enter_context(patch.object(powerkey, 'find_inputs', side_effect=find))
                stack.enter_context(patch.object(powerkey.os, 'open', side_effect=opening))
                stack.enter_context(patch.object(powerkey.os, 'close'))
            stack.enter_context(patch.object(powerkey.fcntl, 'ioctl', side_effect=ioctl))
            stack.enter_context(patch.object(powerkey.time, 'monotonic', side_effect=lambda: clock.now))
            stack.enter_context(patch.object(powerkey.time, 'time', side_effect=lambda:1700000000+clock.now))
            stack.enter_context(patch.object(powerkey.time, 'clock_gettime', side_effect=lambda kind:
                clock.now + (clock.slept if kind == powerkey.time.CLOCK_BOOTTIME else 0)))
            stack.enter_context(patch.object(powerkey.select, 'select', side_effect=select_frame))
            stack.enter_context(patch.object(powerkey.os, 'read', side_effect=read_events))
            stack.enter_context(patch.object(powerkey.os.path, 'exists', side_effect=exists))
            def suspend(argv, **kwargs):
                self.suspend_times.append(clock.now)
                if suspend_failure: raise suspend_failure
                return suspend_result if suspend_result is not None else subprocess.CompletedProcess(argv, 0)
            stack.enter_context(patch.object(powerkey,'publish_screen_generation',
                side_effect=lambda:self.generation_times.append(clock.now)))
            run = stack.enter_context(patch.object(powerkey.subprocess, 'run', side_effect=suspend))
            with self.assertRaises(StopIteration):
                powerkey.main()
            return history, run.call_args_list

    def test_056b_all_three_interfaces_stylus_dark_no_wake_and_suspend(self):
        history, calls = self.run_loop([
            (120, [], '0', 0),
            (121, [(12,1,320,1),(12,1,330,1),(12,0,0,0)], '0', 0),
            (130, [(13,1,158,1),(13,0,0,0)], '0', 0),
            (131, [(12,1,330,0),(12,1,320,0),(12,0,0,0)], '0', 0),
            (132, [(13,1,158,0),(13,0,0,0)], '0', 0),
            (420, [], '0', 0),
        ], real_inputs=True, tablet_inputs=True)
        self.assertEqual(history,[('off',120)])
        self.assertEqual(set(self.loop_inputs.devices),{11,12,13,123})
        self.assertEqual(self.grab_calls,[(120,fd,1) for fd in (11,12,13)])
        self.assertEqual(self.suspend_times,[420])
        self.assertEqual(self.generation_times,[0,420])
        self.assertEqual(calls[0].kwargs['timeout'],3)
        self.assertFalse(any('waking screen' in x for x in self.loop_logs))

    def test_056b_auto_blank_cancel_contact_arrives_during_grab(self):
        injected=False
        def race(phase,clock,fd,request):
            nonlocal injected
            if phase=='ioctl' and clock.now==120 and fd==124 and request==(powerkey.EVIOCGRAB,1) and not injected:
                injected=True
                clock.enqueue((124,3,57,42))
                clock.enqueue((124,1,330,1))
                clock.enqueue((124,0,0,0))
        history,_=self.run_loop([
            (120, [], '0', 0),
            (120.1, [], '0', 0),
            (121, [(124,3,57,-1),(124,1,330,0),(124,0,0,0)], '0', 0),
            (240, [], '0', 0),(241, [], '0', 0),
        ],real_inputs=True,race=race)
        self.assertTrue(injected)
        self.assertEqual(history,[('off',241)])
        self.assertEqual(self.grab_calls,[(120,124,1),(120,124,0),(241,124,1)])

    def test_056b_auto_blank_cancel_new_frame_after_snapshot(self):
        injected=False
        reads=0
        def race(phase,clock,fd,request):
            nonlocal injected,reads
            if phase=='ioctl' and clock.now==120 and fd==124 and request[0]==powerkey.evread_ioctl(0x18,96):
                reads+=1
            if phase=='select' and clock.now==120 and fd==(124,) and reads>=2 and not injected:
                injected=True
                clock.enqueue((124,1,158,1));clock.enqueue((124,0,0,0))
        history,_=self.run_loop([
            (120, [], '0', 0), (120.1, [], '0', 0),
            (121, [(124,1,158,0),(124,0,0,0)], '0', 0),
            (241, [], '0', 0),
        ],real_inputs=True,race=race)
        self.assertTrue(injected)
        self.assertEqual(history,[('off',241)])
        self.assertEqual(self.grab_calls,[(120,124,1),(120,124,0),(241,124,1)])

    def test_056b_ungrab_rechecks_kernel_and_queue(self):
        for trigger in ('snapshot','second_select'):
            with self.subTest(trigger=trigger):
                injected=False
                selects=0
                def race(phase,clock,fd,request):
                    nonlocal injected,selects
                    if phase=='select' and clock.now==121 and fd==(124,):
                        selects+=1
                    if injected or clock.now!=121: return
                    if (trigger=='snapshot' and phase=='ioctl' and fd==124
                            and request[0]==powerkey.evread_ioctl(0x18,96)) or (
                                trigger=='second_select' and phase=='select' and fd==(124,) and selects==2):
                        injected=True
                        clock.enqueue((124,1,330,1));clock.enqueue((124,0,0,0))
                history,_=self.run_loop([
                    (120, [], '0', 0),
                    (121, [(116,1)], '0', 0),
                    (121.1, [(116,0)], '0', 0),
                    (122, [(124,1,330,0),(124,0,0,0)], '0', 0),
                ],real_inputs=True,race=race)
                self.assertTrue(injected)
                self.assertEqual(history,[('off',120),('wake',121)])
                self.assertEqual(self.grab_calls,[(120,124,1),(122,124,0)])

    def test_056b_dropped_frame_cannot_release_before_resync(self):
        history,_=self.run_loop([
            (120, [], '0', 0), (121, [(124,0,3,0),(116,1)], '0', 0),
            (121.1, [(116,0)], '0', 0),
            (122, [(124,0,0,0)], '0', 0),
        ],real_inputs=True)
        self.assertEqual(history,[('off',120),('wake',121)])
        self.assertEqual(self.grab_calls,[(120,124,1),(122,124,0)])

    def test_056b_power_lost_release_before_long_no_menu_or_off(self):
        history,_=self.run_loop([
            (1, [(116,1)], '0', 0),
            (2, [], '0', 0, {'power':False}),
            (2.5, [], '0', 0),
            (122, [], '0', 0),
        ])
        self.assertEqual(history,[('off',122)])
        self.assertEqual(self.power_snapshots,[(2.5,123)])
        self.assertIn('power key: lost release reconciled',self.loop_logs)

    def test_056b_power_held_and_lost_release_after_long(self):
        history,_=self.run_loop([
            (1, [(116,1)], '0', 0), (2.5, [], '0', 0),
            (11, [], '0', 0, {'power':True}),
            (15.9, [], '0', 0, {'power':False}),
            (16, [], '0', 0), (23, [], '0', 0),
            (142, [], '0', 0),
        ])
        self.assertEqual(history,[('menu',2.5),('off',142)])
        self.assertEqual(self.power_snapshots,[(2.5,123),(11,123),(16,123)])
        self.assertEqual(self.loop_logs.count('power key: lost release reconciled'),1)

    def test_056b_lost_chord_power_release_does_not_consume_next_volume(self):
        history,_=self.run_loop([
            (1, [(116,1),(115,1)], '0', 0),
            (1.1, [(115,0)], '0', 0),
            (11, [], '0', 0, {'power':False}),
            (12, [(115,1)], '0', 0), (12.4, [], '0', 0),
        ],graphical_menu=True,screenshot=True)
        self.assertEqual(history,[('screenshot',1),('volume',12)])
        self.assertEqual(self.power_snapshots,[(11,123)])

    def test_062b_volume_release_and_repeat_do_not_wake_dark_screen(self):
        for key in (114,115):
            with self.subTest(key=key):
                history,_=self.run_loop([
                    (1, [(key,1)], '0', 0),
                    (2, [(116,1)], '0', 0),
                    (2.1, [(116,0)], '0', 0),
                    (2.3, [(key,2)], '0', 0),
                    (2.4, [(key,0)], '0', 0),
                    (3, [(key,1)], '0', 0),
                    (3.2, [(key,0)], '0', 0),
                ])
                self.assertEqual(history,[('volume',11+(1 if key==115 else -1)),
                                          ('off',2.1),('wake',3)])
                self.assertEqual(self.wake_attempt_times,[3])

    def test_062b_long_press_not_throttled_by_pending_sleep(self):
        history,_=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [], '0', 0), (422, [], '0', 0),
            (423, [(116,1)], '0', 0), (424.5, [], '0', 0),
            (425, [], '0', 0), (426, [], '0', 0),
            (427, [], '0', 0), (428, [], '0', 0),
            (428.2, [], '0', 0), (428.3, [(116,0)], '0', 0),
        ],suspend_failure=subprocess.TimeoutExpired('busctl',3),
           sleep_status_at=lambda now,submitted:'unknown' if submitted and now<425 else 'idle')
        self.assertIn(('wake',423),history)
        menus=[t for kind,t in history if kind=='menu']
        self.assertEqual(len(menus),1)
        self.assertEqual(menus,[428.2])
        self.assertEqual(self.power_snapshots,[(428.2,123)])

    def test_062b2_long_release_cannot_open_menu_during_pending_sleep(self):
        history,_=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [], '0', 0), (422, [], '0', 0),
            (423, [(116,1)], '0', 0), (425, [(116,0)], '0', 0),
        ],suspend_failure=subprocess.TimeoutExpired('busctl',3),
          sleep_status_at=lambda now,submitted:"unknown" if submitted else "idle")
        self.assertEqual(self.suspend_times,[420])
        self.assertIn(("wake",423),history)
        self.assertFalse(any(event=="menu" for event,_ in history))

    def test_062b_failed_touch_rescans_after_first_minute(self):
        inputs=powerkey.Inputs(0)
        inputs.failed.add("fake-touch")
        with patch.object(powerkey,"find_inputs",return_value=([],{"fake-touch":"/fake/input"})) as find, \
             patch.object(powerkey.os,"open",side_effect=OSError("fixture")), \
             patch.object(powerkey,"log"):
            inputs.refresh(61,True)
            self.assertEqual(inputs.next_scan,63)
            inputs.refresh(62.99,True)
            self.assertEqual(find.call_count,1)
            inputs.refresh(63,True)
            self.assertEqual(find.call_count,2)
            self.assertEqual(inputs.next_scan,65)

    def test_056b_wake_retries_bounded_no_dark_touch_wake(self):
        history,_=self.run_loop([
            (120, [], '0', 0),
            (121, [(116,1)], '0', 0), (121.1, [(116,0)], '0', 0),
            (122, [], '0', 0), (123, [], '0', 0),
            (124, [(124,1,330,1),(124,0,0,0)], '0', 0),
            (125, [(124,1,330,0),(124,0,0,0)], '0', 0),
            (126, [], '0', 0), (127, [(116,1)], '0', 0),
            (127.1, [(116,0)], '0', 0),
        ],real_inputs=True,wake_failure=lambda now:now<127)
        self.assertEqual(history,[('off',120),('wake',127)])
        self.assertEqual(self.wake_attempt_times,[121,122,123,127])
        self.assertEqual(self.grab_calls,[(120,124,1),(127,124,0)])
        self.assertEqual(self.loop_logs.count('screen wake retries exhausted; waiting for new wake request'),1)

    def test_062_uncertain_suspend_reconciles_then_retries_on_normal_timer(self):
        history,calls=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [], '0', 0), (422, [], '0', 0), (423, [], '0', 0),
            (424, [], '0', 0), (425, [], '0', 0), (426, [], '0', 0),
            (700, [], '0', 0), (730, [], '0', 0),
        ],suspend_failure=subprocess.TimeoutExpired('busctl',3),
           sleep_status_at=lambda now, submitted:'idle')
        self.assertEqual(history,[('off',120)])
        self.assertEqual(len(self.suspend_times),2)
        self.assertEqual(self.suspend_times[0],420)
        self.assertIn('suspend request uncertain; three idle observations, no sleep confirmed',self.loop_logs)
        self.assertEqual(calls[0].args[0],[*LOGIN,'call',*MANAGER,'Suspend','b','false'])
        self.assertEqual(calls[0].kwargs['timeout'],3)

    def test_062b_refused_allows_normal_auto_sleep_retry(self):
        history,_=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0), (421, [], '0', 0),
            (720, [], '0', 0), (721, [], '0', 0), (722, [], '0', 0),
        ],suspend_result=subprocess.CompletedProcess([],1,stderr='Call failed: Access denied'),
           sleep_status_at=lambda now, submitted:'idle')
        self.assertEqual(history,[('off',120)])
        self.assertEqual(self.suspend_times,[420,720])
        self.assertIn('suspend request refused',self.loop_logs)

    def test_062b_unknown_wake_via_power_charger_and_request(self):
        for kind in ('power','charger','request'):
            with self.subTest(kind=kind):
                frames=[(120, [], '0', 0), (420, [], '0', 0),
                        (421, [], '0', 0), (422, [], '0', 0)]
                if kind=='power':
                    frames += [(423, [(116,1)], '0', 0), (423.1, [(116,0)], '0', 0)]
                elif kind=='charger':
                    frames += [(423, [], '1', 0), (424, [], '1', 0), (425, [], '1', 0), (426, [], '1', 0), (427, [], '1', 0)]
                else:
                    frames += [(423, [], '0', 0)]
                history,_=self.run_loop(frames,suspend_failure=subprocess.TimeoutExpired('busctl',3),
                      sleep_status_at=lambda now, submitted:'unknown' if submitted else 'idle',
                      wake_at=423 if kind=='request' else None)
                self.assertEqual(self.suspend_times,[420])
                self.assertEqual(history[0],('off',120))
                self.assertEqual(len(history),2)
                self.assertEqual(history[-1][0],'wake')
                self.assertGreaterEqual(history[-1][1],423)

    def test_056v_pending_suspend_latches_power_until_resume(self):
        history,calls=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [(116,1)], '0', 0), (421.2, [(116,0)], '0', 0),
            (422, [], '0', 0), (423, [(116,1)], '0', .25),
            (423.1, [(116,0)], '0', .25), (425.1, [], '0', .25),
        ])
        self.assertEqual(history,[('off',120),('wake',423)])
        self.assertEqual(self.suspend_times,[420])
        self.assertEqual([c.args[0] for c in calls],[[*LOGIN,'call',*MANAGER,'Suspend','b','false']])

    def test_056v_pending_suspend_confirmed_charger_wakes_on_resume(self):
        history,calls=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [], '1', 0), (422, [], '1', 0), (423, [], '1', 0),
            (424, [], '1', 0), (425, [], '1', 3), (426, [], '1', 3),
        ])
        self.assertEqual(history,[('off',120),('wake',425)])
        self.assertEqual(self.suspend_times,[420])
        self.assertEqual(len(calls),1)

    def test_062_delayed_transaction_resumes_after_old_deadline(self):
        history,calls=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [(116,1)], '0', 0), (421.1, [(116,0)], '0', 0),
            (434.99, [], '0', 0), (435, [], '0', 0),
            (450, [], '0', .25), (453, [], '0', .25),
        ])
        self.assertEqual(history,[('off',120),('wake',450)])
        self.assertEqual(self.suspend_times,[420])
        self.assertEqual(len(calls),1)

    def test_062_short_sleep_interval_cannot_resubmit_pending(self):
        from types import SimpleNamespace
        cfg=SimpleNamespace(values=dict(DEFAULTS, SLEEP_AFTER=3), reload=lambda now:None)
        history,calls=self.run_loop([
            (120, [], '0', 0), (123, [], '0', 0), (124, [], '0', 0),
            (127, [], '0', 0), (140, [], '0', 0), (150, [], '0', 0),
            (155, [], '0', .25),
        ],config_override=cfg)
        self.assertEqual(self.suspend_times,[123])
        self.assertEqual(history,[('off',120),('wake',155)])
        self.assertEqual(len(calls),1)

    def test_062_kernel_counter_detects_subthreshold_resume(self):
        history,calls=self.run_loop([
            (120, [], '0', 0), (420, [], '0', 0),
            (421, [(116,1)], '0', .05), (421.1, [(116,0)], '0', .05),
            (424, [], '0', .05),
        ], resume_count_at=lambda now: 1 if now<421 else 2)
        self.assertEqual(history,[('off',120),('wake',421)])
        self.assertEqual(self.suspend_times,[420])

    def test_056v_lost_volume_release_after_screenshot_both_signs(self):
        for key,level in ((114,10),(115,12)):
            with self.subTest(key=key):
                history,_=self.run_loop([
                    (1, [(116,1),(key,1)], '0', 0),
                    (1.1, [(116,0)], '0', 0),
                    (10.99, [], '0', 0, {'physical_keys':[]}),
                    (11, [], '0', 0), (12, [(key,1)], '0', 0),
                    (12.1, [(key,0)], '0', 0),
                ],graphical_menu=True,screenshot=True)
                self.assertEqual(history,[('screenshot',1),('volume',level)])
                self.assertEqual(self.power_snapshots,[(11,123)])
                self.assertIn(f'volume key {key}: lost release reconciled',self.loop_logs)

    def test_056v_other_volume_key_not_swallowed_by_active_chord(self):
        history,_=self.run_loop([
            (1, [(116,1),(115,1)], '0', 0),
            (1.1, [(114,1)], '0', 0), (1.2, [(114,0)], '0', 0),
            (1.3, [(115,0),(116,0)], '0', 0),
        ],graphical_menu=True,screenshot=True)
        self.assertEqual(history,[('screenshot',1),('volume',10)])

    def test_056v_known_unavailable_sensor_defers_auto_off_until_recovered(self):
        history,_=self.run_loop([
            (120, [], '0', 0), (121, [], '0', 0),
            (240, [], '0', 0), (241, [], '0', 0),
            (359.99, [], '0', 0), (360, [], '0', 0),
        ],real_inputs=True,open_failure=lambda now:now<200)
        self.assertEqual(history,[('off',360)])
        self.assertFalse(any('waking screen' in line for line in self.loop_logs))
        self.assertFalse(self.loop_inputs.touch_unavailable)

    def test_056v_accumulated_real_timestamps_distinguish_short_and_long(self):
        for duration,expected in ((.1,[('off',5)]),(1.8,[('menu',5)])):
            with self.subTest(duration=duration):
                history,_=self.run_loop([
                    (5, [(123,1,116,1,2.0),(123,1,116,0,2.0+duration)], '0', 0),
                    (5.1, [], '0', 0),
                ])
                self.assertEqual(history,expected)

    def test_056v_unknown_backlight_never_auto_suspends(self):
        history,calls=self.run_loop([
            (120, [], '0', 0), (121, [(116,1)], '0', 0),
            (121.1, [(116,0)], '0', 0),
            (122, [], '0', 0), (123, [], '0', 0),
            (500, [], '0', 0), (900, [], '0', 0),
            (901, [(116,1)], '0', 0), (901.1, [(116,0)], '0', 0),
        ],wake_failure=lambda now:now<901,unknown_wake=True)
        self.assertEqual(history,[('off',120),('wake',901)])
        self.assertEqual(self.wake_attempt_times,[121,122,123,901])
        self.assertFalse(calls)

    def test_dark_sensor_key_is_consumed_without_wake_or_sleep_delay(self):
        for key in (139, 158, 172, 30):
            with self.subTest(key=key):
                history, _ = self.run_loop([
                    (120, [], '0', 0),
                    (121, [(124, 1, key, 1), (124, 0, 0, 0)], '0', 0),
                    (122, [(124, 1, key, 2), (124, 0, 0, 0)], '0', 0),
                    (123, [(124, 1, key, 0)], '0', 0),
                    (124, [(124, 0, 0, 0)], '0', 0),
                    (419.99, [(124, 1, key, 1), (124, 0, 0, 0)], '0', 0),
                    (420, [(124, 1, key, 2)], '0', 0),
                ], real_inputs=True)
                self.assertEqual(history, [('off', 120)])
                self.assertEqual(self.grab_calls, [(120, 124, 1)])
                self.assertEqual(self.suspend_times, [420])
                self.assertTrue(self.loop_inputs.devices[124]['touch'].grabbed)

    def test_056_stale_touch_clears_after_ten_seconds_then_screen_blanks(self):
        for events in (
            [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)],
            [(124, 1, 158, 1), (124, 0, 0, 0)],
        ):
            with self.subTest(events=events):
                history, _ = self.run_loop([
                    (1, events, '0', 0, True),
                    (10.999, [], '0', 0, False),
                    (11, [], '0', 0, False),
                    (130.998, [], '0', 0, False),
                    (130.999, [], '0', 0, False),
                ], real_inputs=True)
                self.assertEqual(history, [('off', 130.999)])
                self.assertEqual(self.snapshot_calls, [(0, 124), (11, 124), (130.999, 124), (130.999, 124)])
                self.assertFalse(self.loop_inputs.devices[124]['touch'].touching())

    def test_056_real_stationary_slot_and_key_are_not_cleared(self):
        for kernel in ({'slot': True}, {'keys': [158]}):
            with self.subTest(kernel=kernel):
                events = ([(124, 3, 57, 42), (124, 0, 0, 0)] if 'slot' in kernel
                          else [(124, 1, 158, 1), (124, 0, 0, 0)])
                history, _ = self.run_loop([
                    (1, events, '0', 0, kernel),
                    (11, [], '0', 0, kernel),
                    (15.999, [], '0', 0, kernel),
                    (16, [], '0', 0, kernel),
                    (121, [], '0', 0, kernel),
                    (122, [], '0', 0, kernel),
                    (720, [], '0', 0, kernel),
                    (721, [], '0', 0, kernel),
                ], real_inputs=True)
                self.assertEqual(history, [])
                self.assertTrue(self.loop_inputs.devices[124]['touch'].touching())
                self.assertEqual(self.snapshot_calls, [(0, 124), (11, 124), (16, 124),
                                                        (121, 124), (720, 124)])
                self.assertEqual([x for x in self.loop_logs if 'screen off blocked' in x],
                                 ['screen off blocked by busy: contacts'] * 2)

    def test_056_dark_stale_touch_recovers_without_wake_or_sleep_delay(self):
        history, _ = self.run_loop([
            (120, [], '0', 0, False),
            (121, [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0, True),
            (130.9, [], '0', 0, False),
            (131, [], '0', 0, False),
            (420, [], '0', 0, False),
        ], real_inputs=True)
        self.assertEqual(history, [('off', 120)])
        self.assertEqual(self.suspend_times, [420])
        self.assertEqual(self.snapshot_calls, [(0, 124), (120, 124), (120, 124), (131, 124)])
        self.assertFalse(self.loop_inputs.devices[124]['touch'].touching())
        self.assertEqual(self.grab_calls, [(120, 124, 1)])

    def test_056_lost_release_while_grabbed_then_wake(self):
        history, _ = self.run_loop([
            (120, [], '0', 0, False),
            (121, [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0, True),
            (122, [(116, 1)], '0', 0, True),
            (122.1, [(116, 0)], '0', 0, False),
            (130.999, [], '0', 0, False),
            (131, [], '0', 0, False),
            (250.999, [], '0', 0, False),
        ], real_inputs=True)
        self.assertEqual(history, [('off', 120), ('wake', 122), ('off', 250.999)])
        self.assertEqual(self.grab_calls, [(120, 124, 1), (131, 124, 0), (250.999, 124, 1)])
        self.assertEqual(self.snapshot_calls, [(0, 124), (120, 124), (120, 124), (131, 124),
                                               (131, 124), (131, 124), (250.999, 124), (250.999, 124)])
        self.assertFalse(self.loop_inputs.devices[124]['touch'].touching())

    def test_056_periodic_ioctl_failure_retries_without_fabricated_release(self):
        history, _ = self.run_loop([
            (1, [(124, 3, 57, 42), (124, 0, 0, 0)], '0', 0, True),
            (11, [], '0', 0, False),
            (15.999, [], '0', 0, False),
            (16, [], '0', 0, False),
            (21, [], '0', 0, False),
            (135.999, [], '0', 0, False),
            (136, [], '0', 0, False),
        ], real_inputs=True, snapshot_failure=lambda now: 11 <= now < 21)
        self.assertEqual(history, [('off', 136)])
        self.assertEqual(self.snapshot_calls, [(0, 124), (11, 124), (16, 124), (21, 124), (136, 124), (136, 124)])
        self.assertFalse(self.loop_inputs.devices[124]['touch'].touching())
        self.assertEqual(sum('touch resync fake-touch:' in x for x in self.loop_logs), 1)
        self.assertEqual(sum('touch resync recovered:' in x for x in self.loop_logs), 1)

    def test_awake_sensor_key_resets_idle_without_grabbing(self):
        history, _ = self.run_loop([
            (100, [(124, 1, 158, 1), (124, 0, 0, 0)], '0', 0),
            (101, [(124, 1, 158, 0), (124, 0, 0, 0)], '0', 0),
            (120, [], '0', 0), (219, [], '0', 0),
        ], real_inputs=True)
        self.assertEqual(history, [])
        self.assertEqual(self.grab_calls, [])
        self.assertFalse(self.loop_inputs.devices[124]['touch'].grabbed)

    def test_dark_touch_does_not_delay_sleep_even_while_held(self):
        history, calls = self.run_loop([
            (120, [], '0', 0),
            (121, [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0),
            (200, [(124, 3, 53, 100), (124, 0, 0, 0)], '0', 0),
            (419.99, [(124, 3, 53, 200), (124, 0, 0, 0)], '0', 0),
            (420, [(124, 3, 53, 300), (124, 0, 0, 0)], '0', 0),
        ], real_inputs=True)
        self.assertEqual(history, [('off', 120)])
        self.assertEqual(self.suspend_times, [420])
        self.assertEqual(calls[0].args, ([*LOGIN, 'call', *MANAGER, 'Suspend', 'b', 'false'],))
        self.assertEqual(self.grab_calls, [(120, 124, 1)])
        self.assertTrue(self.loop_inputs.devices[124]['touch'].touching())

    def test_button_wake_releases_grab_only_after_all_contacts_and_keys(self):
        for key in (116, 114, 115):
            with self.subTest(key=key):
                history, _ = self.run_loop([
                    (120, [], '0', 0),
                    (121, [(124, 3, 57, 42), (124, 1, 330, 1),
                           (124, 1, 158, 1), (124, 0, 0, 0)], '0', 0),
                    (122, [(key, 1)], '0', 0),
                    (122.1, [(key, 0)], '0', 0),
                    (123, [(124, 3, 57, -1), (124, 1, 330, 0), (124, 0, 0, 0)], '0', 0),
                    (124, [(124, 1, 158, 0)], '0', 0),
                    (125, [(124, 0, 0, 0)], '0', 0),
                ], real_inputs=True)
                self.assertEqual(history, [('off', 120), ('wake', 122)])
                self.assertEqual(self.grab_calls, [(120, 124, 1), (125, 124, 0)])

    def test_awake_touch_resets_idle_without_grabbing(self):
        history, _ = self.run_loop([
            (100, [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0),
            (101, [(124, 3, 57, -1), (124, 1, 330, 0), (124, 0, 0, 0)], '0', 0),
            (120, [], '0', 0), (219, [], '0', 0),
        ], real_inputs=True)
        self.assertEqual(history, [])
        self.assertEqual(self.grab_calls, [])

    def test_touch_intent_awake_first_contact_only(self):
        offers = []
        def offer(publisher, tracker, screen, sec, usec):
            if tracker.contact_started:
                offers.append((screen, tracker.grabbed))
        with patch.object(powerkey.TouchPublisher, 'offer', autospec=True, side_effect=offer):
            history, _ = self.run_loop([
                (100, [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0),
                (101, [(124, 3, 53, 200), (124, 3, 57, -1), (124, 1, 330, 0), (124, 0, 0, 0)], '0', 0),
                (221, [], '0', 0),
                (222, [(124, 3, 57, 43), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0),
            ], real_inputs=True)
        self.assertEqual(history, [('off', 221)])
        self.assertEqual(offers, [(True, False), (False, True)])

    def test_wake_request_wakes_and_is_removed(self):
        history, _ = self.run_loop([
            (120, [], '0', 0), (120.5, [], '0', 0),
            (121, [], '0', 0), (122, [], '0', 0),
        ], real_inputs=True, wake_at=120.5)
        self.assertEqual(history, [('off', 120), ('wake', 121)])
        self.assertEqual(self.wake_removed, ['/run/sklo-powerkey/wake'])
        self.assertEqual(self.grab_calls, [(120, 124, 1), (121, 124, 0)])

    def test_main_applies_lid_wake_on_start_and_config_change(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, 'power.conf')
            def write(value):
                with open(path, 'w') as stream:
                    stream.write(f'SCREEN_OFF_AFTER=120\nSLEEP_AFTER=300\nLID_WAKE={value}\n')
                stamp = os.stat(path).st_mtime_ns + 1000000000
                os.utime(path, ns=(stamp, stamp))
            write(0)
            def frames():
                yield (1, [], '0', 0)
                write(1)
                yield (2, [], '0', 0)
                yield (3, [], '0', 0)
                write(0)
                yield (4, [], '0', 0)
                yield (5, [], '0', 0)
            self.run_loop(frames(), config_override=PowerConfig(path))
        self.assertEqual(self.sysfs_writes, [
            (powerkey.LID_WAKEUP, value) for value in ('disabled', 'enabled', 'disabled')])

    def test_absent_touch_allows_off_and_logs_once(self):
        history, _ = self.run_loop([
            (120, [], '0', 0), (121, [(116, 1)], '0', 0),
            (121.1, [(116, 0)], '0', 0), (241.1, [], '0', 0),
        ], real_inputs=True, discovery=lambda now: False)
        self.assertEqual(history, [('off', 120), ('wake', 121), ('off', 241.1)])
        self.assertEqual(self.loop_logs.count('touch absent: screen off without touch grab'), 1)

    def test_late_and_reopened_touch_failure_wakes(self):
        for reopened in (False, True):
            for failure in ('open', 'grab'):
                with self.subTest(reopened=reopened, failure=failure):
                    options = {failure + '_failure': lambda now: now >= 150}
                    history, _ = self.run_loop([
                        (120, [], '0', 0), (150, [], '0', 0),
                        (151, [], '0', 0),
                    ], real_inputs=True,
                        discovery=lambda now: now >= 150 or (reopened and now < 120), **options)
                    self.assertEqual(history, [('off', 120), ('wake', 150)])
                    self.assertTrue(any('waking screen' in line for line in self.loop_logs))
                    self.assertFalse(any(d['touch'] for d in self.loop_inputs.devices.values()))

    def test_live_grab_failure_prevents_blank(self):
        history, _ = self.run_loop([(120, [], '0', 0)], real_inputs=True,
                                   grab_failure=lambda now: True)
        self.assertEqual(history, [])
        self.assertTrue(any('touch grab' in line for line in self.loop_logs))

    def test_manual_off_held_and_new_touches_never_wake(self):
        history, _ = self.run_loop([
            (1, [(124, 3, 57, 42), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0, True),
            (2, [(116, 1)], '0', 0), (2.1, [(116, 0)], '0', 0),
            (3, [(124, 3, 53, 200), (124, 0, 0, 0)], '0', 0),
            (4, [(124, 3, 57, -1), (124, 1, 330, 0), (124, 0, 0, 0)], '0', 0, False),
            (5, [(124, 3, 57, 43), (124, 1, 330, 1), (124, 0, 0, 0)], '0', 0, True),
        ], real_inputs=True)
        self.assertEqual(history, [('off', 2.1)])
        self.assertTrue(self.loop_inputs.devices[124]['touch'].grabbed)

    def test_syn_dropped_resyncs_dark_contact_without_waking(self):
        history, _ = self.run_loop([
            (120, [], '0', 0),
            (121, [(124, 0, 3, 0), (124, 3, 57, 999), (124, 0, 0, 0)], '0', 0, True),
        ], real_inputs=True)
        self.assertEqual(history, [('off', 120)])
        self.assertTrue(self.loop_inputs.devices[124]['touch'].grabbed)
        self.assertEqual(self.loop_inputs.devices[124]['touch'].slots, {0: -1, 1: 42})

    def test_disappeared_touch_allows_later_manual_blank(self):
        history, _ = self.run_loop([
            (2, [], '0', 0), (3, [(116, 1)], '0', 0),
            (3.1, [(116, 0)], '0', 0),
        ], real_inputs=True, discovery=lambda now: now < 2)
        self.assertEqual(history, [('off', 3.1)])
        self.assertIn('input disappeared: fake-touch', self.loop_logs)
        self.assertEqual(self.loop_logs.count('touch absent: screen off without touch grab'), 1)

    def test_poll_charger_and_asks_at_most_once_per_second(self):
        self.run_loop([(i / 5, [], '0', 0) for i in range(1, 16)])
        for values in (self.charger_reads, self.wake_checks,
                       [now for path, now in self.ask_checks if path.endswith('/ask')],
                       [now for path, now in self.ask_checks if path.endswith('/ask_perm')]):
            self.assertGreaterEqual(len(values), 2)
            self.assertTrue(all(b - a >= 1 for a, b in zip(values, values[1:])), values)

    def test_volume_on_screen_keeps_changing_volume(self):
        history, _ = self.run_loop([(1, [(115, 1)], '0', 0), (2, [(114, 1)], '0', 0)])
        self.assertEqual(history, [('volume', 12), ('volume', 10)])

    def test_pipewire_keys_publish_ordered_steps_only_outside_the_graphical_menu(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            directory.chmod(0o755)
            seq = iter((1, 2, 3))
            events = sklo_audio_keys.VolumeEvents(directory, lambda: next(seq), os.getuid())
            journal = directory / 'events.json'
            for key in (114, 115):
                with self.subTest(key=key):
                    history, _ = self.run_loop([
                        (120, [], '0', 0), (121, [(key, 1)], '0', 0),
                        (121.2, [(key, 2)], '0', 0), (121.3, [(key, 0)], '0', 0),
                    ], volume_events=events)
                    self.assertEqual(history, [('off', 120), ('wake', 121)])
                    self.assertFalse(journal.exists())

            history, calls = self.run_loop([
                (1, [(116, 1)], '0', 0), (2.5, [], '0', 0),
                (2.6, [(116, 0)], '0', 0), (3, [(115, 1)], '0', 0),
                (4, [(114, 1)], '0', 0), (5, [(116, 1)], '0', 0), (5.1, [(116, 0)], '0', 0),
            ], graphical_menu=True, volume_events=events)
            self.assertEqual(history, [('power-menu', 'open'), ('power-menu', 'up'),
                                       ('power-menu', 'down'), ('power-menu', 'confirm')])
            self.assertFalse(calls)
            self.assertFalse(journal.exists())

            history, calls = self.run_loop([
                (1, [(115, 1), (114, 1)], '0', 0), (1.1, [(114, 1)], '0', 0),
            ], volume_events=events)
            self.assertFalse(history)
            self.assertFalse(calls)
            self.assertEqual(json.loads(journal.read_text()), [
                {'seq': 1, 'op': 'up'}, {'seq': 2, 'op': 'down'}, {'seq': 3, 'op': 'down'},
            ])

    def test_slow_alsactl_leaves_loop_free_to_handle_short_power_press(self):
        started, release, second_store = Event(), Event(), Event()
        commands = []
        store_released = []

        def execute(argv, *, timeout):
            commands.append((argv, timeout))
            if argv != sklo_volume.STORE_COMMAND:
                return
            if started.is_set():
                second_store.set()
                return
            started.set()
            store_released.append(release.wait(3))

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'volume'
            volume = sklo_volume.Volume(path, os.geteuid(), os.getegid())

            def frames():
                start = perf_counter()
                try:
                    yield (1, [(115, 1)], '0', 0)
                    self.assertTrue(started.wait(1), 'alsactl did not start')
                    self.assertEqual(path.read_bytes(), b'12')
                    yield (1.05, [(114, 1)], '0', 0)
                    yield (1.1, [(116, 1)], '0', 0)
                    yield (1.2, [(116, 0)], '0', 0)
                    self.assertEqual(path.read_bytes(), b'12')
                    self.assertLess(perf_counter() - start, 1)
                    yield (400, [], '0', 0)
                    self.assertEqual(self.suspend_times, [])
                finally:
                    release.set()
                self.assertTrue(second_store.wait(1), 'second step did not store after the first')

            with patch.object(powerkey, 'Volume', return_value=volume), \
                 patch.object(powerkey, 'execute', side_effect=execute):
                history, _ = self.run_loop(frames(), background_volume=True)
            self.assertEqual(history, [('off', 1.2)])
            self.assertEqual((path.read_bytes(), stat.S_IMODE(path.stat().st_mode)), (b'11', 0o644))
        self.assertEqual(store_released, [True])
        self.assertEqual(commands, [
            (sklo_volume.mixer_command(12), 1), (sklo_volume.STORE_COMMAND, 5),
            (sklo_volume.mixer_command(11), 1), (sklo_volume.STORE_COMMAND, 5),
        ])

    def test_rapid_volume_presses_during_mixer_step_share_one_store(self):
        started, release, stored = Event(), Event(), Event()
        commands = []

        def execute(argv, *, timeout):
            commands.append(argv)
            if len(commands) == 1:
                started.set()
                if not release.wait(3):
                    raise TimeoutError('first mixer step was not released')
            elif argv == sklo_volume.STORE_COMMAND:
                stored.set()

        def frames():
            try:
                yield (1, [(115, 1)], '0', 0)
                self.assertTrue(started.wait(1), 'first mixer step did not start')
                for now, key in enumerate((115, 115, 114, 115, 115), 2):
                    yield (now, [(key, 1)], '0', 0)
            finally:
                release.set()
            self.assertTrue(stored.wait(1), 'ALSA state was not saved')

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'volume'
            volume = sklo_volume.Volume(path, os.geteuid(), os.getegid())
            with patch.object(powerkey, 'Volume', return_value=volume), \
                 patch.object(powerkey, 'execute', side_effect=execute):
                self.run_loop(frames(), background_volume=True)
            self.assertEqual(path.read_bytes(), b'15')
        self.assertEqual(commands, [sklo_volume.mixer_command(12),
                                    sklo_volume.mixer_command(15), sklo_volume.STORE_COMMAND])

    def test_screenshot_both_orders_without_volume_power_or_long_menu(self):
        for first, second in ((116,115),(115,116)):
            with self.subTest(first=first):
                history, calls = self.run_loop([
                    (1, [(first,1)], '0', 0),
                    (1.2, [(second,1)], '0', 0),
                    (2.8, [(first,2),(second,2)], '0', 0),
                    (3, [(first,0),(second,0)], '0', 0),
                    (3.4, [], '0', 0),
                ], graphical_menu=True, screenshot=True)
                self.assertEqual(history, [('screenshot',1.2)])
                self.assertFalse(calls)

    def test_screenshot_simultaneous_and_separate_buttons(self):
        history, calls = self.run_loop([
            (1, [(115,1),(116,1)], '0', 0),
            (1.1, [(115,0),(116,0)], '0', 0),
            (2, [(115,1)], '0', 0),
            (2.31, [], '0', 0),
            (2.4, [(115,0)], '0', 0),
            (2.5, [(114,1)], '0', 0),
            (3, [(116,1)], '0', 0),
            (3.1, [(116,0)], '0', 0),
        ], graphical_menu=True, screenshot=True)
        self.assertEqual(history, [('screenshot',1),('volume',12),('volume',10),('off',3.1)])
        self.assertFalse(calls)

    def test_screenshot_keeps_volume_step_order(self):
        history, calls = self.run_loop([
            (1, [(115,1)], '0', 0),
            (1.1, [(114,1)], '0', 0),
            (1.2, [(115,0),(114,0)], '0', 0),
            (1.4, [], '0', 0),
        ], graphical_menu=True, screenshot=True)
        self.assertEqual(history, [('volume',12),('volume',10)])
        self.assertFalse(calls)

    def test_screenshot_outside_window_and_long_power_menu(self):
        history, calls = self.run_loop([
            (1, [(115,1)], '0', 0),
            (1.4, [(116,1)], '0', 0),
            (1.5, [(115,0)], '0', 0),
            (2.9, [], '0', 0),
            (3, [(116,0)], '0', 0),
            (3.2, [(115,1)], '0', 0),
            (3.3, [(115,0)], '0', 0),
            (3.5, [(114,1)], '0', 0),
            (4, [(116,1)], '0', 0),
            (4.1, [(116,0)], '0', 0),
        ], graphical_menu=True, screenshot=True)
        self.assertEqual(history, [('volume',12),('power-menu','open'),('power-menu','up'),
                                   ('power-menu','down'),('power-menu','confirm')])
        self.assertFalse(calls)

    def test_screenshot_does_not_capture_dark_screen_or_released_first_key(self):
        history, calls = self.run_loop([
            (120, [], '0', 0),
            (121, [(116,1)], '0', 0),
            (121.1, [(115,1)], '0', 0),
            (121.2, [(116,0),(115,0)], '0', 0),
            (122, [(115,1)], '0', 0),
            (122.1, [(115,0)], '0', 0),
            (122.2, [(116,1)], '0', 0),
            (122.3, [(116,0)], '0', 0),
        ], graphical_menu=True, screenshot=True)
        self.assertEqual(history, [('off',120),('wake',121),('volume',12),('off',122.3)])
        self.assertFalse(calls)

    def test_graphical_menu_routes_actual_keys_without_volume_or_power_commands(self):
        history, calls = self.run_loop([
            (1, [(116, 1)], '0', 0), (2.5, [], '0', 0),
            (2.6, [(116, 0)], '0', 0), (3, [(115, 1)], '0', 0),
            (4, [(114, 1)], '0', 0), (5, [(116, 1)], '0', 0),
            (5.1, [(116, 0)], '0', 0), (6, [(115, 1)], '0', 0),
        ], graphical_menu=True)
        self.assertEqual(history, [('power-menu','open'),('power-menu','up'),
                                  ('power-menu','down'),('power-menu','confirm'),('volume',12)])
        self.assertFalse(calls)

    def test_graphical_menu_timeout_after_last_move(self):
        history, calls = self.run_loop([
            (1, [(116, 1)], '0', 0), (2.5, [(116, 0)], '0', 0),
            (3, [(114, 1)], '0', 0), (23, [], '0', 0), (23.1, [], '0', 0),
            (24, [(114, 1)], '0', 0),
        ], graphical_menu=True)
        self.assertEqual(history, [('power-menu','open'),('power-menu','down'),
                                   ('power-menu','close'),('volume',10)])
        self.assertFalse(calls)

    def test_resume_closes_graphical_menu(self):
        history, calls = self.run_loop([
            (1, [(116, 1)], '0', 0), (2.5, [(116, 0)], '0', 0),
            (3, [(115, 1)], '0', 6), (5.1, [(115, 1)], '0', 6),
        ], graphical_menu=True)
        self.assertEqual(history, [('power-menu', 'open'), ('power-menu', 'close'), ('volume', 12)])
        self.assertFalse(calls)

    def test_short_power_off_and_battery_suspend(self):
        history, calls = self.run_loop([
            (1, [(116, 1)], '0', 0), (1.1, [(116, 0)], '0', 0),
            (301, [], '0', 0), (301.1, [], '0', 0),
        ])
        self.assertIn(('off', 1.1), history)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0].args, ([*LOGIN, 'call', *MANAGER, 'Suspend', 'b', 'false'],))

    def test_short_power_wakes_without_reblanking(self):
        history, calls = self.run_loop([
            (120, [], '0', 0), (121, [(116, 1)], '0', 0),
            (121.1, [(116, 0)], '0', 0),
        ])
        self.assertEqual(history, [('off', 120), ('wake', 121)])
        self.assertFalse(calls)

    def test_volume_wakes_without_changing_volume(self):
        for key in (114, 115):
            with self.subTest(key=key):
                history, _ = self.run_loop([
                    (120, [], '0', 0), (121, [(key, 1)], '0', 0),
                    (121.2, [(key, 2)], '0', 0), (121.3, [(key, 0)], '0', 0),
                ])
                self.assertEqual(history, [('off', 120), ('wake', 121)])

    def test_long_release_at_threshold_opens_menu(self):
        history, _ = self.run_loop([
            (1, [(116, 1)], '0', 0), (2.49, [], '0', 0),
            (2.5, [(116, 0)], '0', 0), (10, [], '0', 0),
        ])
        self.assertEqual(history, [('menu', 2.5)])

    def test_only_plug_wakes_and_unplug_delays_sleep(self):
        history, calls = self.run_loop([
            (120, [], '0', 0), (121, [], '1', 0), (122, [], '1', 0),
            (123, [], '1', 0), (124, [], '1', 0), (244, [], '1', 0),
            (1000, [], '1', 0), (1001, [], '0', 0), (1002, [], '0', 0),
            (1003, [], '0', 0), (1004, [], '0', 0),
            (1303.99, [], '0', 0), (1304, [], '0', 0),
        ])
        self.assertEqual(history, [('off', 120), ('wake', 124), ('off', 244)])
        self.assertEqual(self.cleared_requests, [0, 1004])
        self.assertEqual(self.suspend_times, [1304])
        self.assertEqual(calls[0].args, ([*LOGIN, 'call', *MANAGER, 'Suspend', 'b', 'false'],))

    def test_charger_flicker_does_not_wake(self):
        frames = [(120, [], '0', 0)]
        frames += [(121+i, [], str(1-i%2), 0) for i in range(10)]
        history, calls = self.run_loop(frames)
        self.assertEqual(history, [('off',120)])
        self.assertFalse(calls)
        self.assertFalse(any('charger changed' in line for line in self.loop_logs))

    def test_charger_confirmation_and_short_unplug(self):
        frames = [(120, [], '0', 0)]
        frames += [(t, [], '1', 0) for t in range(121,125)]
        frames += [(125, [], '0', 0),(126, [], '0', 0),
                   (127, [], '1', 0),(128, [], '1', 0)]
        history, calls = self.run_loop(frames)
        self.assertEqual(history, [('off',120),('wake',124)])
        self.assertFalse(calls)
        self.assertEqual([x for x in self.loop_logs if 'charger changed' in x],
                         ['charger changed: online=True'])
        self.assertEqual(self.cleared_requests, [0])

    def test_unconfirmed_plug_blocks_sleep_without_waking(self):
        history, calls = self.run_loop([
            (120, [], '0', 0), (419, [], '0', 0),
            (420, [], '1', 0), (421, [], '1', 0),
            (422, [], '1', 0), (423, [], '1', 0)])
        self.assertEqual(history, [('off',120),('wake',423)])
        self.assertFalse(calls)

    def test_unknown_charger_blocks_sleep_without_waking(self):
        history, calls = self.run_loop([
            (120, [], '0', 0), (419, [], '0', 0),
            (420, [], '', 0), (421, [], '', 0), (422, [], '0', 0)])
        self.assertEqual(history, [('off',120)])
        self.assertEqual(self.suspend_times, [422])
        self.assertEqual(len(calls), 1)

    def test_resume_resyncs_stale_contacts_and_releases_grab(self):
        for partial_frame in (False, True):
            with self.subTest(partial_frame=partial_frame):
                events = [(124, 3, 57, 42), (124, 1, 330, 1), (124, 1, 158, 1)]
                if not partial_frame: events.append((124, 0, 0, 0))
                history, _ = self.run_loop([
                    (120, [], '0', 0), (121, events, '0', 0, True),
                    (420, [], '0', 0, True), (421, [], '0', 20, False),
                    (540.99, [], '0', 20), (541, [], '0', 20),
                ], real_inputs=True)
                self.assertEqual(history, [('off', 120), ('wake', 421), ('off', 541)])
                self.assertEqual(self.grab_calls, [(120, 124, 1), (421, 124, 0), (541, 124, 1)])
                self.assertFalse(self.loop_inputs.devices[124]['touch'].touching())
                self.assertEqual(self.suspend_times, [420])

    def test_resume_snapshot_failure_removes_ready_device_without_extra_wake(self):
        history, _ = self.run_loop([
            (120, [], '0', 0),
            (121, [(124, 1, 330, 1)], '0', 20),
        ], real_inputs=True, snapshot_failure=lambda now: now >= 121)
        self.assertEqual(history, [('off', 120), ('wake', 121)])
        self.assertNotIn(124, self.loop_inputs.devices)
        self.assertTrue(any('touch resume fake-touch' in line for line in self.loop_logs))

    def test_resume_wakes_and_ignores_power_for_two_seconds(self):
        history, _ = self.run_loop([
            (120, [], '0', 0), (121, [(116, 1)], '0', 20),
            (121.1, [(116, 0)], '0', 20), (240, [], '0', 20),
            (241, [], '0', 20),
        ])
        self.assertEqual(history, [('off', 120), ('wake', 121), ('off', 241)])
        self.assertIn((121, True), self.refresh_states)


if __name__ == '__main__':
    unittest.main()
