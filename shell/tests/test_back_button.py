# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from back_button import (Focus, Gesture, PREFIX, SHELL_BACK, close_focused, decode, modal_blocked,
                         protected, safe_process, snapshot)
from runtime_lock import acquire_lock
from dock_model import RunningOrder
from launcher import Launcher
from sway_ipc import GET_TREE


def window(ident=31, pid=4567, app='qterminal', focused=True):
    return dict(type='con', id=ident, pid=pid, app_id=app, focused=focused, nodes=[])


def tree(*windows, workspace='Термінал'):
    return dict(type='root', nodes=[dict(type='workspace', name=workspace, nodes=list(windows))])


class GestureTests(unittest.TestCase):
    def setUp(self):
        self.target = snapshot(tree(window()))
        self.g = Gesture()

    def test_short_and_threshold(self):
        for elapsed in (0, .1, 1.499):
            self.g.press(10, self.target)
            self.assertEqual(self.g.release(10+elapsed, self.target), 'short')
        self.g.press(10, self.target)
        self.assertEqual(decode(self.g.release(11.5, self.target), 11.5), (31,4567))
        self.assertIsNone(self.g.release(12, self.target))

    def test_duplicate_press_and_missing_release(self):
        self.g.press(10, self.target)
        self.g.press(11, self.target)
        self.assertEqual(self.g.release(11.5, self.target), 'short')
        self.g.press(20, self.target)
        self.assertIsNone(self.g.release(31, self.target))
        self.g.press(40, self.target)
        self.g.press(51, self.target)
        self.assertEqual(self.g.release(51.1, self.target), 'short')

    def test_changed_focus_or_modal_cancels_only_long_gesture(self):
        self.g.press(10, self.target)
        self.assertIsNone(self.g.release(12, snapshot(tree(window(32)))))
        self.g.press(10, self.target)
        self.g.cancel_long()
        self.assertIsNone(self.g.release(12, self.target))
        self.g.press(10, self.target)
        self.assertIsNone(self.g.release(12, snapshot(tree(window()), True)))
        self.g.press(10, self.target)
        self.g.cancel_long()
        self.assertEqual(self.g.release(10.2, snapshot(tree(window()), True)), 'short')

    def test_long_home_and_shell_overlays_route_to_shell(self):
        for target in (Focus('дім',31,4567,'python3'), snapshot(tree(window()),True),
                       Focus('дім'), Focus('', modal=True)):
            for elapsed in (1.5, 11):
                self.g.press(10,target)
                self.assertEqual(self.g.release(10+elapsed,target),SHELL_BACK)

    def test_long_protected_external_and_unknown_focus_fall_back_to_short(self):
        for target in (snapshot(tree(window(app='squeekboard'))), Focus('')):
            self.g.press(10,target)
            self.assertEqual(self.g.release(12,target),'short')

    def test_bad_tree_and_notification(self):
        self.assertIsNone(snapshot({}))
        self.assertIsNone(snapshot(tree(window(),window(32))))
        self.assertFalse(snapshot(tree(dict(window(),window_type='notification'))).external)
        self.assertFalse(snapshot(tree(window(pid=True))).external)

    def test_tick_bounds(self):
        for action in ('sklo-back-close:31:1:10000000000', 'sklo-back-close:31:4567:10000000000;kill',
                       'sklo-back-close:31:4567:14000000000', 'sklo-back-close:31:4567:6000000000'):
            self.assertIsNone(decode(action,10))

    def test_protected(self):
        for name in ('/usr/bin/python3.13','sway','sklo-shell','squeekboard','systemd-logind','pipewire','sshd'):
            self.assertTrue(protected(name))
        self.assertFalse(protected('/usr/bin/qterminal'))

    def test_safe_process_proc_owner_and_executable(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            pid = max(os.getpid(), os.getppid()) + 1
            process = proc / str(pid)
            process.mkdir()
            exe = process / 'exe'
            exe.symlink_to('/opt/google/chrome/chrome')
            uid = process.stat().st_uid
            if uid != 0:
                self.assertTrue(safe_process(pid, proc, uid))
            for value in (True, 1, 0, -2, str(pid), float(pid), os.getpid(), os.getppid()):
                self.assertFalse(safe_process(value, proc, uid), value)
            self.assertFalse(safe_process(pid, proc, uid + 1))
            self.assertFalse(safe_process(pid, proc, 0))
            if uid != 0:
                for target, expected in (('/usr/bin/google-chrome-stable', True),
                                         ('/opt/google/chrome/chrome (deleted)', False),
                                         ('/usr/bin/squeekboard', False)):
                    exe.unlink()
                    exe.symlink_to(target)
                    self.assertEqual(safe_process(pid, proc, uid), expected, target)
            exe.unlink()
            self.assertFalse(safe_process(pid, proc, uid))

    def test_modal_lock(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_RUNTIME_DIR':tmp,'SWAYSOCK':'/tmp/sway.sock'}):
            self.assertFalse(modal_blocked())
            p=Path(tmp)/'sklo-osk-block.sway.sock'
            fd=acquire_lock(p)
            try:self.assertTrue(modal_blocked())
            finally:os.close(fd)
            self.assertFalse(modal_blocked())
            p.unlink();p.symlink_to('/dev/null')
            self.assertTrue(modal_blocked())


class Child:
    pid = 4567

    def __init__(self, fixture):
        self.fixture = fixture
        self.signals = []
        self.code = None

    def poll(self):
        return self.code

    def terminate(self):
        self.signals.append('TERM')
        if self.fixture.mode == 'term':
            self.fixture.windows.clear()
            self.code = 0

    def kill(self):
        self.signals.append('KILL')
        if self.fixture.mode != 'linger':
            self.fixture.windows.clear()
        self.code = -9


class CloseFixture:
    def __init__(self, mode='kill', app='qterminal', owner=None, owned=True, extra=()):
        self.mode = mode
        self.app = app
        self.windows = [window(app=app), *extra]
        self.commands = []
        self.notes = []
        self.now = 10
        self.at_home = False
        self.fail_ipc = False
        self.modal = False
        self.order = RunningOrder([app])
        self.launcher = Launcher(ipc_request=self.ipc, clock=lambda: self.now, sleep=self.fail_sleep)
        self.launcher.keyboard = lambda visible: None
        self.child = Child(self)
        if owned:
            self.launcher.children.append(self.child)
            self.launcher.owned[owner or app] = [self.child]

    def fail_sleep(self, seconds):
        raise AssertionError(f'launcher worker slept for {seconds}')

    def ipc(self, kind, value):
        if kind == GET_TREE:
            if self.fail_ipc:
                raise OSError('fixture IPC error')
            app_tree = tree(*self.windows)
            if self.at_home:
                app_tree['nodes'].append(dict(type='workspace', name='дім', focused=True))
            return app_tree
        self.commands.append(value)
        if value == '[con_id=31] kill':
            if self.mode == 'reject':
                return [{'success': False}]
            if self.mode == 'graceful':
                self.windows.pop(0)
        elif value == 'workspace --no-auto-back-and-forth "дім"':
            self.at_home = True
            for node in self.windows:
                node['focused'] = False
        elif value.endswith('] focus'):
            if self.mode == 'focus-error':
                return [{'success': False}]
            self.at_home = False
            for node in self.windows:
                node['focused'] = value == f"[con_id={node['id']}] focus"
        return [{'success': True}]

    def start(self, programs=None, process_ok=lambda pid: True):
        action = PREFIX + '31:4567:10000000000'
        if programs is None:
            programs = {self.app: {'command': [self.app]}}
        return close_focused(self.launcher, programs, action, lambda: self.modal,
                             lambda *note: self.notes.append(note), process_ok)

    def advance(self, now):
        self.now = now
        return self.launcher.observe(self.order)


class CloseTests(unittest.TestCase):
    def test_graceful_refresh_and_home_event_is_paired_even_when_processed_later(self):
        f = CloseFixture('graceful')
        self.assertTrue(f.start())
        self.assertEqual(f.commands, ['[con_id=31] kill', 'workspace --no-auto-back-and-forth "дім"'])
        self.assertEqual(f.launcher.observation_interval(), 200)
        self.assertFalse(f.notes)
        f.advance(14)
        self.assertFalse(f.launcher.workspace_focus_changed('дім', 10.1))
        self.assertEqual(f.notes, [('Програму закрито', '')])
        self.assertEqual(f.child.signals, [])
        self.assertEqual(f.launcher.snapshot['windows']['qterminal'], [])
        self.assertEqual(f.launcher.observation_interval(), 2000)

    def test_chrome_one_window_and_notification_use_the_owned_process(self):
        notice = dict(window(32, app='some-notification', focused=False), window_type='notification')
        f = CloseFixture('term', app='google-chrome', extra=[notice])
        self.assertTrue(f.start())
        self.assertEqual(f.now, 10)
        self.assertEqual(f.child.signals, [])
        self.assertEqual(f.advance(11.9), ['google-chrome'])
        self.assertEqual(f.child.signals, [])
        f.advance(12)
        self.assertEqual(f.child.signals, ['TERM'])
        f.advance(12.2)
        self.assertEqual(f.notes, [('Програму закрито примусово', '')])

    def test_chrome_same_app_windows_with_different_launch_key_and_modal_after_home(self):
        extra = window(32, app='google-chrome', focused=False)
        f = CloseFixture(app='google-chrome', owner='chrome-A', extra=[extra])
        self.assertTrue(f.start())
        self.assertFalse(f.start())
        f.modal = True
        f.launcher.power_menu_active = True
        f.advance(12)
        self.assertEqual(f.child.signals, ['TERM'])
        f.windows.pop(0)  # Main window closes; the popup still needs escalation.
        f.advance(12.5)
        self.assertFalse(f.notes)
        self.assertEqual(f.child.signals, ['TERM'])
        f.advance(13)
        self.assertEqual(f.child.signals, ['TERM', 'KILL'])
        f.advance(13.2)
        self.assertEqual(f.notes, [('Програму закрито примусово', 'Закрито всі вікна цього процесу.')])
        self.assertFalse(f.launcher.back_closes)

    def test_foreign_or_mixed_app_pid_marks_dock_without_automatic_signals(self):
        cases = ((False, []), (True, [window(32, app='chrome-B', focused=False)]),
                 (True, [window(32, app=None, focused=False)]))
        for owned, extra in cases:
            with self.subTest(owned=owned, extra=extra):
                f = CloseFixture(app='google-chrome', owned=owned, extra=extra)
                self.assertTrue(f.start())
                f.advance(12)
                self.assertEqual(f.notes[0][0], 'Запит закриття надіслано')
                self.assertEqual(f.child.signals, [])
                self.assertEqual(f.launcher.snapshot['states']['google-chrome'], 'closing')
                f.advance(15)
                self.assertEqual(f.launcher.snapshot['states']['google-chrome'], 'force')

    def test_other_app_opens_after_term_so_kill_is_skipped(self):
        f = CloseFixture()
        self.assertTrue(f.start())
        f.advance(12)
        f.windows.append(window(32, app='another-app', focused=False))
        f.advance(13)
        self.assertEqual(f.child.signals, ['TERM'])
        self.assertEqual(f.notes[0][0], 'Завершення не підтверджено')

    def test_protected_unknown_modal_or_changed_focus_or_pid(self):
        f = CloseFixture()
        self.assertFalse(f.start(programs={}))
        self.assertFalse(f.start(programs={'qterminal': {'command': ['python3']}}))
        self.assertFalse(f.start(process_ok=lambda pid: False))
        f.modal = True
        self.assertFalse(f.start())
        f.modal = False
        f.launcher.power_menu_active = True
        self.assertFalse(f.start())
        f.launcher.power_menu_active = False
        f.windows[0]['id'] = 32
        self.assertFalse(f.start())
        f.windows[0].update(id=31, pid=4568)
        self.assertFalse(f.start())
        self.assertEqual(f.commands, [])

    def test_refused_command_and_tree_failure(self):
        f = CloseFixture('reject')
        self.assertFalse(f.start())
        self.assertEqual(f.notes[0][0], 'Помилка закриття')
        self.assertFalse(f.at_home)
        f = CloseFixture()
        self.assertTrue(f.start())
        f.fail_ipc = True
        self.assertIsNone(f.advance(12))
        self.assertEqual(f.notes[0][0], 'Запит закриття надіслано')
        self.assertEqual(f.child.signals, [])

    def test_ipc_failure_before_each_deadline_allows_next_snapshot(self):
        f = CloseFixture()
        self.assertTrue(f.start())
        for before, deadline, signals in ((11.9, 12, ['TERM']),
                                          (12.9, 13, ['TERM', 'KILL']),
                                          (13.9, 14, ['TERM', 'KILL'])):
            f.fail_ipc = True
            self.assertIsNone(f.advance(before))
            self.assertIn(f.child.pid, f.launcher.back_closes)
            self.assertEqual(f.launcher.observation_interval(), 200)
            self.assertFalse(f.notes)
            f.fail_ipc = False
            f.advance(deadline)
            self.assertEqual(f.child.signals, signals)
        self.assertEqual(f.notes, [('Програму закрито примусово', '')])
        self.assertFalse(f.launcher.back_closes)

    def test_successful_focus_cancels_only_its_app_before_first_signal(self):
        app = {'app_id': 'qterminal'}
        for action, args in (('focus_existing', (app,)), ('focus_window', (app, '31')),
                             ('begin_launch', (app,))):
            with self.subTest(action=action):
                other = window(32, pid=4568, app='another-app', focused=False)
                f = CloseFixture(extra=[other])
                self.assertTrue(f.start())
                self.assertTrue(f.launcher.focus_window({'app_id': 'another-app'}, '32'))
                self.assertIn(f.child.pid, f.launcher.back_closes)
                f.now = 11
                self.assertTrue(getattr(f.launcher, action)(*args))
                self.assertFalse(f.launcher.back_closes)
                f.advance(12)
                self.assertEqual(f.child.signals, [])
                self.assertFalse(f.notes)

    def test_focus_failure_does_not_cancel_and_focus_after_term_keeps_escalation(self):
        app = {'app_id': 'qterminal'}
        f = CloseFixture('focus-error')
        self.assertTrue(f.start())
        self.assertFalse(f.launcher.focus_window(app, '31'))
        f.advance(12)
        self.assertEqual(f.child.signals, ['TERM'])
        f.mode = 'kill'
        self.assertTrue(f.launcher.focus_existing(app))
        self.assertIn(f.child.pid, f.launcher.back_closes)
        f.advance(13)
        self.assertEqual(f.child.signals, ['TERM', 'KILL'])

    def test_timeout_after_kill_with_window_still_open(self):
        f = CloseFixture('linger')
        self.assertTrue(f.start())
        for now in (12, 13, 13.9):
            f.advance(now)
        self.assertEqual(f.child.signals, ['TERM', 'KILL'])
        self.assertFalse(f.notes)
        f.advance(14)
        self.assertEqual(f.notes, [('Завершення не підтверджено',
                                   'Після SIGKILL не вдалося підтвердити закриття вікон.')])
        self.assertFalse(f.launcher.back_closes)

    def test_oserror_sending_term_or_kill_falls_back_to_dock(self):
        for method, deadline in (('terminate', 12), ('kill', 13)):
            with self.subTest(method=method):
                f = CloseFixture()
                self.assertTrue(f.start())
                with patch.object(f.child, method, side_effect=OSError) as signal_process:
                    f.advance(12)
                    if deadline == 13:
                        f.advance(13)
                    f.advance(14)
                    signal_process.assert_called_once_with()
                self.assertEqual(f.notes, [('Помилка завершення', 'Не вдалося надіслати сигнал процесу.')])
                self.assertEqual(f.launcher.closing, {'qterminal': 10})
                self.assertFalse(f.launcher.back_closes)

    def test_revalidate_process_before_escalation(self):
        f = CloseFixture()
        self.assertTrue(f.start(process_ok=lambda pid: f.now < 12))
        f.advance(12)
        self.assertEqual(f.notes[0][0], 'Запит закриття надіслано')
        self.assertEqual(f.child.signals, [])
