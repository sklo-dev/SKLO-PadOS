# SPDX-License-Identifier: GPL-2.0-or-later
"""Local launcher tests; all subprocess calls are fakes."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

SHELL=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SHELL))
from launcher import Launcher, installed_settings, workspace_name

CONFIG=json.loads((SHELL/"config/shell.example.json").read_text())
TERM=CONFIG["apps"][0]
FILES=CONFIG["apps"][1]


def tree(*ids):
    return {"type":"root","nodes":[{"nodes":[],"floating_nodes":[
        {"id":n,"app_id":name,"nodes":[]} for n,name in ids]}]}


class Fixture:
    def __init__(self, trees):
        self.trees=list(trees)
        self.calls=[]
        self.logs=[]
        self.now=0
        self.fail=None
        self.child=Mock()
        self.child.poll.return_value=None
        self.spawn=Mock(return_value=self.child)
        self.launcher=Launcher(self.run,self.spawn,lambda cmd:"/fixture/"+cmd,
                               lambda:self.now,self.sleep,self.logs.append)

    def sleep(self,s):
        self.now+=s

    def run(self,args,**kwargs):
        self.calls.append(args)
        assert kwargs["timeout"]>0
        assert not kwargs.get("shell",False)
        if self.fail=="ipc" and args[0]=="swaymsg":
            raise subprocess.TimeoutExpired(args,2,output="private")
        if args[0]=="dbus-send":
            return SimpleNamespace(returncode=1 if self.fail=="dbus" else 0,stdout="private")
        if "-t" in args:
            value=self.trees.pop(0) if len(self.trees)>1 else self.trees[0]
            return SimpleNamespace(returncode=0,stdout=json.dumps(value))
        return SimpleNamespace(returncode=0,stdout=json.dumps([{"success":self.fail!="command","error":"private"}]))

    @property
    def commands(self):
        return [a[-1] for a in self.calls if a[0]=="swaymsg" and "--" in a]


class LauncherTests(unittest.TestCase):
    def test_only_installed_configured_apps(self):
        actual=installed_settings(CONFIG,lambda name:"/bin/"+name if name=="qterminal" else None)
        self.assertEqual([a["app_id"] for a in actual["apps"]],["qterminal"])
        self.assertEqual([a["app_id"] for a in actual["dock"]["apps"]],["qterminal"])
        self.assertEqual(len(CONFIG["apps"]),2)

    def test_new_terminal_argv_workspace_fullscreen_and_keyboard(self):
        f=Fixture([tree(),tree((42,"qterminal"))])
        app=copy.deepcopy(TERM)
        args=["a b","; touch /forbidden", "$(literal)", "'\"\\|&"]
        app["command"]=["qterminal",*args]
        self.assertTrue(f.launcher.launch(app))
        self.assertEqual(f.spawn.call_args.args[0],["/fixture/qterminal",*args])
        self.assertIs(f.spawn.call_args.kwargs["shell"],False)
        self.assertEqual(f.commands,[
            'workspace "Термінал"',
            '[con_id=42] move container to workspace "Термінал"; [con_id=42] border none; [con_id=42] fullscreen enable; [con_id=42] focus'])
        self.assertEqual(f.calls[-1],["dbus-send","--session","--print-reply","--reply-timeout=2000",
                         "--dest=sm.puri.OSK0","/sm/puri/OSK0","sm.puri.OSK0.SetVisible","boolean:true"])

    def test_existing_focus_exact_id_keyboard_no_spawn(self):
        f=Fixture([tree((10,"qterminal-extra"),(11,"qterminal"))])
        self.assertTrue(f.launcher.launch(TERM))
        self.assertEqual(f.commands,["[con_id=11] focus"])
        self.assertEqual(f.calls[-1][0],"dbus-send")
        f.spawn.assert_not_called()

    def test_files_no_keyboard(self):
        f=Fixture([tree(),tree((51,"pcmanfm-qt"))])
        self.assertTrue(f.launcher.launch(FILES))
        self.assertFalse(any(c[0]=="dbus-send" for c in f.calls))

    def test_repeated_tap_does_not_duplicate_pending_and_late_window_is_placed(self):
        f=Fixture([tree()])
        f.launcher.opening_s=.4
        self.assertFalse(f.launcher.launch(TERM))
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_called_once()
        f.trees=[tree((42,"qterminal"))]
        self.assertTrue(f.launcher.launch(TERM))
        self.assertIn('move container to workspace "Термінал"',f.commands[-1])
        self.assertTrue(f.launcher.launch(TERM))
        self.assertEqual(f.commands[-1],"[con_id=42] focus")
        f.spawn.assert_called_once()

    def test_ipc_failure_no_spawn_no_private_content(self):
        f=Fixture([tree()]);f.fail="ipc"
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_not_called()
        self.assertNotIn("private"," ".join(f.logs))

    def test_invalid_tree_no_spawn(self):
        f=Fixture([{}])
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_not_called()

    def test_command_error_no_spawn(self):
        f=Fixture([tree()]);f.fail="command"
        self.assertFalse(f.launcher.launch(TERM))
        f.spawn.assert_not_called()
        self.assertNotIn("private"," ".join(f.logs))

    def test_dbus_failure_is_nonfatal(self):
        f=Fixture([tree((42,"qterminal"))]);f.fail="dbus"
        self.assertTrue(f.launcher.launch(TERM))
        self.assertIn("клавіатура"," ".join(f.logs))
        self.assertNotIn("private"," ".join(f.logs))
        f.spawn.assert_not_called()

    def test_spawn_failure_and_missing_executable(self):
        f=Fixture([tree()])
        f.spawn.side_effect=OSError("private command")
        self.assertFalse(f.launcher.launch(TERM))
        self.assertNotIn("private"," ".join(f.logs))
        f=Fixture([tree()])
        f.launcher.which=lambda name:None
        self.assertFalse(f.launcher.launch(TERM))
        self.assertEqual(f.commands,[])
        f.spawn.assert_not_called()

    def test_workspace_quoted(self):
        self.assertEqual(workspace_name('A "B"; C\\D'),'"A \\"B\\"; C\\\\D"')


if __name__=="__main__":
    unittest.main()
