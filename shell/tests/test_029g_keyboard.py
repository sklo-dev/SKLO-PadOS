# SPDX-License-Identifier: GPL-2.0-or-later
"""Touch policy, session preference and asynchronous focus gating."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from settings_model import SettingsModel, EMPTY
from external_keyboard import ExternalKeyboard, TouchIntent, touch_allows_show, read_touch, decode_message
from shell_config_mode import load_external_keyboard, save_external_keyboard, startup_mode
from window_observer import WindowObserver, external_focus_details


def tree(con_id=9):
    return {"type":"root","nodes":[{"type":"workspace","name":"Chrome","nodes":[
        {"type":"con","id":con_id,"focused":True,"app_id":"google-chrome","pid":999999,
         "rect":{"x":0,"y":0,"width":768,"height":1024}}]}]}


def state(serial, epoch, activation=0):
    return dict(v=1,type="state",serial=serial,epoch=epoch,active=True,purpose=0,
                hint=0,surrounding=False,length=0,cursor=0,anchor=0,activation_ns=activation)


class TouchPolicyTests(unittest.TestCase):
    def test_bounds_identity_coordinates_and_exclusion(self):
        target = external_focus_details(tree())
        ident = target[0]
        now = 2_000_000_000
        def accepts(touch, observed=target, activated=now, floor=0, exclusions=()):
            return touch_allows_show(touch, ident, observed, activated, now, floor, exclusions)
        self.assertTrue(accepts(TouchIntent(now-700_000_000)))
        self.assertFalse(accepts(TouchIntent(now-700_000_001)))
        self.assertFalse(accepts(TouchIntent(now+1)))
        self.assertFalse(accepts(TouchIntent(now), activated=now-1))
        self.assertFalse(accepts(TouchIntent(now), floor=now))
        self.assertFalse(accepts(TouchIntent(now), external_focus_details(tree(10))))
        self.assertFalse(accepts(TouchIntent(now), None))
        self.assertTrue(accepts(TouchIntent(now,(100,100))))
        self.assertFalse(accepts(TouchIntent(now,(768,100))))
        self.assertFalse(accepts(TouchIntent(now,(10,10)), exclusions=((0,0,768,48),)))

    def test_strict_touch_file(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); root.chmod(0o755)
            f=root/"touch"; f.write_bytes(b"123\n"); f.chmod(0o644)
            self.assertEqual(read_touch(root, os.getuid()),TouchIntent(123))
            for invalid in (b"123 456\n",b"123",b"01\n",b"-1\n",b"1\n2\n",b"9"*40):
                f.write_bytes(invalid)
                self.assertIsNone(read_touch(root,os.getuid()))
            f.write_bytes(b"123\n"); f.chmod(0o666)
            self.assertIsNone(read_touch(root,os.getuid()))
            f.unlink(); f.symlink_to("/dev/zero")
            self.assertIsNone(read_touch(root,os.getuid()))

    def test_activation_wire(self):
        obj=state(1,1,123)
        self.assertEqual(decode_message(json.dumps(obj).encode()),obj)
        for value in (True,-1,2**63,"123"):
            with self.assertRaises(ValueError):
                decode_message(json.dumps(dict(obj,activation_ns=value)).encode())
        with self.assertRaises(ValueError):
            decode_message(json.dumps(dict(obj,active=False)).encode())
        del obj["activation_ns"]
        self.assertEqual(decode_message(json.dumps(obj).encode()),obj)


class PreferenceTests(unittest.TestCase):
    def test_atomic_override_and_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            home=Path(d); system=home/"system.json"
            system.write_text('{"external_keyboard":"squeekboard","apps":[]}')
            self.assertEqual(startup_mode(system,home),"squeekboard")
            save_external_keyboard(home,"sklo")
            p=home/".config/sklo-shell/shell.json"
            self.assertEqual(p.stat().st_mode&0o777,0o600)
            self.assertEqual(p.parent.stat().st_mode&0o777,0o700)
            self.assertEqual(json.loads(p.read_bytes()),{"external_keyboard":"sklo"})
            self.assertEqual(startup_mode(system,home),"sklo")
            self.assertEqual(load_external_keyboard(home),("sklo",""))
            with patch("builtin_programs.os.replace",side_effect=OSError("test")):
                with self.assertRaises(OSError):save_external_keyboard(home,"squeekboard")
            self.assertEqual(startup_mode(system,home),"sklo")
            self.assertEqual(list(p.parent.iterdir()),[p])
            save_external_keyboard(home,"squeekboard")
            self.assertEqual(startup_mode(system,home),"squeekboard")
            self.assertEqual(json.loads(system.read_bytes())["apps"],[])
            for raw in ('{"external_keyboard":"sklo","apps":[]}',
                        '{"external_keyboard":"sklo","external_keyboard":"sklo"}'):
                p.write_text(raw)
                self.assertEqual(load_external_keyboard(home)[0],"squeekboard")
                self.assertTrue(load_external_keyboard(home)[1])
            p.unlink(); p.symlink_to(system)
            self.assertEqual(startup_mode(system,home),"squeekboard")
            with self.assertRaises((ValueError,OSError)):save_external_keyboard(home,"sklo")


class FocusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QGuiApplication.instance() or QGuiApplication([])

    def test_context_and_menu(self):
        class Executor:
            def submit(self,fn,*args):fn(*args)
        now=[1_000_000_000]
        tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        launcher=SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree())
        observer=WindowObserver(launcher,Executor(),SimpleNamespace(),None,external_keyboard=helper)
        try:
            helper._apply(dict(v=1,type="ready"))
            helper.set_allowed(True)
            observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
            now[0]+=100_000_000
            tap[0]=TouchIntent(now[0])
            helper._apply(state(1,1,now[0]))
            self.app.processEvents()
            self.assertTrue(helper.visible)
            helper._apply(state(2,1,now[0])) # typing updates do not hide
            self.assertTrue(helper.visible)
            observer.request_external_toggle(None)
            self.assertFalse(helper.visible)
            helper._apply(state(3,2,now[0]))
            self.app.processEvents()
            self.assertFalse(helper.visible) # consumed touch
            now[0]+=100_000_000; tap[0]=TouchIntent(now[0])
            launcher.checked_tree=lambda:tree(10)
            helper._apply(state(4,3,now[0]))
            self.app.processEvents()
            self.assertFalse(helper.visible) # same app, different window
            launcher.checked_tree=lambda:tree()
            observer.request_external_toggle(None)
            self.app.processEvents()
            self.assertTrue(helper.visible)
            helper.set_allowed(False)
            self.assertFalse(helper.visible)
            helper.set_allowed(True)
            now[0]+=100_000_000; tap[0]=TouchIntent(now[0])
            old=state(5,4);del old["activation_ns"]
            helper._apply(old)
            self.app.processEvents()
            self.assertFalse(helper.visible) # legacy helper: manual only
            now[0]+=100_000_000; tap[0]=TouchIntent(now[0]-10)
            observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
            helper._apply(state(6,5,now[0]-1))
            self.app.processEvents()
            self.assertFalse(helper.visible) # focus learned after activate
        finally:
            helper.stop()
            observer.stopped=True

    def test_settings_real_save_and_failure(self):
        with tempfile.TemporaryDirectory() as d:
            home=Path(d)
            model=SettingsModel(radio=SimpleNamespace(snapshot=lambda:dict(EMPTY["radio"])),
                                external_keyboard_save=lambda mode:save_external_keyboard(home,mode))
            def until(pred):
                for _ in range(200):
                    if pred():return
                    QTest.qWait(10)
                self.fail("settings worker deadline")
            try:
                model.openPage("keyboard")
                until(lambda:not model.busy)
                model.setExternalKeyboard("sklo")
                until(lambda:not model.busy)
                self.assertEqual(model.data["externalKeyboard"],"sklo")
                self.assertEqual(model.data["externalKeyboardActive"],"squeekboard")
                self.assertEqual(load_external_keyboard(home),("sklo",""))
                with patch("builtin_programs.os.replace",side_effect=OSError("test")):
                    model.setExternalKeyboard("squeekboard")
                    until(lambda:not model.busy)
                self.assertEqual(model.data["externalKeyboard"],"sklo")
                self.assertTrue(model.data["externalKeyboardError"])
                self.assertEqual(load_external_keyboard(home),("sklo",""))
            finally:
                model.stop()
