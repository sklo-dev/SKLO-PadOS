# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the Back helper and its supervisor over a local sway IPC fixture."""
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from back_button import PRESS, REBIND, RELEASE, decode
from osk_block import OskBlock
from sway_ipc import BINDING_EVENT, GET_TREE, RUN_COMMAND, SEND_TICK, SUBSCRIBE, TICK_EVENT, WINDOW_EVENT
from test_back_button import tree, window
from test_buttons import BIN, receive, send


BINDINGS = ("bindcode --no-warn --no-repeat 166 " + PRESS,
            "bindcode --no-warn --release 166 " + RELEASE)
UNBINDINGS = ("unbindcode 166", "unbindcode --release 166")


@unittest.skipIf(os.getuid() == 0, 'Back helper is disabled for root')
class BackServiceTests(unittest.TestCase):
    def setUp(self):
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.runtime = Path(runtime)
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=runtime, XDG_CONFIG_HOME=runtime,
                                     SWAYSOCK=f'{runtime}/sway.sock', PATH=runtime))
        self.listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        self.listener.bind(os.environ['SWAYSOCK'])
        self.listener.listen()
        self.listener.settimeout(4)
        self.stub('swaymsg', 'printf "%s\\n" "$*" >> sway-calls\n')
        self.stub('python3', f'printf "%s\\n" "$*" >> starts\nexec "{sys.executable}" "$@"\n')

    def stub(self, name, body):
        script = self.runtime / name
        script.write_text('#!/bin/sh\n' + body)
        script.chmod(0o700)

    def connection(self):
        conn, _ = self.listener.accept()
        conn.settimeout(4)
        return conn

    def expect(self, kind, value, reply):
        with self.connection() as conn:
            self.assertEqual(receive(conn), (kind, value))
            send(conn, kind, reply)

    def expect_bindings(self, commands):
        for value in commands:
            self.expect(RUN_COMMAND, value, [{'success': True}])

    def start_helper(self):
        self.stub('wtype', 'printf "%s\\n" "$*" >> keys\n')
        child = subprocess.Popen([sys.executable, '-B', BIN / 'back-button.py'], cwd=self.runtime,
                                 stderr=subprocess.PIPE)

        def finish():
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=4)

        self.addCleanup(finish)
        return child

    def subscribe(self, conn):
        self.assertEqual(receive(conn), (SUBSCRIBE, '["binding","workspace","window","tick"]'))
        send(conn, SUBSCRIBE, {'success': True})
        self.expect_bindings(BINDINGS)

    def press(self, conn, focus):
        send(conn, BINDING_EVENT, {'change': 'run', 'binding': {'command': PRESS}})
        self.expect(GET_TREE, '', focus)

    def release(self, conn, focus):
        send(conn, BINDING_EVENT, {'change': 'run', 'binding': {'command': RELEASE}})
        self.expect(GET_TREE, '', focus)

    def run_service(self):
        subprocess.run([BIN / 'back-button-service.sh'], cwd=self.runtime, timeout=4, check=True)

    def test_bind_shortcuts_rebind_and_term_cleanup_with_lock_contention(self):
        child = self.start_helper()
        chrome = tree(window(app='google-chrome'))
        terminal = tree(window())
        with self.connection() as conn:
            self.subscribe(conn)
            self.run_service()
            self.assertEqual((self.runtime / 'starts').read_text().splitlines(),
                             [f"-B {BIN / 'back-button.py'}"])
            self.assertEqual((self.runtime / 'sway-calls').read_text().splitlines(), ['-q -t get_version'])

            self.press(conn, chrome)
            send(conn, WINDOW_EVENT, {'change': 'close', 'container': window(99, focused=False)})
            self.release(conn, chrome)

            path = self.runtime / 'sklo-shell' / 'back-button.json'
            path.parent.mkdir()
            path.write_text('{"google-chrome": "Alt+Left"}', encoding='utf-8')
            send(conn, TICK_EVENT, {'first': False, 'payload': REBIND})
            self.expect_bindings(BINDINGS)
            self.press(conn, chrome)
            self.release(conn, chrome)

            block = OskBlock()
            self.addCleanup(block.set, False)
            send(conn, BINDING_EVENT, {'change': 'run', 'binding': {'command': PRESS}})
            with self.connection() as client:
                self.assertEqual(receive(client), (GET_TREE, ''))
                block.set(True)
                send(client, GET_TREE, chrome)
            send(conn, BINDING_EVENT, {'change': 'run', 'binding': {'command': RELEASE}})
            with self.connection() as client:
                self.assertEqual(receive(client), (GET_TREE, ''))
                block.set(False)
                send(client, GET_TREE, chrome)

            self.press(conn, terminal)
            self.release(conn, terminal)
            self.press(conn, terminal)
            # The next press request confirms the preceding wtype call completed.
            self.assertEqual((self.runtime / 'keys').read_text().splitlines(), [
                '-k XF86Back', '-M alt -k Left -m alt', '-M alt -k Left -m alt', '-k XF86Back',
            ])
            child.send_signal(signal.SIGTERM)
            self.expect_bindings(UNBINDINGS)
            self.assertEqual(child.wait(timeout=4), 0)

    def test_long_ignores_background_events_and_signals_cleanly_unbind(self):
        for signum in (signal.SIGHUP, signal.SIGINT):
            with self.subTest(signum=signum):
                previous = signal.pthread_sigmask(signal.SIG_BLOCK, {signum})
                try:
                    child = self.start_helper()
                finally:
                    signal.pthread_sigmask(signal.SIG_SETMASK, previous)
                with self.connection() as conn:
                    self.subscribe(conn)
                    if signum == signal.SIGHUP:
                        focus = tree(window())
                        self.press(conn, focus)
                        send(conn, WINDOW_EVENT, {'change': 'move', 'container': window(99, focused=False)})
                        send(conn, WINDOW_EVENT, {'change': 'focus',
                                                  'container': dict(window(98), window_type='notification')})
                        time.sleep(1.65)
                        self.release(conn, focus)
                        with self.connection() as tick:
                            kind, action = receive(tick)
                            self.assertEqual(kind, SEND_TICK)
                            self.assertEqual(decode(action, time.monotonic()), (31, 4567))
                            send(tick, SEND_TICK, {'success': True})
                        self.assertFalse((self.runtime / 'keys').exists())
                    child.send_signal(signum)
                    self.expect_bindings(UNBINDINGS)
                    self.assertEqual(child.wait(timeout=4), 0)

    def test_service_exits_without_wtype_and_retries_only_after_failure(self):
        self.run_service()
        self.assertFalse((self.runtime / 'sway-calls').exists())
        self.assertFalse((self.runtime / 'starts').exists())

        self.stub('wtype', 'exit 0\n')
        self.stub('sleep', 'printf "%s\\n" "$*" >> pauses\n')
        self.stub('python3', 'if [ ! -e first ]; then : > first; exit 1; fi\nexit 0\n')
        self.run_service()
        self.assertEqual((self.runtime / 'pauses').read_text().splitlines(), ['1'])
        self.assertEqual((self.runtime / 'sway-calls').read_text().splitlines(), ['-q -t get_version'] * 2)
