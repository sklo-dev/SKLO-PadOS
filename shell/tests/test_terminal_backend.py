# SPDX-License-Identifier: GPL-2.0-or-later
import errno
import importlib.util
import os
import re
import select
import sys
import tempfile
from pathlib import Path
import time
import unittest
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terminal_backend import (Pty, Screen, Session, ControlFilter, dimensions,
                              key_bytes, paste_bytes, CONTROL_LIMIT, CONTROL_TIMEOUT,
                              FRAME_INTERVAL, HISTORY, MAX_INPUT)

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
        for value in ("\n", "\r", "\r\n"):
            self.assertEqual(key_bytes(value), b"\r")

    def test_paste(self):
        self.assertEqual(paste_bytes("a\r\nb", True), b"\x1b[200~a\nb\x1b[201~")
        for value in ("\x1b[201~", "a\x00", "\x9b", "x"*65537, "ї"*40000):
            with self.assertRaises(ValueError):
                paste_bytes(value)
        self.assertEqual(len(paste_bytes("x" * MAX_INPUT)), MAX_INPUT)
        self.assertEqual(len(paste_bytes("x" * (MAX_INPUT - 12), True)), MAX_INPUT)
        with self.assertRaises(ValueError):
            paste_bytes("x" * (MAX_INPUT - 11), True)

    def test_size_limits(self):
        self.assertEqual(dimensions(999, 999), (160,80))
        self.assertEqual(dimensions(0, -1), (10,4))

    def test_control_strings_and_utf8(self):
        f = ControlFilter()
        self.assertEqual(f.feed(b"a\x1b"), "a")
        self.assertEqual(f.feed(b"]52;c;bad"), "")
        self.assertEqual(f.feed(b"\x1b"), "")
        self.assertEqual(f.feed(b"\\b\x1b[31m"), "b\x1b[31m")
        s = "ї".encode()
        self.assertEqual(f.feed(s[:1]), "")
        self.assertEqual(f.feed(s[1:]), "ї")
        self.assertEqual(f.feed(b"\x1bPignored\x1b\\ok"), "ok")
        # 0x9d is a UTF-8 continuation here, not an OSC introducer.
        s = "Н".encode()
        self.assertEqual(f.feed(s[:1]), "")
        self.assertEqual(f.feed(s[1:] + b"x"), "Нx")

    def test_binary_control_strings_recover(self):
        octets = (0x90, 0x98, 0x9d, 0x9e, 0x9f)
        starts = [b"\x1b" + bytes([c]) for c in b"]P_^X"]
        starts += [encoded for c in octets for encoded in (bytes([c]), chr(c).encode())]
        junk = b"\x00\xff\xa5\x80\x07\x10"
        for start in starts:
            for terminator in (b"\x1b\\", b"\x9c", b"\xc2\x9c", b"\x18", b"\x1a", b"\x1bc"):
                with self.subTest(start=start, terminator=terminator):
                    f = ControlFilter()
                    # BEL closes OSC, so exclude it within this payload.
                    self.assertEqual(f.feed(start + junk.replace(b"\x07", b""), now=1), "")
                    expected = "\x1bcOK" if terminator == b"\x1bc" else "OK"
                    self.assertEqual(f.feed(terminator + b"OK", now=1), expected)
            with self.subTest(start=start):
                f = ControlFilter()
                self.assertEqual(f.feed(start + b"x" * CONTROL_LIMIT + b"OK", now=1), "OK")
                self.assertEqual(f.feed(start + b"secret", now=2), "")
                self.assertEqual(f.feed(b"OK", now=2 + CONTROL_TIMEOUT), "OK")
        self.assertEqual(ControlFilter().feed(b"\x1b]title\x07OK"), "OK")
        self.assertEqual(ControlFilter().feed(b"\x1bPpayload\x07more\x1b\\OK"), "OK")


class RealPty(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        shell = Path(self.tmp.name) / "test-shell"
        shell.write_text("#!/bin/sh\nexec /bin/bash --noprofile --norc -i\n")
        shell.chmod(0o700)
        with patch.dict(os.environ, {"SHELL":str(shell), "HOME":self.tmp.name,
                                     "PS1":"test$ ", "PROMPT_COMMAND":"",
                                     "QT_TEST":"set", "QML_TEST":"set", "SKLO_TEST":"set"}):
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
                matched = marker.search(data) if isinstance(marker, re.Pattern) else marker in data
                if matched:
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

    def test_close_reaps_foreground_and_background_groups(self):
        self.read_until(b"test$ ")
        self.pty.write(
            b"printf 'PID-%s:%s\\n' SH \"$$\"; "
            b"bash -c 'trap \"\" HUP TERM; printf \"PID-%s:%s\\n\" BG \"$$\"; exec sleep 45' & "
            b"bash -c 'trap \"\" HUP TERM; printf \"PID-%s:%s\\n\" FG \"$$\"; exec sleep 45'\r"
        )
        marker = re.compile(rb"PID-(SH|BG|FG):(\d+)\r?\n")
        data = self.read_until(re.compile(rb"(?:PID-(?:SH|BG|FG):\d+\r?\n.*?){3}", re.S))
        pids = {tag: int(pid) for tag, pid in marker.findall(data)}
        self.assertEqual(set(pids), {b"SH", b"BG", b"FG"})
        shell, bg, fg = (pids[name] for name in (b"SH", b"BG", b"FG"))
        self.assertEqual({os.getsid(pid) for pid in pids.values()}, {shell})
        self.assertEqual({os.getpgid(pid) for pid in pids.values()}, {shell, bg, fg})
        started = time.monotonic()
        self.assertTrue(self.pty.close())
        self.assertLess(time.monotonic() - started, 1.2)
        self.assertTrue(all(not Path(f"/proc/{pid}").exists() for pid in pids.values()), pids)

    def test_child_environment(self):
        self.read_until(b"test$ ")
        self.pty.write(b"printf 'ENV-%s:%s:%s:%s\\n' OK \"${QT_TEST-unset}\" \"${QML_TEST-unset}\" \"${SKLO_TEST-unset}\"\r")
        self.read_until(b"ENV-OK:unset:unset:unset")

    def test_shell_exit_reaps_disowned_jobs_in_its_session(self):
        self.read_until(b"test$ ")
        self.pty.write(b"sleep 45 & printf 'DISOWN-%s:%s\\n' PID \"$!\"; disown; exit\r")
        marker = re.compile(rb"DISOWN-PID:(\d+)\r?\n")
        pid = int(marker.search(self.read_until(marker))[1])
        self.assertEqual(self.pty.process.wait(timeout=2), 0)
        self.assertFalse(Path(f"/proc/{pid}").exists())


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
        sizes = [len(line) for line in s.screen.history.top]
        s.page(-1)
        self.assertTrue(s.snapshot()[5])
        self.assertEqual([len(line) for line in s.screen.history.top], sizes)
        s.page(0)
        self.assertTrue(s.snapshot()[5])  # direction zero does not change offset
        s.bottom()
        self.assertFalse(s.snapshot()[5])
        s.resize(30, 8)
        self.assertEqual(len(s.snapshot()[1]), 8)

    def test_wide_glyph_keeps_terminal_columns(self):
        s = Screen(20, 6, lambda data: None)
        s.feed("A界B\x1b[91mC\x1b[105mD".encode())
        snap = s.snapshot()
        self.assertEqual(snap[1][0][0][:3], (0, 4, "A界B"))
        self.assertEqual(snap[1][0][0][10], ((0, "A", 1), (1, "界", 2), (3, "B", 1)))
        self.assertEqual(snap[1][0][1][:4], (4, 1, "C", "bright-red"))
        self.assertEqual(snap[1][0][2][4], "bright-magenta")
        self.assertEqual(snap[2:4], (6, 0))

    def test_alternate_modes_restore_primary_and_isolate_history(self):
        for mode in (47, 1047, 1049):
            with self.subTest(mode=mode):
                s = Screen(20, 6, lambda data: None)
                s.feed(b"history\r\n" * 7 + b"primary\x1b[2;5H\x1b[31m")
                primary = s.snapshot()
                history = tuple(s.screen.history.top)
                start = f"\x1b[?{mode}h".encode()
                stop = f"\x1b[?{mode}l".encode()
                s.feed(start + b"ALT\r\n" * 12)
                self.assertNotEqual(s.snapshot()[1], primary[1])
                self.assertFalse(s.page(-1))
                s.feed(b"\x1b[3JALT" + stop)
                restored = s.snapshot()
                self.assertEqual(restored[1:4], primary[1:4])
                self.assertEqual(tuple(s.screen.history.top), history)
                self.assertEqual(s.screen.cursor.attrs.fg, "red")
                s.feed(start)
                text = "".join(run[2] for row in s.snapshot()[1] for run in row)
                self.assertEqual("ALT" in text, mode == 47)
                s.resize(24, 8)
                s.feed(stop)
                self.assertEqual(len(s.snapshot()[1]), 8)
                self.assertEqual(s.screen.display[5].rstrip(), "primary")

    def test_unclosed_control_string_and_bracketed_paste(self):
        s = Screen(20, 6, lambda data: None)
        s.feed(b"\x9fgarbage\x00\xff\x18\x1b[?2004h\x1b[?4mWORKS")
        self.assertTrue(s.screen.display[0].startswith("WORKS"))
        self.assertIn(2004 << 5, s.screen.mode)

    def test_write_eio_ends_the_session(self):
        real_write = os.write

        def disconnected(fd, data):
            if os.isatty(fd):
                raise OSError(errno.EIO, "PTY closed")
            return real_write(fd, data)

        with tempfile.TemporaryDirectory() as home, patch("terminal_backend.os.write", side_effect=disconnected):
            s = Session(home=home)
            try:
                self.assertTrue(s.send(b"x"))
                s.thread.join(2)
                self.assertEqual(s.state()[1:3], (False, "Сеанс завершено"))
            finally:
                s.close()
                s.thread.join(2)

    def test_session_real_shell(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"SHELL":"/bin/bash", "HOME":home}):
            inputrc = Path(home) / ".inputrc"
            inputrc.write_text("set enable-bracketed-paste on\n")
            s = Session(home=home)
            try:
                self.assertTrue(s.send(b"printf 'SKLO-%s\\n' PTY\r"))
                end = time.monotonic()+5
                while time.monotonic()<end:
                    snap, alive, status, modes = s.state()
                    if snap and any("SKLO-PTY" in "".join(r[2] for r in row) for row in snap[1]):
                        self.assertTrue(modes[1])
                        break
                    self.assertTrue(alive, status)
                    time.sleep(.05)
                else:
                    self.fail("output not observed")
            finally:
                s.close()
                s.thread.join(3)
                self.assertFalse(s.thread.is_alive())

    def test_output_flood_is_coalesced_and_interruptible(self):
        with tempfile.TemporaryDirectory() as home, patch.dict(os.environ, {"SHELL":"/bin/bash", "HOME":home}):
            s = Session(home=home)
            try:
                self.assertTrue(s.send(b"yes FLOOD\r"))
                start = time.monotonic()
                seen = set()
                while time.monotonic() - start < .75:
                    snap, alive, status, _ = s.state()
                    self.assertTrue(alive, status)
                    if snap:
                        seen.add(snap[0])
                    time.sleep(.005)
                self.assertGreater(len(seen), 3)
                self.assertLessEqual(max(seen) - min(seen) + 1, 2 + .75 / FRAME_INTERVAL)
                self.assertTrue(s.send(b"\x03printf 'AFTER-%s\\n' FLOOD\r"))
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline:
                    snap = s.state()[0]
                    if any("AFTER-FLOOD" in "".join(run[2] for run in row) for row in snap[1]):
                        break
                    time.sleep(.01)
                else:
                    self.fail("Shell did not respond after interrupting the flood")
            finally:
                s.close()
                s.thread.join(2)
                self.assertFalse(s.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
