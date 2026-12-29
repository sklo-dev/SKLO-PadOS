# SPDX-License-Identifier: GPL-2.0-or-later
"""Hardware shortcut helpers with fake sway and D-Bus calls."""
import importlib.util
import json
import os
from pathlib import Path
import select
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from osk_block import OskBlock
from runtime_lock import acquire_lock, session_path
from sway_ipc import BINDING_EVENT, HOME_TICK, RUN_COMMAND, SEND_TICK, SUBSCRIBE, SWITCHER_TICK, DOCK_TICK


BIN = Path(__file__).resolve().parents[1] / "bin"
spec = importlib.util.spec_from_file_location("home_button", BIN / "home-button.py")
home = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home)
HEADER = struct.Struct("<6sII")


def send(conn, kind, value):
    payload = json.dumps(value).encode()
    conn.sendall(HEADER.pack(b"i3-ipc", len(payload), kind) + payload)


def receive(conn):
    with conn.makefile("rb") as stream:
        magic, size, kind = HEADER.unpack(stream.read(HEADER.size))
        if magic != b"i3-ipc":
            raise ValueError("invalid test IPC header")
        return kind, stream.read(size).decode()


class HomeTimingTests(unittest.TestCase):
    def test_short_release_and_boundary(self):
        button = home.HomeButton()
        self.assertIsNone(button.binding(home.PRESS, 1))
        self.assertEqual(button.binding(home.RELEASE, 1.499), HOME_TICK)
        self.assertIsNone(button.due(3))
        self.assertIsNone(button.binding(home.PRESS, 4))
        self.assertEqual(button.binding(home.RELEASE, 4.5), DOCK_TICK)
        self.assertIsNone(button.due(5))

    def test_orphan_release_does_not_invert_the_next_press(self):
        button = home.HomeButton()
        self.assertEqual(button.binding(home.RELEASE, 1), HOME_TICK)
        self.assertIsNone(button.wait_time(1))
        self.assertIsNone(button.binding(home.PRESS, 1.01))
        self.assertEqual(button.binding(home.RELEASE, 1.02), HOME_TICK)
        self.assertIsNone(button.due(2))

    def test_repeat_replaces_old_timer_and_hold_fires_only_once(self):
        button = home.HomeButton()
        self.assertIsNone(button.binding(home.PRESS, 1))
        self.assertIsNone(button.binding(home.PRESS, 1.25))
        self.assertIsNone(button.due(1.5))
        self.assertEqual(button.binding("unrelated binding", 1.75), DOCK_TICK)
        self.assertIsNone(button.due(2))
        self.assertIsNone(button.binding(home.RELEASE, 2))

    def test_double_is_immediate_home_then_switcher(self):
        b = home.HomeButton()
        self.assertIsNone(b.binding(home.PRESS, 1))
        self.assertEqual(b.binding(home.RELEASE, 1.1), HOME_TICK)
        self.assertIsNone(b.binding(home.PRESS, 1.2))
        self.assertEqual(b.binding(home.RELEASE, 1.3), SWITCHER_TICK)
        self.assertIsNone(b.binding(home.PRESS, 1.4))
        self.assertEqual(b.binding(home.RELEASE, 1.5), HOME_TICK)

    def test_double_boundary_and_late_release(self):
        for end, expected in ((1.35, SWITCHER_TICK), (1.351, HOME_TICK)):
            with self.subTest(end=end):
                b = home.HomeButton()
                b.binding(home.PRESS, .9)
                self.assertEqual(b.binding(home.RELEASE, 1), HOME_TICK)
                b.binding(home.PRESS, 1.1)
                self.assertEqual(b.binding(home.RELEASE, end), expected)

    def test_second_hold_clears_double_and_missing_release(self):
        b = home.HomeButton()
        b.binding(home.PRESS, 1)
        self.assertEqual(b.binding(home.RELEASE, 1.1), HOME_TICK)
        b.binding(home.PRESS, 1.2)
        self.assertEqual(b.due(1.7), DOCK_TICK)
        b.binding(home.PRESS, 1.8)  # missed hold release
        self.assertEqual(b.binding(home.RELEASE, 1.9), HOME_TICK)
        b.binding(home.PRESS, 2)
        b.binding(home.PRESS, 2.1)  # missed short release
        self.assertEqual(b.binding(home.RELEASE, 2.2), HOME_TICK)
        self.assertIsNone(b.due(3))

    def test_sway_bindings_match_subscriber(self):
        config = (BIN.parent / "config/sway.conf").read_text().splitlines()
        self.assertIn(f"bindsym --no-repeat Super_L {home.PRESS}", config)
        self.assertIn(f"bindsym --release Super_L {home.RELEASE}", config)
        # KEY_MENU (139) of the panel button is XF86MenuKB, not Menu.
        self.assertIn("bindsym --no-repeat XF86MenuKB exec /opt/sklo-shell/shell/bin/osk-toggle.sh", config)


class ButtonTests(unittest.TestCase):
    def setUp(self):
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=runtime,
                                     SWAYSOCK=f"{runtime}/sway.sock",
                                     PATH=f"{runtime}:{os.environ['PATH']}"))
        self.runtime = Path(runtime)

    def start_child(self, *args, **kwargs):
        child = subprocess.Popen([sys.executable, "-B", *args], **kwargs)

        def finish():
            if child.poll() is None:
                child.kill()
            child.communicate(timeout=3)

        self.addCleanup(finish)
        return child

    def stub_swaymsg(self):
        script = self.runtime / "swaymsg"
        script.write_text("#!/bin/sh\nprintf '%s\\n' \"$*\" >> sway-calls\n")
        script.chmod(0o700)
        return self.runtime / "sway-calls"

    def fallback(self, **env):
        subprocess.run([BIN / "home-button-fallback.sh"], env=dict(os.environ, **env),
                       cwd=self.runtime, check=True, timeout=3)

    def test_subscriber_dispatches_short_and_long_and_fallback_survives_sigkill(self):
        calls = self.stub_swaymsg()
        listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        listener.bind(os.environ["SWAYSOCK"])
        listener.listen()
        listener.settimeout(3)
        child = self.start_child(str(BIN / "home-button.py"), stderr=subprocess.PIPE)

        conn, _ = listener.accept()
        with conn:
            conn.settimeout(3)
            self.assertEqual(receive(conn), (SUBSCRIBE, '["binding"]'))
            send(conn, SUBSCRIBE, {"success": True})

            def binding(command):
                send(conn, BINDING_EVENT, {"change": "run", "binding": {"command": command}})

            def expect_command(kind, text):
                client, _ = listener.accept()
                with client:
                    client.settimeout(3)
                    self.assertEqual(receive(client), (kind, text))
                    send(client, kind, [{"success": True}] if kind == RUN_COMMAND else {"success": True})

            binding(home.PRESS)
            binding(home.RELEASE)
            expect_command(RUN_COMMAND, home.HOME_WORKSPACE)
            expect_command(SEND_TICK, HOME_TICK)
            self.fallback()
            self.assertFalse(calls.exists())

            binding(home.PRESS)
            expect_command(SEND_TICK, DOCK_TICK)  # Release has not been sent yet.
            binding(home.RELEASE)
            binding(home.PRESS)
            binding(home.RELEASE)
            expect_command(RUN_COMMAND, home.HOME_WORKSPACE)
            expect_command(SEND_TICK, HOME_TICK)

            child.kill()
            self.assertEqual(child.wait(timeout=3), -9)
            self.assertTrue(session_path("sklo-home-ready").exists())
            self.fallback()
            self.assertEqual(calls.read_text().splitlines(), [
                "-q workspace --no-auto-back-and-forth дім", "-q -t send_tick sklo-home",
            ])

    def test_invalid_runtime_uses_fallback_without_creating_state(self):
        expected = ["-q workspace --no-auto-back-and-forth дім", "-q -t send_tick sklo-home"]
        calls = self.stub_swaymsg()
        for invalid in ({}, {"XDG_RUNTIME_DIR": ""}, {"XDG_RUNTIME_DIR": "."},
                        {"XDG_RUNTIME_DIR": str(self.runtime), "SWAYSOCK": ""}):
            with self.subTest(env=invalid), patch.dict(os.environ):
                os.environ.pop("XDG_RUNTIME_DIR")
                os.environ.update(invalid)
                self.assertIsNone(session_path("sklo-home-ready"))
                block = OskBlock()
                block.set(True)
                self.assertIsNone(block.fd)
                self.fallback()
        self.assertEqual(calls.read_text().splitlines(), expected * 4)
        self.assertEqual(list(self.runtime.glob("sklo-*-*")), [])

    def test_sway_supervisor_restarts_subscriber_while_session_is_live(self):
        listener = self.enterContext(socket.socket(socket.AF_UNIX, socket.SOCK_STREAM))
        listener.bind(os.environ["SWAYSOCK"])
        swaymsg = self.runtime / "swaymsg"
        swaymsg.write_text('#!/bin/sh\n[ "$*" = "-q -t get_version" ] && [ ! -e stopped ]\n')
        swaymsg.chmod(0o700)
        python = self.runtime / "python3"
        python.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> starts\n'
                          'if [ -e entered ]; then touch stopped; else touch entered; fi\n'
                          'exit 1\n')
        python.chmod(0o700)
        subprocess.run([BIN / "home-button-service.sh"], cwd=self.runtime, check=True, timeout=5)
        expected = f"-B {BIN / 'home-button.py'}"
        self.assertEqual((self.runtime / "starts").read_text().splitlines(), [expected, expected])

    def test_lock_symlinks_are_rejected_and_fallback_remains_available(self):
        calls = self.stub_swaymsg()
        target = self.runtime / "target"
        target.touch()
        ready = session_path("sklo-home-ready")
        ready.symlink_to(target)
        block = OskBlock()
        block.path.symlink_to(target)
        with self.assertRaises(OSError):
            acquire_lock(ready)
        with self.assertRaises(OSError):
            block.set(True)
        fd = acquire_lock(target)
        try:
            self.fallback()  # A lock on the symlink target does not suppress Home.
        finally:
            os.close(fd)
        self.assertIn("-q workspace", calls.read_text())
        self.assertEqual(target.read_bytes(), b"")

    def test_menu_uses_dbus_directly_and_obeys_runtime_lock(self):
        dbus = self.runtime / "dbus-send"
        dbus.write_text(
            '#!/bin/sh\n'
            'for arg do\n'
            '    case "$arg" in\n'
            '        org.freedesktop.DBus.Properties.Get) printf "  variant  boolean %s\\n" "$VISIBLE" ;;\n'
            '        boolean:*) printf "%s\\n" "$arg" >> "$XDG_RUNTIME_DIR/calls" ;;\n'
            '    esac\n'
            'done\n'
        )
        dbus.chmod(0o700)
        calls = self.runtime / "calls"

        def menu(visible):
            env = dict(os.environ, VISIBLE=visible, PATH=f"{self.runtime}:{os.environ['PATH']}")
            subprocess.run([BIN / "osk-toggle.sh"], env=env, check=True, timeout=3)

        menu("false")
        self.assertEqual(calls.read_text(), "boolean:true\n")
        child = self.start_child(
            "-c", "from osk_block import OskBlock; import signal; "
            "block = OskBlock(); block.set(True); print('ready', flush=True); signal.pause()",
            cwd=BIN.parent, stdout=subprocess.PIPE,
        )
        self.assertTrue(select.select([child.stdout], [], [], 3)[0])
        self.assertEqual(child.stdout.readline(), b"ready\n")
        menu("false")
        self.assertEqual(calls.read_text(), "boolean:true\n")
        child.kill()
        self.assertEqual(child.wait(timeout=3), -9)
        self.assertTrue(OskBlock().path.exists())
        menu("true")
        self.assertEqual(calls.read_text(), "boolean:true\nboolean:false\n")
