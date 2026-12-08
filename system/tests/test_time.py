# SPDX-License-Identifier: GPL-2.0-or-later
"""Temporary roots and Unix sockets; no live timedated, RTC or network."""
import contextlib
from datetime import datetime, timezone
import fcntl
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

SYSTEM = Path(__file__).resolve().parents[1]
NOW = 1797000000


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(SYSTEM / path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


h = load('time_helper_fixture', 'usr/local/sbin/sklo-time-helper')
cli = load('time_cli_fixture', 'usr/local/bin/sklo-time')


class FakeClock:
    def __init__(self):
        self.values = dict(NTP='yes', NTPSynchronized='yes', Timezone='UTC', LocalRTC='no')
        self.calls = []

    def status(self):
        return self.values.copy()

    def call(self, *args):
        self.calls.append(args)
        if args[0] == 'set-ntp':
            self.values['NTP'] = 'yes' if args[1] == 'true' else 'no'
        if args[0] == 'set-timezone':
            self.values['Timezone'] = args[1]


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.root.chmod(0o700)
        self.state = self.root / 'state'
        self.state.mkdir(mode=0o700)
        self.state.chmod(0o700)
        self.rtc = self.root / 'wakealarm'
        self.rtc.write_text('0\n')
        self.rtc_clock = self.root / 'since_epoch'
        self.rtc_clock.write_text(f'{NOW}\n')
        self.location = self.root / 'geolocation'
        self.adjtime = self.root / 'adjtime'
        self.zones = self.root / 'zoneinfo'
        self.zones.mkdir()
        self.zones.chmod(0o755)
        (self.zones / 'Europe').mkdir()
        (self.zones / 'Europe').chmod(0o755)
        (self.zones / 'Europe/Berlin').write_bytes(b'TZif' + b'fixture')
        (self.zones / 'UTC').symlink_to('Europe/Berlin')
        self.clock = FakeClock()
        self.now = NOW
        self.logs = []
        self.schedule = Mock()
        self.helper = self.new_helper()

    def new_helper(self):
        return h.Helper(h.Store(self.state, os.getuid()), self.clock, h.Wake(self.rtc),
                        lambda: self.now, self.zones, self.location, self.adjtime, self.schedule)

    def ask(self, obj=None, *, raw=None, check=lambda c: True, timeout=.05):
        client, server = socket.socketpair()
        with client, server:
            data = h.encode(obj) if raw is None else raw
            if data:
                client.sendall(data)
            h.serve(server, self.helper, check, self.logs.append, timeout)
            client.settimeout(1)
            return client.recv(h.MAX_LINE + 1)

    def assert_error(self, code, obj=None, **kw):
        self.assertEqual(self.ask(obj, **kw), ('ERR ' + code + '\n').encode())

    def status(self):
        return json.loads(self.ask({'op': 'status'}))

    def set_alarms(self, *items):
        return self.ask({'op': 'alarms-set', 'alarms': [dict(id=i, utc=t) for i,t in items]})

    def test_status_read_only_before_claim(self):
        self.rtc.write_text(str(NOW + 100))
        s = self.status()
        self.assertEqual((s['ntp'], s['synchronized'], s['timezone'], s['utc']), (True, True, 'UTC', NOW))
        self.assertEqual(s['rtc_wake_utc'], NOW + 100)
        self.assertFalse(s['rtc_managed'])
        self.helper.refresh()
        self.assertFalse((self.state / 'state.json').exists())
        self.assertEqual(int(self.rtc.read_text()), NOW + 100)
        self.assertEqual(self.set_alarms(('a', NOW + 200)), b'ERR rtc_conflict\n')
        self.assert_error('rtc_conflict', {'op':'alarms-clear'})
        self.assertEqual(int(self.rtc.read_text()), NOW + 100)

    def test_ntp_and_manual_time_guard(self):
        self.assert_error('ntp', {'op':'set-time','utc':NOW})
        self.assertEqual(self.clock.calls, [])
        self.assertEqual(self.ask({'op':'ntp','enabled':False}), b'OK\n')
        for value in (True, '1797000000', 1, h.MAX_TIME+1, 1800000000.1):
            self.assert_error('range', {'op':'set-time','utc':value})
        self.assertEqual(self.ask({'op':'set-time','utc':NOW}), b'OK\n')
        self.assertEqual(self.clock.calls, [('set-ntp','false'), ('set-time','@'+str(NOW))])
        self.assertEqual(self.ask({'op':'ntp','enabled':True}), b'OK\n')
        self.assert_error('range', {'op':'ntp','enabled':1})

    def test_zone_validation_and_symlink(self):
        (self.zones / 'zone.tab').write_text('metadata')
        outside = self.root / 'outside'
        outside.write_bytes(b'TZif')
        (self.zones / 'escape').symlink_to(outside)
        for prefix in ('posix', 'right'):
            (self.zones / prefix).mkdir()
            (self.zones / prefix / 'UTC').write_bytes(b'TZif')
            (self.zones / (prefix + '-alias')).symlink_to(f'{prefix}/UTC')
        (self.zones / 'posixrules').write_bytes(b'TZif')
        (self.zones / 'rules-alias').symlink_to('posixrules')
        for value in ('../outside','/etc/passwd','Europe//Berlin','Europe/../UTC','Europe',
                      'zone.tab','escape','posix/UTC','right/UTC','localtime','--help',
                      'posix-alias','right-alias','rules-alias',None,[],'x'*129):
            self.assert_error('range', {'op':'set-timezone','zone':value})
        self.assertEqual(self.clock.calls, [])
        self.assertEqual(self.ask({'op':'set-timezone','zone':'Europe/Berlin'}), b'OK\n')
        self.assertEqual(self.ask({'op':'set-timezone','zone':'UTC'}), b'OK\n')

    def test_location_pair_persistent_and_stale(self):
        data = '# Місце\n12.34 # широта\n\n-56.78\n0\n1e3\n'.encode()
        digest = hashlib.sha256(data).hexdigest()
        request = {'op':'timezone-auto','zone':'Europe/Berlin','location_sha256':digest}
        self.assert_error('location', request)
        self.location.write_bytes(data)
        self.location.chmod(0o644)
        self.assert_error('location', dict(request, location_sha256='0'*64))
        self.assertEqual(self.ask(request), b'OK\n')
        self.helper = self.new_helper()
        self.assertTrue(self.status()['location_current'])
        self.assertEqual(self.status()['timezone_mode'], 'location')
        self.location.write_bytes(b'12.35\n-56.78\n0\n1000\n')
        self.assertFalse(self.status()['location_current'])
        self.assert_error('location', request)
        self.assertEqual(self.clock.values['Timezone'], 'Europe/Berlin')
        self.assertEqual(self.ask({'op':'set-timezone','zone':'UTC'}), b'OK\n')
        self.assertEqual(self.status()['timezone_mode'], 'manual')
        self.location.chmod(0o666)
        self.assertIsNone(self.status()['location_sha256'])
        self.location.chmod(0o644)
        self.location.write_text('1_2\n-56.78\n0\n1000\n')
        self.assertIsNone(self.status()['location_sha256'])

    def test_alarm_order_restart_resume_and_clear(self):
        self.assertEqual(self.set_alarms(('b',NOW+20),('a',NOW+10),('c',NOW+20)),b'OK\n')
        self.assertEqual(self.status()['next_wake_utc'],NOW+10)
        self.assertEqual(self.status()['rtc_wake_utc'],NOW+10)
        self.helper = self.new_helper()
        self.rtc.write_text('0\n')  # simulated lost hardware state at reboot
        self.assertEqual(self.helper.refresh(),NOW+10)
        self.now = NOW+10
        self.assertEqual(self.helper.refresh(),NOW+20)
        self.assertEqual([x['id'] for x in self.status()['alarms']],['b','c'])
        self.now = NOW+20
        self.assertIsNone(self.helper.refresh())
        self.assertEqual(self.status()['alarms'],[])
        self.now = NOW
        self.assertIsNone(self.helper.refresh())  # expired IDs do not resurrect
        self.assertEqual(self.set_alarms(('new',NOW+30)), b'OK\n')
        self.assertEqual(self.ask({'op':'alarms-clear'}),b'OK\n')
        self.assertIsNone(self.status()['rtc_wake_utc'])
        self.assertTrue(self.status()['rtc_managed'])

    def test_alarm_limits_no_mutation(self):
        self.assertEqual(self.set_alarms(('keep',NOW+20)), b'OK\n')
        previous = (self.state/'state.json').read_bytes()
        bad = [None, {}, [{'id':'x','utc':NOW+4}], [{'id':'x','utc':NOW+h.HORIZON+1}],
               [{'id':'x','utc':True}], [{'id':'x','utc':'1800000000'}],
               [{'id':'../x','utc':NOW+20}], [{'id':'x'*33,'utc':NOW+20}],
               [{'id':'x','utc':NOW+20},{'id':'x','utc':NOW+21}],
               [{'id':str(i),'utc':NOW+20} for i in range(65)]]
        for value in bad:
            self.assert_error('range', {'op':'alarms-set','alarms':value})
        self.assert_error('json', {'op':'alarms-set','alarms':[{'id':'x','utc':NOW+20,'path':'/etc'}]})
        self.assertEqual((self.state/'state.json').read_bytes(),previous)
        self.assertEqual(self.status()['rtc_wake_utc'],NOW+20)
        self.assertEqual(self.set_alarms(*[(str(i),NOW+5+i) for i in range(64)]),b'OK\n')
        self.assertEqual(self.set_alarms(('last',NOW+h.HORIZON)),b'OK\n')

    def test_rtc_month_boundary_and_checkpoint_rollover(self):
        self.now = int(datetime(2027, 1, 31, tzinfo=timezone.utc).timestamp())
        self.rtc_clock.write_text(f'{self.now}\n')
        checkpoint = int(datetime(2027, 2, 27, tzinfo=timezone.utc).timestamp())
        month_limit = int(datetime(2027, 2, 28, tzinfo=timezone.utc).timestamp()) - 1
        eventual = int(datetime(2027, 3, 5, tzinfo=timezone.utc).timestamp())
        write = self.helper.wake.write

        def enforce_month_limit(value):
            if value > month_limit:
                h.fail('rtc')
            write(value)

        with patch.object(self.helper.wake, 'write', side_effect=enforce_month_limit):
            self.assertEqual(self.set_alarms(('later', eventual)), b'OK\n')
        self.assertEqual(self.status()['next_wake_utc'], eventual)
        self.assertEqual(self.status()['rtc_wake_utc'], checkpoint)
        self.schedule.assert_called_once_with(checkpoint + h.DEADLINE_DELAY)
        self.now = checkpoint + h.DEADLINE_DELAY
        self.rtc_clock.write_text(f'{self.now}\n')
        self.rtc.write_text('')  # the checkpoint fired
        self.assertEqual(self.new_helper().refresh(), eventual)
        self.schedule.assert_called_with(eventual + h.DEADLINE_DELAY)

    def test_rtc_skew_skips_unarmable_alarm_and_preserves_list(self):
        self.assertEqual(self.set_alarms(('early', NOW + 5), ('later', NOW + 30)), b'OK\n')
        self.rtc_clock.write_text(f'{NOW + 5}\n')
        self.assertEqual(self.helper.refresh(), NOW + 30)
        self.assertEqual(self.status()['next_wake_utc'], NOW + 5)
        self.schedule.assert_called_with(NOW + 5 + h.DEADLINE_DELAY)
        self.rtc_clock.write_text(f'{NOW + 31}\n')
        with patch.object(self.helper.wake, 'write') as write:
            with self.assertRaisesRegex(h.Error, 'rtc'):
                self.helper.refresh()
            write.assert_not_called()
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 30)
        self.assertEqual(len(self.status()['alarms']), 2)

    def test_resume_counts_own_fired_alarm_within_two_seconds(self):
        for offset, later in ((1, None), (2, NOW + 40)):
            with self.subTest(offset=offset):
                self.now = NOW
                self.rtc_clock.write_text(f'{NOW}\n')
                pending = [('early', NOW + 20)]
                if later:
                    pending.append(('later', later))
                self.assertEqual(self.set_alarms(*pending), b'OK\n')
                self.now = NOW + 20 - offset
                self.rtc_clock.write_text(f'{NOW + 20}\n')
                # The same skew before sleep must leave the still-armed slot intact.
                if later is None:
                    with self.assertRaisesRegex(h.Error, 'rtc'):
                        self.helper.refresh()
                    self.assertEqual(self.status()['rtc_wake_utc'], NOW + 20)
                self.rtc.write_text('')
                self.assertEqual(self.helper.refresh(resumed=True), later)
                self.assertEqual(self.status()['next_wake_utc'], later)
                self.schedule.assert_called_with(later + h.DEADLINE_DELAY if later else None)

    def test_resume_does_not_consume_alarm_with_larger_clock_skew(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
        self.now = NOW + 17
        self.rtc_clock.write_text(f'{NOW + 20}\n')
        self.rtc.write_text('')
        with self.assertRaisesRegex(h.Error, 'rtc'):
            self.helper.refresh(resumed=True)
        self.assertEqual(self.status()['next_wake_utc'], NOW + 20)

    def test_clock_jump_and_local_rtc(self):
        self.clock.values['LocalRTC']='yes'
        self.assertEqual(self.set_alarms(('a',NOW+20)),b'ERR rtc_mode\n')
        self.assertFalse((self.state/'state.json').exists())
        self.clock.values['LocalRTC']='no'
        self.assertEqual(self.set_alarms(('a',NOW+20),('b',NOW+40)),b'OK\n')
        self.adjtime.write_text('0.0 0 0\n0\nLOCAL\n')
        with self.assertRaisesRegex(h.Error,'rtc_mode'):
            self.helper.refresh()
        self.adjtime.write_text('0.0 0 0\n0\nUTC\n')
        self.now=NOW+21
        self.assertEqual(self.helper.refresh(),NOW+40)
        self.now=0
        with self.assertRaisesRegex(h.Error,'range'):
            self.helper.refresh()
        self.assertEqual(int(self.rtc.read_text()),NOW+40)

    def test_adjtime_defaults_to_utc(self):
        for content in ('0.0 0 0\n0\n', '0.0 0 0\n0\nunknown\n'):
            self.adjtime.write_text(content)
            self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
            self.assertEqual(self.helper.refresh(), NOW + 20)
        self.adjtime.write_text('0.0 0 0\n0\nLOCAL')
        self.assert_error('rtc_mode', {'op': 'alarms-clear'})
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 20)

    def test_set_time_reconciles_after_forward_jump(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20), ('b', NOW + 40)), b'OK\n')
        self.clock.values['NTP'] = 'no'

        def jump(*args):
            self.assertEqual(args, ('set-time', f'@{NOW + 21}'))
            self.now = NOW + 21
            self.rtc_clock.write_text(f'{self.now}\n')

        with patch.object(self.clock, 'call', side_effect=jump):
            self.assertEqual(self.ask({'op': 'set-time', 'utc': NOW + 21}), b'OK\n')
        self.assertEqual(self.status()['alarms'], [{'id': 'b', 'utc': NOW + 40}])
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 40)

    def test_clear_even_when_system_time_invalid(self):
        self.assertEqual(self.set_alarms(('a',NOW+20)),b'OK\n')
        self.now=0
        self.assertEqual(self.ask({'op':'alarms-clear'}),b'OK\n')
        self.assertIsNone(self.status()['rtc_wake_utc'])

    def test_revalidate_alarm_after_slow_clock_query(self):
        status = self.clock.status
        def slow_status():
            self.now += 3
            return status()
        with patch.object(self.clock,'status',side_effect=slow_status):
            self.assertEqual(self.set_alarms(('a',NOW+5)),b'ERR range\n')
        self.assertFalse((self.state/'state.json').exists())

    def test_rtc_failure_leaves_previous_state_and_restores_slot(self):
        self.assertEqual(self.set_alarms(('a',NOW+20)),b'OK\n')
        previous = (self.state / 'state.json').read_bytes()
        write = self.helper.wake.write

        def fail_new_target(value):
            if value == NOW + 40:
                h.fail('rtc')
            write(value)

        with patch.object(self.helper.wake, 'write', side_effect=fail_new_target) as change:
            self.assertEqual(self.set_alarms(('b',NOW+40)),b'ERR rtc\n')
            self.assertEqual(change.call_args_list, [call(0), call(NOW + 40), call(NOW + 20)])
        self.assertEqual((self.state / 'state.json').read_bytes(), previous)
        self.assertEqual(self.status()['next_wake_utc'],NOW+20)
        self.assertEqual(self.status()['rtc_wake_utc'],NOW+20)
        self.assertEqual(self.new_helper().refresh(),NOW+20)
        with patch.object(self.helper.wake,'write'):
            self.assertEqual(self.ask({'op':'alarms-clear'}),b'ERR rtc\n')
        self.assertEqual((self.state / 'state.json').read_bytes(), previous)

    def test_wake_writes_zero_then_target_and_checks_readback(self):
        self.rtc.write_text(f'{NOW + 10}\n')
        with patch.object(self.helper.wake, 'write', wraps=self.helper.wake.write) as write:
            self.helper.wake.arm(NOW + 20, NOW + 10)
            self.assertEqual(write.call_args_list, [call(0), call(NOW + 20)])
        write = self.helper.wake.write

        def truncate(utc):
            write(NOW + 19 if utc == NOW + 30 else utc)

        with patch.object(self.helper.wake, 'write', side_effect=truncate) as change:
            with self.assertRaisesRegex(h.Error, 'rtc'):
                self.helper.wake.arm(NOW + 30, NOW + 20)
            self.assertEqual(change.call_args_list, [call(0), call(NOW + 30), call(0), call(NOW + 20)])
        self.assertEqual(self.helper.wake.read(), NOW + 20)

    def test_readback_restore_leaves_a_concurrently_changed_value(self):
        wake = self.helper.wake
        with (patch.object(wake, 'read', side_effect=[NOW + 20, NOW + 19, NOW + 40]),
              patch.object(wake, 'write') as write,
              contextlib.redirect_stderr(io.StringIO()) as err):
            with self.assertRaisesRegex(h.Error, 'rtc'):
                wake.arm(NOW + 30, NOW + 20)
            self.assertEqual(write.call_args_list, [call(0), call(NOW + 30)])
            self.assertEqual(err.getvalue(), 'time rtc restore failed\n')

    def test_changed_slot_is_not_cleared_blindly(self):
        with patch.object(self.helper.wake, 'write') as write:
            self.rtc.write_text(f'{NOW + 10}\n')
            with self.assertRaisesRegex(h.Error, 'rtc_conflict'):
                self.helper.wake.arm(NOW + 20, None)
            self.rtc_clock.write_text(f'{NOW + 20}\n')
            with self.assertRaisesRegex(h.Error, 'rtc'):
                self.helper.wake.arm(NOW + 20, NOW + 10)
            write.assert_not_called()

    def test_overwrite_journal_and_legacy_state(self):
        (self.state / 'state.json').write_bytes(h.encode({
            'alarms': [{'id': 'legacy', 'utc': NOW + 20}], 'location_zone': None
        }))
        (self.state / 'state.json').chmod(0o600)
        self.rtc.write_text(f'{NOW + 10}\n')
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(self.helper.refresh(), NOW + 20)
        self.assertEqual(err.getvalue(), 'time rtc overwrite\n')
        self.assertEqual(self.status()['alarms'], [{'id': 'legacy', 'utc': NOW + 20}])

    def test_failed_save_restores_rtc(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
        with patch.object(self.helper.store, 'save', side_effect=OSError):
            self.assertEqual(self.set_alarms(('b', NOW + 30)), b'ERR io\n')
        self.assertEqual(self.status()['next_wake_utc'], NOW + 20)
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 20)

    def test_directory_fsync_error_after_rename_schedules_committed_state(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
        fsync = os.fsync

        def fail_directory(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):
                raise OSError('fixture')
            fsync(fd)

        with patch.object(h.os, 'fsync', side_effect=fail_directory):
            self.assertEqual(self.set_alarms(('b', NOW + 30)), b'ERR io\n')
        self.assertEqual(self.status()['next_wake_utc'], NOW + 30)
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 30)
        self.schedule.assert_called_with(NOW + 30 + h.DEADLINE_DELAY)

    def test_last_alarm_clear_rolls_back_if_timer_stop_fails(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
        self.schedule.side_effect = h.Error('command')
        self.assert_error('command', {'op': 'alarms-clear'})
        self.assertEqual(self.status()['next_wake_utc'], NOW + 20)
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 20)

    def test_failed_empty_save_restores_cancelled_timer(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
        self.schedule.reset_mock()
        with patch.object(self.helper.store, 'save', side_effect=OSError):
            self.assert_error('io', {'op': 'alarms-clear'})
        self.assertEqual(self.status()['next_wake_utc'], NOW + 20)
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 20)
        self.assertEqual(self.schedule.call_args_list, [call(None), call(NOW + 20 + h.DEADLINE_DELAY)])

    def test_empty_unchanged_state_skips_systemd(self):
        self.assertEqual(self.ask({'op': 'alarms-clear'}), b'OK\n')
        self.schedule.assert_not_called()
        self.assertIsNone(self.helper.refresh())
        self.schedule.assert_not_called()
        self.assertEqual(self.set_alarms(('a', NOW + 20)), b'OK\n')
        self.schedule.reset_mock()
        self.assertEqual(self.ask({'op': 'alarms-clear'}), b'OK\n')
        self.schedule.assert_called_once_with(None)
        self.assertIsNone(self.helper.refresh())
        self.schedule.assert_called_once_with(None)

    def test_permissions_lock_and_unsafe_paths(self):
        self.assertEqual(self.set_alarms(('a',NOW+20)),b'OK\n')
        for name in ('lock','state.json'):
            p=self.state/name
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
            self.assertEqual(p.stat().st_uid,os.getuid())
        with (self.state/'lock').open('rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assert_error('busy',{'op':'status'})
        state=self.state/'state.json'
        state.chmod(0o644)
        self.assert_error('io',{'op':'status'})
        state.chmod(0o600)
        state.write_bytes(b'{broken')
        self.assert_error('io',{'op':'status'})
        state.unlink()
        state.symlink_to(self.rtc)
        self.assert_error('io',{'op':'status'})
        self.assertEqual(int(self.rtc.read_text()),NOW+20)
        self.state.chmod(0o755)
        self.assert_error('io',{'op':'status'})

    def test_waiting_lock_retries_and_times_out(self):
        store = self.helper.store
        with store.directory() as directory:
            with store.lock(directory):
                with self.assertRaisesRegex(h.Error, 'busy'), store.lock(directory, wait=0.01):
                    self.fail('unexpected lock acquisition')
            with contextlib.ExitStack() as held:
                held.enter_context(store.lock(directory))
                with patch.object(h.time, 'sleep', side_effect=lambda _: held.close()) as pause:
                    with store.lock(directory, wait=1):
                        pass
                pause.assert_called_once()

    def test_status_does_not_lock_during_timedatectl(self):
        store = self.helper.store
        status = self.clock.status

        def timedatectl():
            with store.directory() as directory, store.lock(directory):
                return status()

        with patch.object(self.clock, 'status', side_effect=timedatectl):
            self.assertTrue(self.status()['ntp'])
        with store.directory() as directory, store.lock(directory, shared=True):
            self.assertTrue(self.status()['ntp'])

    def test_protocol_and_no_payload_logging(self):
        for data in (b'[]\n',b'{}\n',b'{"op":"status","op":"status"}\n',
                     b'{"op":"status","secret":"hidden"}\n',b'{"op":"ntp","enabled":NaN}\n',
                     b'\xff\n',b'{"op":[]}\n',b'{"op":"status"}\nmore'):
            self.assert_error('json',raw=data)
        self.assert_error('size',raw=b'x'*(h.MAX_LINE+1))
        self.assert_error('timeout',raw=b'{')
        self.assert_error('peer',{'op':'status'},check=lambda c:False)
        self.assertNotIn('hidden',' '.join(self.logs))
        self.assertEqual(self.clock.calls,[])

    def test_real_peer_credentials_and_nss_membership(self):
        user=SimpleNamespace(pw_uid=os.getuid(),pw_gid=os.getgid(),pw_name='andriy')
        group=SimpleNamespace(gr_gid=os.getgid()+1)
        with (patch.object(h.pwd, 'getpwnam', return_value=user),
              patch.object(h.grp, 'getgrnam', return_value=group),
              patch.object(h.os, 'getgrouplist', return_value=[user.pw_gid, group.gr_gid]) as groups):
            expected = b'OK\n' if user.pw_uid else b'ERR peer\n'
            self.assertEqual(self.ask({'op': 'ntp', 'enabled': True}, check=h.authorized), expected)
            groups.return_value = [user.pw_gid]
            self.assert_error('peer', {'op':'status'}, check=h.authorized)
            groups.side_effect = OSError
            self.assert_error('peer', {'op':'status'}, check=h.authorized)
            user.pw_uid = 0
            groups.reset_mock()
            self.assert_error('peer', {'op':'status'}, check=h.authorized)
            groups.assert_not_called()
        with patch.object(h.pwd, 'getpwnam', side_effect=KeyError):
            self.assert_error('peer', {'op':'status'}, check=h.authorized)
        with self.assertRaisesRegex(h.Error, 'peer'):
            h.authorized(Mock(getsockopt=Mock(side_effect=OSError)))

    def test_fake_timedatectl_subprocess_and_timeout(self):
        fake=self.root/'timedatectl'
        fake.write_text('#!/bin/sh\n[ "$1" = --no-ask-password ] || exit 3\n'
                        'case "$2" in\nshow) printf "NTP=no\\nNTPSynchronized=no\\nTimezone=UTC\\nLocalRTC=no\\n";;\n'
                        'set-time) [ "$3" = @1797000000 ] || exit 4;;\n*) exit 7;;\nesac\n')
        fake.chmod(0o700)
        self.helper.clock=h.Clock(str(fake))
        self.assertFalse(self.status()['ntp'])
        self.assertEqual(self.ask({'op':'set-time','utc':NOW}),b'OK\n')
        self.assert_error('command',{'op':'ntp','enabled':True})
        with patch.object(h.subprocess,'run',side_effect=subprocess.TimeoutExpired('fake',5)):
            self.assert_error('timeout',{'op':'status'})

    def test_cli_status_real_socket(self):
        path=str(self.root/'socket')
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
            listener.bind(path)
            listener.listen(1)
            def server():
                conn,_=listener.accept()
                with conn:
                    h.serve(conn,self.helper,lambda c:True,self.logs.append)
            t=threading.Thread(target=server,daemon=True)
            t.start()
            out=io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.request({'op':'status'},path),0)
            t.join(1)
            self.assertFalse(t.is_alive())
            self.assertEqual(json.loads(out.getvalue())['utc'],NOW)
        err=io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli.request({'op':'status'},path),2)
        self.assertEqual(err.getvalue(),'ERR service\n')

    def test_cli_main_alarms_set_reads_stdin(self):
        alarms = [{'id': 'a', 'utc': NOW + 20}]
        stdin = io.TextIOWrapper(io.BytesIO(h.encode(alarms)))
        with patch.object(cli.sys, 'stdin', stdin), patch.object(cli, 'request', return_value=0) as request:
            self.assertEqual(cli.main(['alarms-set']), 0)
            request.assert_called_once_with({'op': 'alarms-set', 'alarms': alarms})
        stdin = io.TextIOWrapper(io.BytesIO(b'[{"id":"a","id":"b"}]'))
        with patch.object(cli.sys, 'stdin', stdin), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(['alarms-set']), 1)
            self.assertEqual(err.getvalue(), 'ERR json\n')

    def test_helper_main_root_guard_and_socket_fd(self):
        with patch.object(h.os, 'geteuid', return_value=1000), patch.object(h, 'Helper') as helper:
            with patch.object(h.sys, 'argv', ['helper', '--reconcile']):
                self.assertEqual(h.main(), 1)
                helper.assert_not_called()
        client, server = socket.socketpair()
        with (client, server,
              patch.object(h.os, 'geteuid', return_value=0),
              patch.object(h.sys, 'argv', ['helper']),
              patch.object(h.socket, 'socket', return_value=server) as open_socket,
              patch.object(h, 'serve') as serve):
            self.assertEqual(h.main(), 0)
            open_socket.assert_called_once_with(fileno=0)
            serve.assert_called_once_with(server)

    def test_failed_pre_sleep_reconcile_still_has_post_sleep_command(self):
        self.assertEqual(self.set_alarms(('a', NOW + 20), ('b', NOW + 40)), b'OK\n')
        unit = (SYSTEM / 'etc/systemd/system/sklo-time-sleep.service').read_text().splitlines()
        self.assertIn('ExecStart=-/usr/bin/python3 -IB /usr/local/sbin/sklo-time-helper --reconcile', unit)
        self.assertIn('ExecStop=/usr/bin/python3 -IB /usr/local/sbin/sklo-time-helper --resume', unit)
        self.assertIn('RemainAfterExit=yes', unit)
        helper = self.new_helper()
        with (patch.object(h.os, 'geteuid', return_value=0),
              patch.object(h.sys, 'argv', ['helper', '--reconcile']),
              patch.object(h, 'Helper', return_value=helper),
              contextlib.redirect_stderr(io.StringIO()) as err):
            self.now = NOW + 21
            with patch.object(h.Wake, 'write', side_effect=h.Error('rtc')):
                self.assertEqual(h.main(), 1)
            with patch.object(h.sys, 'argv', ['helper', '--resume']):
                self.assertEqual(h.main(), 0)
            self.assertEqual(err.getvalue(), 'time reconcile error=rtc\n')
        self.assertEqual(self.status()['rtc_wake_utc'], NOW + 40)

    def test_event_reconcile_retries_a_transient_failure_once(self):
        with (patch.object(h.os, 'geteuid', return_value=0),
              patch.object(h.sys, 'argv', ['helper', '--reconcile', '--retry']),
              patch.object(h, 'Helper') as helper,
              patch.object(h.time, 'sleep') as sleep,
              contextlib.redirect_stderr(io.StringIO()) as err):
            refresh = helper.return_value.refresh
            refresh.side_effect = [h.Error('command'), None]
            self.assertEqual(h.main(), 0)
            self.assertEqual(refresh.call_count, 2)
            sleep.assert_called_once()
            self.assertEqual(err.getvalue(), 'time reconcile retry=command\n')
            refresh.reset_mock()
            refresh.side_effect = h.Error('rtc')
            self.assertEqual(h.main(), 1)
            self.assertEqual(refresh.call_count, 2)

    def test_units_scope_and_limits(self):
        units=SYSTEM/'etc/systemd/system'
        socket_text=(units/'sklo-time.socket').read_text()
        for line in ('Accept=yes','SocketMode=0660','SocketGroup=sklo-time','MaxConnections=4','PollLimitBurst=8'):
            self.assertIn(line,socket_text)
        for name in ('sklo-time@.service', 'sklo-time-sleep.service', 'sklo-time-reconcile.service'):
            text=(units/name).read_text()
            for line in ('UMask=0077','StateDirectoryMode=0700','NoNewPrivileges=yes','ProtectSystem=strict',
                         'ProtectClock=yes','CapabilityBoundingSet=\n','ReadWritePaths=-/sys/class/rtc/rtc0/wakealarm'):
                self.assertIn(line,text)
            self.assertNotIn('ReadWritePaths=/etc',text)
            self.assertIn('RestrictAddressFamilies=AF_UNIX', text)
            self.assertIn('SystemCallFilter=pipe pipe2', text)
        sleep=(units/'sklo-time-sleep.service').read_text()
        for line in ('Before=sleep.target','StopWhenUnneeded=yes','RemainAfterExit=yes','ExecStop='):
            self.assertIn(line,sleep)
        timer = (units / 'sklo-time-reconcile.timer').read_text()
        for line in ('WakeSystem=no', 'OnActiveSec=1s', 'OnClockChange=yes', 'OnTimezoneChange=yes'):
            self.assertIn(line, timer)
        self.assertNotIn('OnUnitInactiveSec=', timer)
        self.assertIn('Wants=sklo-time-reconcile.service', (units / 'sklo-time-next@.service').read_text())
        self.assertIn('--reconcile --retry', (units / 'sklo-time-reconcile.service').read_text())
        self.assertFalse((units / 'sklo-time-deadline.socket').exists())
        self.assertFalse((units / 'sklo-time-deadline.service').exists())


class ScheduleTests(unittest.TestCase):
    OLD = f'sklo-time-next@{NOW + 20}-0123456789abcdef.timer'
    NEW = f'sklo-time-next@{NOW + 40}-fedcba9876543210'

    def setUp(self):
        self.schedule = h.Schedule()

    def test_schedule_replaces_previous_waiting_timer(self):
        with (patch.object(self.schedule, 'call', side_effect=[f'{self.OLD} loaded active waiting\n', '', '']) as run,
              patch.object(h.time, 'time', return_value=NOW),
              patch.object(h.secrets, 'token_hex', return_value='fedcba9876543210')):
            self.schedule(NOW + 40)
        self.assertEqual(run.call_args_list, [
            call('systemctl', 'list-units', '--all', '--type=timer', '--plain', '--no-legend',
                 '--full', '--no-pager', 'sklo-time-next@*.timer'),
            call('systemd-run', '--quiet', '--collect', '--unit=' + self.NEW + '.service',
                 f'--on-calendar=@{NOW + 40}', '--timer-property=AccuracySec=1s',
                 '--timer-property=RemainAfterElapse=no', '--timer-property=WakeSystem=no'),
            call('systemctl', 'stop', '--', self.OLD),
        ])

    def test_unchanged_waiting_timer_is_kept_and_failure_keeps_previous(self):
        listing = f'{self.OLD} loaded active waiting\n'
        with patch.object(self.schedule, 'call', return_value=listing) as run:
            self.schedule(NOW + 20)
            run.assert_called_once()
        with patch.object(self.schedule, 'call', side_effect=[listing, h.Error('command')]) as run:
            with self.assertRaisesRegex(h.Error, 'command'):
                self.schedule(NOW + 40)
            self.assertEqual(run.call_count, 2)
            self.assertEqual(run.call_args.args[0], 'systemd-run')

    def test_cancel_stops_only_active_sklo_transient_timers(self):
        listing = (f'{self.OLD} loaded active running\n'
                   f'{self.NEW}.timer loaded inactive dead\n'
                   'sklo-time-reconcile.timer loaded active waiting\n'
                   'sklo-time-next@extra.timer loaded active waiting\n')
        with patch.object(self.schedule, 'call', side_effect=[listing, '']) as run:
            self.schedule(None)
        self.assertEqual(run.call_args, call('systemctl', 'stop', '--', self.OLD))

    def test_missed_deadline_is_scheduled_soon_in_the_future(self):
        with (patch.object(self.schedule, 'call', side_effect=['', '']) as run,
              patch.object(h.time, 'time', return_value=NOW)):
            self.schedule(NOW - 1)
        self.assertIn(f'--on-calendar=@{NOW + 2}', run.call_args.args)

    def test_manager_command_uses_system_bus_and_maps_errors(self):
        with patch.object(h.subprocess, 'run', return_value=SimpleNamespace(stdout='output')) as run:
            self.assertEqual(self.schedule.call('systemctl', 'list-units'), 'output')
            self.assertEqual(run.call_args.args[0],
                             ['/usr/bin/systemctl', '--system', '--no-ask-password', 'list-units'])
            self.assertEqual(run.call_args.kwargs['timeout'], 2)
        for error, code in ((subprocess.TimeoutExpired('fixture', 2), 'timeout'),
                            (subprocess.CalledProcessError(1, 'fixture'), 'command')):
            with patch.object(h.subprocess, 'run', side_effect=error):
                with self.assertRaisesRegex(h.Error, code):
                    self.schedule.call('systemctl', 'list-units')


if __name__ == '__main__':
    unittest.main()
