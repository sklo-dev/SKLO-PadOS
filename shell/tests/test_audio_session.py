# SPDX-License-Identifier: GPL-2.0-or-later
"""Audio supervision with fake children, a clock and local event descriptors."""
from contextlib import redirect_stderr
import importlib.util
import io
import json
import os
from pathlib import Path
import selectors
import signal
import socket
import stat
import struct
import tempfile
import unittest
from unittest.mock import Mock, patch

from audio_backend import AudioError, CONTROL, SPEAKER, command, read_state, unavailable

SCRIPT = Path(__file__).resolve().parents[1] / 'bin/audio-session.py'
spec = importlib.util.spec_from_file_location('audio_session', SCRIPT)
audio_session = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audio_session)


class Clock:
    def __init__(self):
        self.now = 10

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class Child:
    def __init__(self, stdout=None):
        self.code = None
        self.stdout = stdout
        self.waited = False

    def poll(self):
        return self.code

    def terminate(self):
        self.code = -signal.SIGTERM

    def wait(self, *, timeout=None):
        self.waited = True
        return self.code


def state(volume=8, **kwargs):
    audio = dict(unavailable(''), volume=volume, active=SPEAKER,
                 outputs=[dict(name=SPEAKER, label='Динаміки', kind='speaker')])
    return {**audio, **kwargs}


class SessionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.clock = Clock()
        self.session = audio_session.Session(self.root, clock=self.clock, sleep=self.clock.advance,
                                             key_path=self.root/'sklo-audio-keys/events.json')
        self.session.controller = Mock()
        self.session.controller.sample.return_value = state()

    def test_sway_starts_after_audio_and_private_socket_and_exit_code_is_mapped(self):
        session = self.session
        children = {}
        order = []
        timeouts = []
        real_selector = selectors.DefaultSelector
        monitor_read, monitor_write = os.pipe()
        self.addCleanup(os.close, monitor_write)
        controller = session.controller
        controller.run.side_effect = lambda *args, **kwargs: order.append(args[0])

        class Selector(real_selector):
            def select(self, timeout=None):
                timeouts.append(timeout)
                children['sway'].code = -signal.SIGSEGV
                signal.raise_signal(signal.SIGCHLD)
                return super().select(0)

        def launch(args, **kwargs):
            name = Path(args[0]).name
            order.append(name)
            if name == 'sway':
                self.assertEqual(args, ['/test/sway', '--example'])
                info = (self.root/CONTROL).stat()
                self.assertTrue(stat.S_ISSOCK(info.st_mode))
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            if name == 'pw-dump':
                self.assertEqual(args[1:], ['--monitor', '--no-colors'])
                self.assertNotIn('stderr', kwargs)
            child = Child(os.fdopen(monitor_read, 'rb') if name == 'pw-dump' else None)
            children[name] = child
            return child

        session.popen = launch
        (self.root/'pulse').mkdir()
        with (socket.socket(socket.AF_UNIX) as pulse, patch.object(audio_session.selectors, 'DefaultSelector', Selector),
              redirect_stderr(io.StringIO()) as log):
            pulse.bind(str(self.root/'pulse/native'))
            self.assertEqual(session.run(['/test/sway', '--example']), 139)
        self.assertIn('sway: signal 11', log.getvalue())
        self.assertEqual(order, ['pipewire', 'pw-cli', 'wireplumber', 'pipewire-pulse', 'sway', 'pw-dump'])
        self.assertEqual(timeouts, [60])
        controller.sample.assert_called_once()
        self.assertTrue(all(child.waited for child in children.values()))
        self.assertFalse((self.root/CONTROL).exists())
        self.assertFalse((self.root/'audio.json').exists())

    def test_057_clean_unexpected_sway_exit_is_propagated_to_service(self):
        # The unit now has Restart=always: even a clean compositor exit
        # after retain-splash must not leave the display without a shell.
        child = Child()
        child.code = 0
        with (patch.object(self.session, 'start_audio'),
              patch.object(self.session, 'wait_for_desktop_audio'),
              patch.object(self.session, 'popen', return_value=child),
              redirect_stderr(io.StringIO())):
            self.assertEqual(self.session.run(['/test/sway']), 0)
        self.assertTrue(child.waited)

    def test_signal_wakeup_pipe_restores_handlers(self):
        session = self.session
        before = {sig: signal.getsignal(sig) for sig in (signal.SIGCHLD, signal.SIGTERM)}
        with session.signal_wakeup() as wakeup, selectors.DefaultSelector() as selector:
            selector.register(wakeup, selectors.EVENT_READ)
            signal.raise_signal(signal.SIGCHLD)
            self.assertTrue(selector.select(.1))
            self.assertEqual(os.read(wakeup, 10), bytes([signal.SIGCHLD]))
            self.assertIsNone(session.stop_signal)
            signal.raise_signal(signal.SIGTERM)
            self.assertTrue(selector.select(.1))
            self.assertEqual(os.read(wakeup, 10), bytes([signal.SIGTERM]))
            self.assertEqual(session.stop_signal, signal.SIGTERM)
            audio_session.drain_wakeup(wakeup)
            signal.raise_signal(signal.SIGCHLD)
            audio_session.drain_wakeup(wakeup)
            self.assertFalse(selector.select(0))
        self.assertEqual({sig: signal.getsignal(sig) for sig in before}, before)

    def test_sigterm_stops_without_starting_sway(self):
        session = self.session
        with patch.object(session, 'start_audio', side_effect=lambda: signal.raise_signal(signal.SIGTERM)):
            session.popen = Mock()
            self.assertEqual(session.run(['/test/sway']), 143)
            session.popen.assert_not_called()

    def test_restarts_whole_stack_with_backoff_and_resets_after_stability(self):
        session = self.session
        session.popen = Mock(side_effect=lambda *a, **k: Child())
        session.controller.sample.return_value = state()
        with (patch.object(audio_session, 'AudioController', return_value=session.controller),
              patch.object(session, 'start_monitor'), redirect_stderr(io.StringIO()) as log):
            session.tick()
            for delay in (3, 6, 12, 30, 30):
                failed = session.children.copy()
                failed['wireplumber'].code = 1
                session.tick()
                self.assertFalse(session.children)
                self.assertTrue(all(child.waited for child in failed.values()))
                self.assertEqual(session.timeout(), delay)
                self.clock.advance(delay - 1)
                session.tick()
                self.assertFalse(session.children)
                self.clock.advance(1)
                session.tick()
                self.assertEqual(set(session.children), set(audio_session.AUDIO))
            self.clock.advance(60)
            session.children['pipewire-pulse'].code = -signal.SIGABRT
            session.tick()
            self.assertEqual(session.timeout(), 3)
        self.assertIn('wireplumber: exit 1', log.getvalue())
        self.assertIn('pipewire-pulse: signal 6', log.getvalue())

    def test_credential_checks_and_ui_provenance(self):
        session = self.session
        session.children = {name: Child() for name in audio_session.AUDIO}
        sock = Mock()
        uid = os.getuid()
        payload = json.dumps(command('volume', 11)).encode()

        def datagram(cred_uid, flags=0):
            creds = [(socket.SOL_SOCKET, socket.SCM_CREDENTIALS, struct.pack('3i', 1, cred_uid, 0))]
            return payload, creds, flags, None

        for packet in (datagram(uid+1), datagram(uid, socket.MSG_CTRUNC),
                       datagram(uid, socket.MSG_TRUNC), (payload, [], 0, None)):
            sock.recvmsg.return_value = packet
            session.receive(sock)
        session.controller.apply.assert_not_called()
        with session.control_socket() as real_sock:
            self.assertEqual(real_sock.getsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED), 1)
        sock.recvmsg.return_value = datagram(uid)
        session.controller.apply.return_value = None
        session.controller.sample.return_value = state(11)
        session.publish_error('Стара помилка')
        session.receive(sock)
        session.controller.apply.assert_called_once_with(command('volume', 11))
        self.assertEqual(read_state(self.root), state(11, ui=True))
        self.assertEqual(session.error_until, audio_session.NEVER)
        session.sample()
        self.assertEqual(read_state(self.root), state(11, ui=True))
        session.controller.sample.return_value = state(12)
        session.sample()
        self.assertEqual(read_state(self.root), state(12))

    def test_request_error_survives_follow_up_samples(self):
        session = self.session
        session.children = {name: Child() for name in audio_session.AUDIO}
        session.monitor = Child()
        session.publish_error(AudioError('Помилка запиту'))
        session.sample()
        self.clock.advance(2.99)
        session.tick()
        self.assertEqual(read_state(self.root)['error'], 'Помилка запиту')
        self.clock.advance(.02)
        session.tick()
        self.assertEqual(read_state(self.root)['error'], '')

    def test_lock_excludes_second_supervisor_and_argv_passthrough(self):
        uid = os.getuid()
        cases = [(['audio-session.py'], list(audio_session.SWAY)),
                 (['audio-session.py', 'sway', '-d'], ['sway', '-d'])]
        with (patch.object(audio_session, 'RUNTIME', self.root),
              patch.dict(os.environ, XDG_RUNTIME_DIR=str(self.root), DBUS_SESSION_BUS_ADDRESS='fake'),
              patch.object(audio_session, 'Session') as session_factory):
            def run(args):
                self.assertEqual(args, expected)
                with self.assertRaises(BlockingIOError):
                    audio_session.main()
                return 0

            session_factory.return_value.run.side_effect = run
            for argv, expected in cases:
                with patch.object(audio_session.sys, 'argv', argv):
                    self.assertEqual(audio_session.main(), 0)
            lock = self.root/'audio.lock'
            self.assertEqual(lock.stat().st_uid, uid)
            self.assertEqual(stat.S_IMODE(lock.stat().st_mode), 0o600)

    def test_inotify_late_directory_and_atomic_batch(self):
        session = self.session
        session.children = {name: Child() for name in audio_session.AUDIO}
        first = [command('up')]
        queued = [command('down'), command('down')]
        with audio_session.KeyWatch(session.key_path) as watch, selectors.DefaultSelector() as selector:
            selector.register(watch.fd, selectors.EVENT_READ)
            session.key_path.parent.mkdir()
            self.assertTrue(selector.select(.1))
            session.ready_keys(watch)
            self.assertIsNotNone(watch.directory_watch)
            tmp = session.key_path.with_name('.keys-tmp')
            tmp.write_bytes(b'[]')
            self.assertFalse(watch.read())  # a write to the temporary name
            tmp.replace(session.key_path)
            self.assertTrue(selector.select(.1))

            def apply_keys(events):
                if events == first:
                    session.key_path.write_bytes(b'[]')
                    session.key_path.write_bytes(b'[]')

            session.controller.apply_keys.side_effect = apply_keys
            with patch.object(audio_session, 'read_keys', side_effect=[(17, first), (19, queued)]) as read:
                session.ready_keys(watch)
                session.controller.apply_keys.assert_called_once_with(first)
                self.assertEqual(session.key_cursor, 17)
                self.assertTrue(selector.select(.1))
                session.ready_keys(watch)
                read.assert_called_with(17, unittest.mock.ANY, session.key_path)
            self.assertEqual(session.controller.apply_keys.call_args_list,
                             [unittest.mock.call(first), unittest.mock.call(queued)])
            self.assertEqual(session.key_cursor, 19)
            session.key_path.parent.rename(self.root/'old-keys')
            session.key_path.parent.mkdir()
            session.key_path.write_bytes(b'[]')
            self.assertTrue(selector.select(.1))
            self.assertTrue(watch.read())

    def test_inotify_overflow_ignored_and_unavailable_directory(self):
        path = self.session.key_path
        path.parent.mkdir()
        with audio_session.KeyWatch(path) as watch:
            overflow = watch.EVENT.pack(-1, watch.OVERFLOW, 0, 0)
            with patch.object(os, 'read', return_value=overflow):
                self.assertTrue(watch.read())
            self.assertIsNotNone(watch.directory_watch)

            old_watch = watch.directory_watch
            path.parent.rmdir()
            ignored = watch.EVENT.pack(old_watch, watch.IGNORED, 0, 0)
            with (patch.object(os, 'read', return_value=ignored),
                  redirect_stderr(io.StringIO()) as log):
                self.assertTrue(watch.read())
            self.assertIsNone(watch.directory_watch)
            self.assertIn('warning: cannot watch audio keys', log.getvalue())

            with (patch.object(watch, 'add', side_effect=PermissionError('permission denied')),
                  redirect_stderr(io.StringIO()) as log):
                watch.watch_directory()
            self.assertIsNone(watch.directory_watch)
            self.assertIn('permission denied', log.getvalue())
            path.parent.mkdir()
            self.assertTrue(watch.read())
            self.assertIsNotNone(watch.directory_watch)

    def test_monitor_ignores_cli_clients_and_debounces_relevant_pipe_updates(self):
        session = self.session
        read_fd, write_fd = os.pipe2(os.O_NONBLOCK)
        self.addCleanup(os.close, write_fd)
        with os.fdopen(read_fd, 'rb') as stream:
            session.monitor = Child(stream)
            session.events = audio_session.MonitorEvents()
            client = b'[{"id":7,"type":"PipeWire:Interface:Client"}]'
            sink = b'[{"id":42,"type":"PipeWire:Interface:Node","info":{"props":{"media.class":"Audio/Sink"}}}]'
            os.write(write_fd, client + b'\n[{"id":7}]\n' + sink[:40])
            session.read_monitor()
            self.assertEqual(session.sample_due, audio_session.NEVER)
            os.write(write_fd, sink[40:])
            session.read_monitor()
            deadline = session.sample_due
            self.assertAlmostEqual(deadline - self.clock(), .125)
            self.clock.advance(.04)
            os.write(write_fd, b'[{"id":42,"info":null}]\n')
            session.read_monitor()
            self.assertEqual(session.sample_due, deadline)
            self.assertTrue(session.events.feed(
                b'[{"id":20,"type":"PipeWire:Interface:Metadata","props":{"metadata.name":"default"}}]'))
            for _ in range(2):
                self.assertTrue(session.events.feed(b'[{"id":20,"metadata":[]}]'))

    def test_monitor_failures_reap_and_retry_independently_of_audio(self):
        session = self.session
        audio = {name: Child() for name in audio_session.AUDIO}
        session.children = audio.copy()
        session.sample()

        with selectors.DefaultSelector() as selector, redirect_stderr(io.StringIO()) as log:
            session.selector = selector
            for failure, delay, diagnostic, exit_status in (
                    ('eof', 3, 'end of output', 'exit 9'),
                    ('prefix', 6, 'invalid PipeWire monitor update', 'signal 15'),
                    ('oversized', 12, 'oversized PipeWire monitor update', 'signal 15'),
                    ('exit', 30, 'process ended', 'exit 7'),
                    ('stable exit', 3, 'process ended', 'exit 7')):
                with self.subTest(failure=failure):
                    read_fd, write_fd = os.pipe()
                    with os.fdopen(read_fd, 'rb') as stream, os.fdopen(write_fd, 'wb') as writer:
                        monitor = Child(stream)
                        session.popen = Mock(return_value=monitor)
                        session.tick()
                        self.assertIs(session.monitor, monitor)
                        if failure == 'eof':
                            writer.close()

                            def finish(*, timeout=None):
                                monitor.code = 9
                                monitor.waited = True
                                return monitor.code

                            monitor.wait = finish
                            session.read_monitor()
                        elif failure == 'prefix':
                            writer.write(b'[]\nnot JSON')
                            writer.flush()
                            session.read_monitor()
                        elif failure == 'oversized':
                            session.events.pending = '[' + ' ' * (4 * 1024 * 1024 - 1)
                            writer.write(b'1')
                            writer.flush()
                            session.read_monitor()
                        else:
                            if failure == 'stable exit':
                                self.clock.advance(60)
                            monitor.code = 7
                            session.tick()
                        self.assertIsNone(session.monitor)
                        self.assertTrue(monitor.waited)
                        self.assertTrue(stream.closed)
                        self.assertFalse(selector.get_map())
                        self.assertEqual(session.children, audio)
                        self.assertEqual(session.monitor_retry.retry_at - self.clock(), delay)
                        self.assertIn(diagnostic, log.getvalue())
                        self.assertIn(f'pw-dump monitor: {exit_status}', log.getvalue())
                        log.truncate(0)
                        log.seek(0)
                        self.clock.advance(delay - 1)
                        session.tick()
                        session.popen.assert_called_once()
                        self.clock.advance(1)

    def test_alarm_lock_suppresses_volume_key_batch(self):
        from alarm_ring import key_fd
        import fcntl
        fd=key_fd(self.root,create=True)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            with patch.object(audio_session,"read_keys",return_value=(42,[{"op":"up"}])), patch.object(self.session,"audio_running",return_value=True):
                self.session.keys()
            self.session.controller.apply_keys.assert_not_called()
            self.assertEqual(self.session.key_cursor,42)
        finally:
            os.close(fd)

