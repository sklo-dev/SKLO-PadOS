# SPDX-License-Identifier: GPL-2.0-or-later
import importlib.util
import os
import select
import tempfile
from pathlib import Path
import time
import unittest
from unittest.mock import patch
from terminal_backend import (Pty, Screen, Session, ControlFilter, dimensions,
                              key_bytes, paste_bytes, HISTORY)

HAS_PYTE = importlib.util.find_spec("pyte") is not None


class Keys(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(key_bytes("Esc"), b"\x1b")
        self.assertEqual(key_bytes("Tab"), b"\t")
        self.assertEqual(key_bytes("↑"), b"\x1b[A")
        self.assertEqual(key_bytes("↑", application=True), b"\x1bOA")
        self.assertEqual(key_bytes("←", ctrl=True), b"\x1b[1;5D")
        self.assertEqual(key_bytes("c", ctrl=True), b"\x03")
        self.assertEqual(key_bytes("d", ctrl=True), b"\x04")
        self.assertEqual(key_bytes("ß", ctrl=True), b"")
        self.assertEqual(key_bytes("?", ctrl=True), b"\x7f")
        self.assertEqual(key_bytes("f", alt=True), b"\x1bf")
        self.assertEqual(key_bytes("ї"), "ї".encode())

    def test_paste(self):
        self.assertEqual(paste_bytes("a\r\nb", True), b"\x1b[200~a\nb\x1b[201~")
        for value in ("\x1b[201~", "a\x00", "\x9b", "x"*65537, "ї"*40000):
            with self.assertRaises(ValueError):
                paste_bytes(value)

    def test_size_limits(self):
        self.assertEqual(dimensions(999, 999), (160,80))
        self.assertEqual(dimensions(0, -1), (10,4))

    def test_control_strings_and_utf8(self):
        f = ControlFilter()
        self.assertEqual(f.feed(b"a\x1b"), "a")
        self.assertEqual(f.feed(b"]52;c;bad"), "")
        self.assertEqual(f.feed(b"x"*100000), "")
        self.assertEqual(f.feed(b"\x1b"), "")
        self.assertEqual(f.feed(b"\\b\x1b[31m"), "b\x1b[31m")
        s = "ї".encode()
        self.assertEqual(f.feed(s[:1]), "")
        self.assertEqual(f.feed(s[1:]), "ї")
        self.assertEqual(f.feed(b"\x1bPignored\x1b\\ok"), "ok")


class RealPty(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        shell = Path(self.tmp.name) / "test-shell"
        shell.write_text("#!/bin/sh\nexec /bin/bash --noprofile --norc -i\n")
        shell.chmod(0o700)
        with patch.dict(os.environ, {"SHELL":str(shell), "HOME":self.tmp.name,
                                     "PS1":"test$ ", "PROMPT_COMMAND":""}):
            self.pty = Pty(82, 25, self.tmp.name)
        self.addCleanup(self.pty.close)

    def read_until(self, marker, seconds=4):
        data = bytearray()
        end = time.monotonic()+seconds
        while time.monotonic()<end:
            if select.select([self.pty.fd], [], [], .1)[0]:
                chunk = self.pty.read()
                if chunk == b"":
                    break
                if chunk:
                    data.extend(chunk)
                if marker in data:
                    return bytes(data)
        self.fail(repr(bytes(data)))

    def test_command_and_resize(self):
        self.read_until(b"test$ ")
        self.pty.write(b"printf 'MARK:%s\\n' \"$(stty size)\"\r")
        self.read_until(b"MARK:25 82")
        self.pty.resize(63, 19)
        self.pty.write(b"printf 'MARK:%s\\n' \"$(stty size)\"\r")
        self.read_until(b"MARK:19 63")

    def test_controlling_terminal_and_interrupt(self):
        self.read_until(b"test$ ")
        self.pty.write(b"test -t 0 && printf 'TTY-%s\\n' OK; sleep 20\r")
        self.read_until(b"TTY-OK")
        time.sleep(.15)
        self.pty.write(key_bytes("c", ctrl=True))
        self.read_until(b"test$ ")
        self.pty.write(b"printf 'AFTER-%s\\n' INT\r")
        self.read_until(b"AFTER-INT")

    def test_close_reaps_child(self):
        self.read_until(b"test$ ")
        self.pty.close()
        self.assertIsNotNone(self.pty.process.poll())
        self.assertIsNone(self.pty.fd)


@unittest.skipUnless(HAS_PYTE, "python3-pyte not installed")
class PyteScreen(unittest.TestCase):
    def test_color_dirty_cursor_history(self):
        s = Screen(20, 6, lambda data: None)
        s.feed(b"\x1b[38;5;196mhello\x1b[0m")
        first = s.snapshot()
        self.assertIn("hello", first[1][0][0][2])
        self.assertEqual(first[1][0][0][3], "#ff0000")
        s.feed(b"\r\nworld")
        second = s.snapshot()
        self.assertIs(second[1][0], first[1][0])
        for i in range(HISTORY+20):
            s.feed(("\r\nline%d" % i).encode())
        self.assertLessEqual(len(s.screen.history.top), HISTORY)
        s.page(-1)
        self.assertTrue(s.snapshot()[5])
        s.page(0)
        self.assertTrue(s.snapshot()[5])  # direction zero does not change offset
        s.bottom()
        self.assertFalse(s.snapshot()[5])
        s.resize(30, 8)
        self.assertEqual(len(s.snapshot()[1]), 8)

    def test_session_real_shell(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"SHELL":"/bin/bash", "HOME":home}):
            s = Session(home=home)
            try:
                self.assertTrue(s.send(b"printf 'SKLO-%s\\n' PTY\r"))
                end = time.monotonic()+5
                while time.monotonic()<end:
                    snap, alive, status, _ = s.state()
                    if snap and any("SKLO-PTY" in "".join(r[2] for r in row) for row in snap[1]):
                        break
                    self.assertTrue(alive, status)
                    time.sleep(.05)
                else:
                    self.fail("output not observed")
            finally:
                s.close()
                s.thread.join(3)
                self.assertFalse(s.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
