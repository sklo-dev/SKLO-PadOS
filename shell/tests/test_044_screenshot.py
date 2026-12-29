# SPDX-License-Identifier: GPL-2.0-or-later
import os
import subprocess
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from screenshot_backend import capture, CaptureError, CaptureGate, FOLDER, PNG, read_request


class ScreenshotTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        if os.geteuid() == 0:
            # Never run the real capture as root, even in a test.
            self.skipTest("Потрібний непривілейований тестовий користувач")

    def fake_grim(self, argv, *, stdout, **kwargs):
        self.assertEqual(argv, ["/usr/bin/grim", "-t", "png", "-"])
        self.assertEqual(list((self.home/"Pictures"/FOLDER).glob("*.png")), [])
        stdout.write(PNG + b"test")
        return SimpleNamespace(returncode=0)

    def test_atomic_private_no_replace(self):
        clock = lambda: datetime(2026, 12, 11, 13, 8, 42)
        first = capture(self.home, run=self.fake_grim, clock=clock)
        self.assertEqual(first.name, "Знімок екрана 2026-12-11 о 13.08.42.png")
        self.assertEqual(first.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(first.stat().st_mode & 0o777, 0o600)
        def second_grim(argv, *, stdout, **kwargs):
            stdout.write(PNG + b"second")
            return SimpleNamespace(returncode=0)
        second = capture(self.home, run=second_grim, clock=clock)
        self.assertEqual(second.name, first.stem + " (2).png")
        self.assertEqual(first.read_bytes(), PNG + b"test")
        self.assertEqual(second.read_bytes(), PNG + b"second")
        self.assertEqual(len(list(first.parent.iterdir())), 2)

    def test_no_space_and_failed_capture_leave_no_file(self):
        with self.assertRaises(CaptureError):
            capture(self.home, run=lambda *a, **k: self.fail("grim"), free=lambda fd: SimpleNamespace(f_bavail=1,f_frsize=1))
        def fail(argv, *, stdout, **kwargs):
            stdout.write(PNG)
            return SimpleNamespace(returncode=1)
        with self.assertRaises(CaptureError):
            capture(self.home, run=fail)
        self.assertEqual(list((self.home/"Pictures"/FOLDER).iterdir()), [])

    def test_invalid_png_and_timeout_clean_temporary(self):
        def invalid(argv, *, stdout, **kwargs):
            stdout.write(b"not a PNG")
            return SimpleNamespace(returncode=0)
        with self.assertRaises(CaptureError):
            capture(self.home, run=invalid)
        def timed_out(argv, *, stdout, **kwargs):
            stdout.write(PNG)
            raise subprocess.TimeoutExpired(argv, 8)
        with self.assertRaises(subprocess.TimeoutExpired):
            capture(self.home, run=timed_out)
        self.assertEqual(list((self.home/"Pictures"/FOLDER).iterdir()), [])

    def test_symlink_refused(self):
        (self.home/"Pictures").symlink_to("/tmp")
        with self.assertRaises(OSError):
            capture(self.home, run=lambda *a, **k: self.fail("grim"))


class ScreenshotEventTests(unittest.TestCase):
    def test_root_cannot_capture(self):
        with patch('screenshot_backend.os.geteuid',return_value=0):
            with self.assertRaises(CaptureError):
                capture(Path('/nonexistent'),run=lambda *a,**k:self.fail('grim'))

    def test_rate(self):
        times = iter([1,1.9,2,2.1,3])
        gate = CaptureGate(lambda: next(times))
        self.assertEqual([gate.allow() for _ in range(5)], [True,False,True,False,True])

    def test_root_event_validation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"screenshot"
            path.write_text('{"seq":123,"event":"screenshot"}')
            path.chmod(0o644)
            self.assertEqual(read_request(path, owner=os.geteuid()), 123)
            path.chmod(0o666)
            self.assertIsNone(read_request(path, owner=os.geteuid()))
            path.unlink()
            path.symlink_to("/dev/null")
            self.assertIsNone(read_request(path, owner=os.geteuid()))
