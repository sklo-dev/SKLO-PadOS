# SPDX-License-Identifier: GPL-2.0-or-later
"""057: actual Xcursor bytes and real local IPC, without a running compositor."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

SHELL = Path(__file__).resolve().parents[1]
HELPER = SHELL / "bin/startup-display.py"
SPEC = importlib.util.spec_from_file_location("startup_display", HELPER)
startup = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(startup)

THEME = SHELL / "cursors/sklo-start-transparent"
TOUCH = {"name": "FTSC1000:00 Touchscreen", "type": "touch", "libinput": {}}
TOUCH_POINTER = {"name": "FTSC1000:00 UNKNOWN", "type": "pointer", "libinput": {}}
VIRTUAL = {"name": "Virtual pointer", "type": "pointer"}
MOUSE = {"name": "USB Mouse", "type": "pointer", "libinput": {}}
PAD = {"name": "Touchpad", "type": "touchpad", "libinput": {}}
ACTIVE = [{"name": "DSI-1", "active": True, "current_mode": {"width": 1536, "height": 2048}}]
HEADER = struct.Struct("<6sII")


class StartupDisplayTests(unittest.TestCase):
    def test_xcursor_is_valid_and_all_pixels_are_transparent(self):
        data = (THEME / "cursors/left_ptr").read_bytes()
        magic, header_size, version, count = struct.unpack_from("<4sIII", data)
        self.assertEqual((magic, header_size, version, count), (b"Xcur", 16, 0x10000, 2))
        end = header_size + 12 * count
        for index, expected in enumerate((24, 48)):
            kind, size, offset = struct.unpack_from("<III", data, header_size + index * 12)
            self.assertEqual((kind, size, offset), (0xfffd0002, expected, end))
            values = struct.unpack_from("<9I", data, offset)
            self.assertEqual(values[:4], (36, kind, size, 1))
            width, height, xhot, yhot, delay = values[4:]
            self.assertEqual((width, height, xhot, yhot, delay), (1, 1, 0, 0, 0))
            self.assertEqual(data[offset + 36:offset + 40], bytes(4))
            end = offset + 40
        self.assertEqual(end, len(data))
        for name in ("default", "arrow", "top_left_arrow"):
            path = THEME / "cursors" / name
            self.assertTrue(path.is_symlink())
            self.assertEqual(os.readlink(path), "left_ptr")
            self.assertEqual(path.read_bytes(), data)
        self.assertIn("Inherits=default", (THEME / "index.theme").read_text())

    def test_only_internal_enabled_output_with_mode_is_ready(self):
        self.assertTrue(startup.active_internal_output(ACTIVE))
        for reply in ([], None, {"active": True},
                      [{"name": "HDMI-A-1", "active": True, "current_mode": {"width": 100, "height": 100}}],
                      [{"name": "DSI-1", "active": False, "current_mode": {"width": 100, "height": 100}}],
                      [{"name": "DSI-1", "active": True, "current_mode": None}],
                      [{"name": "DSI-1", "active": True, "current_mode": {"width": True, "height": 100}}]):
            with self.subTest(reply=reply):
                self.assertFalse(startup.active_internal_output(reply))

    def test_pointer_classification(self):
        self.assertFalse(startup.physical_pointer([TOUCH, TOUCH_POINTER, VIRTUAL,
                                                   {"type": "keyboard", "libinput": {}}]))
        self.assertTrue(startup.physical_pointer([TOUCH, MOUSE]))
        self.assertTrue(startup.physical_pointer([PAD]))
        with self.assertRaises(ValueError):
            startup.physical_pointer({})

    def test_output_probe_ignores_regular_files_symlinks_and_stale_sockets(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket(socket.AF_UNIX) as listener:
            root = Path(tmp)
            (root / "sway-ipc.1.1.sock").touch()
            actual = root / "sway-ipc.2.2.sock"
            listener.bind(str(actual))
            (root / "sway-ipc.3.3.sock").symlink_to(actual.name)
            self.assertEqual(list(startup.sockets(root)), [str(actual)])
            with patch.dict(os.environ, XDG_RUNTIME_DIR=tmp, SWAYSOCK="old"), \
                 patch.object(startup, "request", side_effect=[OSError("stale"), ACTIVE]) as req:
                self.assertTrue(startup.wait_output(seconds=1))
                self.assertEqual(os.environ["SWAYSOCK"], "old")
                self.assertEqual([c.args for c in req.call_args_list],
                                 [(startup.GET_OUTPUTS,), (startup.GET_OUTPUTS,)])
            with patch.dict(os.environ, XDG_RUNTIME_DIR=tmp), \
                 patch.object(startup, "request", return_value=[]):
                self.assertFalse(startup.wait_output(seconds=.01))

    def test_062b_wait_output_exits_when_main_process_disappears(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, XDG_RUNTIME_DIR=tmp, MAINPID="1234", SWAYSOCK="previous"), \
             patch.object(startup.os, "kill", side_effect=[None, ProcessLookupError()]) as probe:
            before=time.monotonic()
            self.assertFalse(startup.wait_output(seconds=5))
            self.assertLess(time.monotonic()-before,1)
            self.assertEqual([c.args for c in probe.call_args_list],[(1234,0),(1234,0)])
            self.assertEqual(os.environ["SWAYSOCK"],"previous")

    def test_062b_missing_or_invalid_mainpid_keeps_normal_timeout(self):
        for value in (None,"","bad","0","1","-2","999999999999999999999"):
            with self.subTest(value=value), tempfile.TemporaryDirectory() as tmp, \
                 patch.dict(os.environ, XDG_RUNTIME_DIR=tmp), \
                 patch.object(startup.os,"kill",side_effect=AssertionError("invalid PID probed")):
                if value is None:os.environ.pop("MAINPID",None)
                else:os.environ["MAINPID"]=value
                before=time.monotonic()
                self.assertFalse(startup.wait_output(seconds=.21))
                self.assertGreaterEqual(time.monotonic()-before,.21)
                with patch.object(startup,"sockets",return_value=["fixture"]), \
                     patch.object(startup,"request",return_value=ACTIVE):
                    self.assertTrue(startup.wait_output(seconds=1))

    def test_062b_permission_error_is_not_process_exit(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, XDG_RUNTIME_DIR=tmp, MAINPID="1234"), \
             patch.object(startup.os,"kill",side_effect=PermissionError()), \
             patch.object(startup,"sockets",return_value=["fixture"]), \
             patch.object(startup,"request",return_value=ACTIVE):
            self.assertTrue(startup.wait_output(seconds=1))

    def test_restore_failure_does_not_loop_forever(self):
        with patch.object(startup, "request", return_value=[{"success": False}]):
            with self.assertRaises(ValueError):
                startup.restore()
        with patch.object(startup, "watch", side_effect=OSError("fixture")), \
             patch.object(startup, "restore") as restore, tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, XDG_RUNTIME_DIR=tmp, SWAYSOCK="/tmp/sway.sock"), \
             patch("sys.stderr"):
            startup.cursor()
            restore.assert_called_once_with()


class StartupIPCTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.tmp)
        self.path = self.root / "sway-ipc.123.456.sock"
        self.listener = self.enterContext(socket.socket(socket.AF_UNIX))
        self.listener.settimeout(4)
        self.listener.bind(str(self.path))
        self.listener.listen(4)
        self.env = dict(os.environ, XDG_RUNTIME_DIR=self.tmp, SWAYSOCK=str(self.path))

    @staticmethod
    def read(conn, size):
        result = bytearray()
        while len(result) < size:
            data = conn.recv(size - len(result))
            if not data:
                raise EOFError("fixture peer closed")
            result.extend(data)
        return bytes(result)

    def recv(self, conn):
        magic, size, kind = HEADER.unpack(self.read(conn, HEADER.size))
        self.assertEqual(magic, b"i3-ipc")
        self.assertLess(size, 4096)
        return kind, self.read(conn, size).decode()

    @staticmethod
    def send(conn, kind, value):
        body = json.dumps(value).encode()
        conn.sendall(HEADER.pack(b"i3-ipc", len(body), kind) + body)

    def accept(self):
        conn, _ = self.listener.accept()
        conn.settimeout(4)
        return conn

    def start(self, mode):
        process = subprocess.Popen([sys.executable, "-I", "-B", str(HELPER), mode],
                                   env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        def cleanup():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=4)
        self.addCleanup(cleanup)
        return process

    def query(self, kind, payload, value):
        with self.accept() as conn:
            self.assertEqual(self.recv(conn), (kind, payload))
            self.send(conn, kind, value)

    def subscribe(self):
        conn = self.accept()
        self.addCleanup(conn.close)
        kind, payload = self.recv(conn)
        self.assertEqual(kind, 2)
        self.assertEqual(json.loads(payload), ["input", "shutdown"])
        self.send(conn, 2, {"success": True})
        return conn

    def finish(self, process):
        out, err = process.communicate(timeout=4)
        self.assertEqual(process.returncode, 0, out + err)
        return out, err

    def test_hotplug_ignores_touch_and_virtual_then_restores_once(self):
        process = self.start("--cursor")
        subscription = self.subscribe()
        self.query(startup.GET_INPUTS, "", [TOUCH, TOUCH_POINTER])
        self.send(subscription, startup.INPUT_EVENT, {"change": "added", "input": VIRTUAL})
        self.query(startup.GET_INPUTS, "", [TOUCH, TOUCH_POINTER, VIRTUAL])
        self.assertIsNone(process.poll())
        self.send(subscription, startup.INPUT_EVENT, {"change": "added", "input": MOUSE})
        self.query(startup.GET_INPUTS, "", [TOUCH, MOUSE])
        self.query(0, startup.NORMAL_CURSOR, [{"success": True}])
        self.finish(process)

    def test_mouse_attached_at_boot_and_on_reload(self):
        process = self.start("--cursor")
        self.subscribe()
        self.query(startup.GET_INPUTS, "", [MOUSE])
        self.query(0, startup.NORMAL_CURSOR, [{"success": True}])
        self.finish(process)
        # Mouse removed: reload still restores visible theme, without GET_INPUTS.
        process = self.start("--cursor")
        self.query(0, startup.NORMAL_CURSOR, [{"success": True}])
        self.finish(process)

    def test_restore_retries_and_persists_intent(self):
        process = self.start("--cursor")
        self.subscribe()
        self.query(startup.GET_INPUTS, "", [MOUSE])
        self.query(0, startup.NORMAL_CURSOR, [{"success": False}])
        self.query(0, startup.NORMAL_CURSOR, [{"success": False}])
        self.query(0, startup.NORMAL_CURSOR, [{"success": True}])
        self.finish(process)
        self.assertTrue(list(self.root.glob("startup-cursor-visible.*")))

    def test_touch_only_exits_at_shutdown_without_changing_theme(self):
        process = self.start("--cursor")
        subscription = self.subscribe()
        self.query(startup.GET_INPUTS, "", [TOUCH])
        self.send(subscription, startup.SHUTDOWN_EVENT, {"change": "exit"})
        self.finish(process)

    def test_duplicate_watcher_does_not_touch_ipc(self):
        process = self.start("--cursor")
        subscription = self.subscribe()
        self.query(startup.GET_INPUTS, "", [TOUCH])
        duplicate = self.start("--cursor")
        self.finish(duplicate)
        self.send(subscription, startup.SHUTDOWN_EVENT, {"change": "exit"})
        self.finish(process)

    def test_output_readiness_actual_ipc(self):
        process = self.start("--wait-output")
        self.query(startup.GET_OUTPUTS, "", [])
        self.query(startup.GET_OUTPUTS, "", ACTIVE)
        out, _ = self.finish(process)
        self.assertIn("internal sway output ready", out)


if __name__ == "__main__":
    unittest.main()
