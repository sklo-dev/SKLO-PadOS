# SPDX-License-Identifier: GPL-2.0-or-later
"""User choices are read afresh, never modify the installed gesture config."""
import copy
import json
import os
from pathlib import Path
import tempfile
import unittest
from test_gestures import g, Fixture


class PreferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)/"sklo-shell"
        self.directory.mkdir(mode=0o700)
        self.directory.chmod(0o700)
        self.path=self.directory/"gestures.json"
    def replace(self,obj):
        t=self.directory/".new"
        t.write_text(json.dumps(obj))
        t.chmod(0o600)
        os.replace(t,self.path)
    def test_strict_defaults_and_modes(self):
        self.assertEqual(g.gesture_preferences(self.path),g.GESTURE_DEFAULTS)
        enabled=dict(g.GESTURE_DEFAULTS,swipe4_up=True)
        self.replace(enabled)
        self.assertEqual(g.gesture_preferences(self.path),enabled)
        self.path.chmod(0o644)
        self.assertEqual(g.gesture_preferences(self.path),g.GESTURE_DEFAULTS)
        for data in ("{broken","{}"," "*4097,'{"tap2":false,"tap2":true}',
                     json.dumps(dict(enabled,swipe4_up=1))):
            self.path.write_text(data)
            self.path.chmod(0o600)
            self.assertEqual(g.gesture_preferences(self.path),g.GESTURE_DEFAULTS)
        self.path.unlink()
        self.path.symlink_to(self.directory/"other")
        self.assertEqual(g.gesture_preferences(self.path),g.GESTURE_DEFAULTS)
        self.path.unlink()
        os.mkfifo(self.path,0o600)
        self.assertEqual(g.gesture_preferences(self.path),g.GESTURE_DEFAULTS)

    def test_public_directory_and_directory_symlink_use_defaults(self):
        enabled = dict(g.GESTURE_DEFAULTS, swipe4_up=True)
        self.replace(enabled)
        self.directory.chmod(0o755)
        self.assertEqual(g.gesture_preferences(self.path), g.GESTURE_DEFAULTS)

        self.directory.chmod(0o700)
        alias = self.directory.with_name("alias")
        alias.symlink_to(self.directory, target_is_directory=True)
        self.assertEqual(g.gesture_preferences(alias / self.path.name), g.GESTURE_DEFAULTS)
        self.assertEqual(g.gesture_preferences(self.path), enabled)

    def test_live_reload_default_home_off_and_independent_directions(self):
        f=Fixture()
        f.sway.preferences=lambda:g.gesture_preferences(self.path)
        before=copy.deepcopy(f.cfg)
        # At startup the 4-finger Home action is disabled.
        f.swipe(4,0,-300)
        f.swipe(3,-300,0)
        f.swipe(3,300,0)
        self.assertEqual(f.calls,[])
        values=dict(g.GESTURE_DEFAULTS,swipe4_up=True,tap2=False,swipe3_left=False,swipe3_right=True)
        self.replace(values)
        f.tap()
        self.assertEqual(f.calls,[])
        f.swipe(3,-300,0)
        self.assertEqual(f.commands,[])
        f.swipe(3,300,0)
        self.assertEqual(f.commands,["workspace prev_on_output"])
        f.swipe(4,0,-300)
        self.assertEqual(f.commands,["workspace prev_on_output",'workspace "дім"'])
        self.replace(dict(g.GESTURE_DEFAULTS,swipe3_left=True,swipe3_right=False))
        f.swipe(3,300,0)
        self.assertEqual(len(f.commands),2)
        f.swipe(3,-300,0)
        self.assertEqual(f.commands[-1],"workspace next_on_output")
        f.tap()
        self.assertEqual(len(f.commands),6)
        self.assertEqual(f.cfg,before)
        self.path.write_text("{bad")
        f.swipe(4,0,-300)
        self.assertEqual(len(f.commands),6)

if __name__=="__main__":unittest.main()
