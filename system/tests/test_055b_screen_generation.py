# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import Mock,patch
from test_power import powerkey


class ScreenGenerationTests(unittest.TestCase):
    def test_atomic_generation_and_no_fsync(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(powerkey,"REQUEST_DIR",tmp), \
             patch.object(powerkey,"_screen_gen",0), \
             patch.object(powerkey.os,"fsync",side_effect=AssertionError("no fsync")):
            path=Path(tmp)/"screen-gen"
            self.assertTrue(powerkey.publish_screen_generation())
            initial=int(path.read_text())
            self.assertTrue(powerkey.publish_screen_generation())
            self.assertGreater(int(path.read_text()),initial)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o644)
            self.assertEqual(path.stat().st_uid,os.geteuid())
            self.assertEqual(list(Path(tmp).iterdir()),[path])
            with patch.object(powerkey.os,"replace",side_effect=OSError), \
                 patch.object(powerkey,"log") as log:
                self.assertFalse(powerkey.publish_screen_generation())
                log.assert_not_called()
            self.assertFalse(path.exists())
            self.assertEqual(list(Path(tmp).iterdir()),[])
            self.assertTrue(powerkey.publish_screen_generation())
            self.assertGreater(int(path.read_text()),initial)

    def test_generation_before_darkening_not_on_wake(self):
        values={"brightness":"72","bl_power":"0"}
        calls=[]
        inputs=Mock()
        inputs.grab_touch.return_value=[]
        def write(path,value):
            key=path.split("/")[-1]
            calls.append((key,str(value)))
            values[key]=str(value)
            return True
        with patch.object(powerkey,"rd",side_effect=lambda p,*a:values.get(p.split("/")[-1],"")), \
             patch.object(powerkey,"wr",side_effect=write), \
             patch.object(powerkey.os.path,"exists",return_value=False), \
             patch.object(powerkey,"log"), \
             patch.object(powerkey,"publish_screen_generation",side_effect=lambda:calls.append(("gen",""))):
            screen=powerkey.Screen(inputs)
            self.assertTrue(screen.off())
            self.assertEqual(calls[:3],[("gen",""),("brightness","0"),("bl_power","4")])
            self.assertTrue(screen.wake())
            self.assertEqual(calls.count(("gen","")),1)
            inputs.grab_touch.return_value=None
            self.assertFalse(screen.off(automatic=True))
            self.assertEqual(calls.count(("gen","")),1)

    def test_failed_publication_does_not_break_off_or_wake(self):
        inputs=Mock()
        inputs.grab_touch.return_value=[]
        with patch.object(powerkey,"rd",side_effect=lambda p,*a:"72" if p.endswith("brightness") else "0"), \
             patch.object(powerkey,"wr",return_value=True), \
             patch.object(powerkey.os.path,"exists",return_value=False), \
             patch.object(powerkey,"log"), \
             patch.object(powerkey,"publish_screen_generation",return_value=False):
            screen=powerkey.Screen(inputs)
            self.assertTrue(screen.off())
            self.assertTrue(screen.wake())
