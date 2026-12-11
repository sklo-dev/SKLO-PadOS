# SPDX-License-Identifier: GPL-2.0-or-later
"""029v: real private file I/O, failure and unsafe paths."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from keyboard_preferences import KeyboardPrefs,NAME

class PreferencesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home=Path(self.temp.name)
        self.prefs=KeyboardPrefs(self.home,["uk","en"])
        self.path=self.home/".config"/"sklo-shell"/NAME
    def test_missing_and_roundtrip(self):
        self.assertEqual(self.prefs.load(),["uk","en"])
        self.assertFalse(self.path.exists())
        self.prefs.save(["ru","de","uk"])
        self.assertEqual(self.prefs.load(),["uk","de","ru"])
        self.assertEqual(self.path.stat().st_mode&0o777,0o600)
        self.assertEqual(self.path.parent.stat().st_mode&0o777,0o700)
        self.assertEqual(json.loads(self.path.read_text()),{"languages":["uk","de","ru"]})
    def test_invalid_leaves_old_file(self):
        self.prefs.save(["en"])
        original=self.path.read_bytes()
        for value in ([],["en","en"],["xx"],["en",1],"en"):
            with self.assertRaises(ValueError):self.prefs.save(value)
            self.assertEqual(self.path.read_bytes(),original)
    def test_replace_failure_atomic(self):
        self.prefs.save(["uk"])
        with patch("builtin_programs.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError):self.prefs.save(["de"])
        self.assertEqual(self.prefs.load(),["uk"])
        self.assertEqual([v.name for v in self.path.parent.iterdir()],[NAME])
    def test_invalid_disk_format(self):
        self.prefs.save(["en"])
        for raw in ('{"languages":[]}','{"languages":["en"],"languages":["uk"]}','{"languages":["xx"]}','{"languages":["en"],"secret":"x"}'," "*1025):
            self.path.write_text(raw)
            with self.assertRaises(ValueError):self.prefs.load()
    def test_symlink_hardlink_and_mode(self):
        self.prefs.save(["uk"])
        outside=self.home/"outside"
        outside.write_text("unchanged")
        outside.chmod(0o600)
        self.path.unlink()
        for create in (lambda: self.path.symlink_to(outside),lambda: os.link(outside,self.path)):
            create()
            with self.assertRaises((OSError,ValueError)):self.prefs.load()
            with self.assertRaises((OSError,ValueError)):self.prefs.save(["de"])
            self.assertEqual(outside.read_text(),"unchanged")
            self.path.unlink()
        self.prefs.save(["en"]);self.path.chmod(0o644)
        with self.assertRaises(ValueError):self.prefs.load()
        with self.assertRaises(ValueError):self.prefs.save(["de"])
    def test_symlink_directory(self):
        self.prefs.save(["uk"])
        self.path.unlink();self.path.parent.rmdir()
        outside=self.home/"other";outside.mkdir(mode=0o700)
        self.path.parent.symlink_to(outside,target_is_directory=True)
        with self.assertRaises(OSError):self.prefs.save(["de"])
        self.assertFalse((outside/NAME).exists())
if __name__=="__main__":unittest.main()
