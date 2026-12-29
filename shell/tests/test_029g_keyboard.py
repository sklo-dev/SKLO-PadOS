# SPDX-License-Identifier: GPL-2.0-or-later
"""Touch policy, session preference and asynchronous focus gating."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from types import SimpleNamespace
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QSignalSpy
from PySide6.QtTest import QTest
from settings_model import SettingsModel, EMPTY
from external_keyboard import ExternalKeyboard, TapIntent, TouchIntent, touch_allows_show, touch_refusal, read_touch, decode_message, MAX_QUEUED
from shell_config_mode import load_external_keyboard, save_external_keyboard, startup_mode
from window_observer import WindowObserver, external_focus_details


def tree(con_id=9):
    return {"type":"root","nodes":[{"type":"workspace","name":"Chrome","nodes":[
        {"type":"con","id":con_id,"focused":True,"app_id":"google-chrome","pid":999999,
         "rect":{"x":0,"y":0,"width":768,"height":1024}}]}]}


def state(serial, epoch, activation=0, *, active=True, purpose=0):
    return dict(v=3,type="state",serial=serial,epoch=epoch,active=active,purpose=purpose,
                hint=0,surrounding=False,length=0,cursor=0,anchor=0,activation_ns=activation)


class TouchPolicyTests(unittest.TestCase):
    def test_timestamp_only_bounds_and_identity(self):
        target = external_focus_details(tree())
        ident = target[0]
        now = 2_000_000_000
        def accepts(touch, observed=target, activated=now, floor=0, exclusions=()):
            return touch_allows_show(touch, ident, observed, activated, now, floor, exclusions)
        self.assertTrue(accepts(TouchIntent(now-500_000_000)))
        self.assertFalse(accepts(TouchIntent(now-500_000_001)))
        self.assertFalse(accepts(TouchIntent(now+1)))
        self.assertFalse(accepts(TouchIntent(now), activated=now-1))
        self.assertFalse(accepts(TouchIntent(now), floor=now))
        self.assertFalse(accepts(TouchIntent(now), external_focus_details(tree(10))))
        self.assertFalse(accepts(TouchIntent(now), None))
        # Production touch contains no coordinates. Even an exclusion
        # covering the entire window cannot establish the touch target.
        self.assertTrue(accepts(TouchIntent(now), exclusions=((0,0,768,1024),)))
        self.assertIsNone(TouchIntent(now).point)

    def test_029z2_correlation_and_check_freshness_are_separate(self):
        target=external_focus_details(tree())
        ident=target[0]
        base=5_000_000_000
        def refusal(stamp,activated,now):
            return touch_refusal(TouchIntent(stamp),ident,target,activated,now,0)
        # Ordinary tap: 180 ms press + 80 ms Chrome; slow executor adds 150 ms.
        self.assertIsNone(refusal(base,base+260_000_000,base+410_000_000))
        # Correlation bound is activation - touch, not now - touch.
        self.assertIsNone(refusal(base,base+500_000_000,base+500_000_000))
        self.assertEqual(refusal(base,base+500_000_001,base+500_000_001),"touch-expired")
        # Page autofocus 600 ms after a tap on a link.
        self.assertEqual(refusal(base,base+600_000_000,base+620_000_000),"touch-expired")
        # Freshness of the check is a separate bound after activation.
        self.assertIsNone(refusal(base,base+100_000_000,base+500_000_000))
        self.assertEqual(refusal(base,base+100_000_000,base+500_000_001),"check-expired")

    def test_reserved_coordinate_policy_only_synthetic(self):
        target=external_focus_details(tree())
        now=2_000_000_000
        def accepts(point,exclusions=()):
            return touch_allows_show(TouchIntent(now,point),target[0],target,now,now,0,exclusions)
        # Not a capability of the root timestamp publisher.
        self.assertTrue(accepts((100,100)))
        self.assertFalse(accepts((768,100)))
        self.assertFalse(accepts((10,10),((0,0,768,48),)))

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

    def test_029z_delayed_autofocus_and_immediate_field_activation(self):
        now=[1_000_000_000]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock()
        helper._write_frame=lambda line:True
        self.addCleanup(helper.stop)
        helper._apply(dict(v=3,type="ready"))
        helper.set_allowed(True)
        target=external_focus_details(tree())
        for epoch,delay,visible in ((1,600_000_000,False),(2,80_000_000,True)):
            tap=TouchIntent(now[0]+1)
            now[0]=tap.stamp+delay
            helper._apply(state(epoch,epoch,now[0]))
            helper.show_automatic(epoch,now[0],tap,target[0],target,1_000_000_000)
            self.assertEqual(helper.visible,visible)

    def test_029z2_measurement_log_format_and_rate(self):
        import re
        now=[1_000_000_000]
        logs=[]
        helper=ExternalKeyboard(clock=lambda:now[0],log=logs.append)
        helper._socket=Mock()
        helper._write_frame=lambda line:True
        self.addCleanup(helper.stop)
        helper._apply(dict(v=3,type="ready"))
        helper.set_allowed(True)
        target=external_focus_details(tree())
        pattern=re.compile(r"^Системна клавіатура: auto (show|touch-expired|check-expired) touch=[0-9]+ms check=[0-9]+ms$")
        def attempt(epoch,touch_ms,check_ms,gap_ms=1000):
            now[0]+=gap_ms*1_000_000
            tap=TouchIntent(now[0])
            activated=tap.stamp+touch_ms*1_000_000
            now[0]=activated
            helper._apply(state(epoch,epoch,activated))
            now[0]=activated+check_ms*1_000_000
            return helper.show_automatic(epoch,activated,tap,target[0],target,0)
        mark=len(logs)
        self.assertTrue(attempt(1,214,38))
        new=[m for m in logs[mark:] if "auto" in m and "touch=" in m]
        self.assertEqual(new,["Системна клавіатура: auto show touch=214ms check=38ms"])
        helper.hide()
        # Time refusals are measured too; a show does not rate-limit them.
        mark=len(logs)
        self.assertFalse(attempt(2,600,20))
        self.assertEqual(logs[mark:],["Системна клавіатура: auto touch-expired touch=600ms check=20ms"])
        mark=len(logs)
        self.assertFalse(attempt(3,100,450))
        self.assertEqual(logs[mark:],["Системна клавіатура: auto check-expired touch=100ms check=450ms"])
        # Same rate limit as refusals: 5 s per decision word.
        mark=len(logs)
        self.assertFalse(attempt(4,700,10,gap_ms=1000))
        self.assertEqual(logs[mark:],[])
        self.assertFalse(attempt(5,700,10,gap_ms=6000))
        self.assertEqual(len(logs)-mark,1)
        for message in logs:
            if "touch=" in message:
                self.assertRegex(message,pattern)
                for forbidden in ("google-chrome","999999","768","1024"):
                    self.assertNotIn(forbidden,message)

    def test_context_and_menu(self):
        class Executor:
            def submit(self,fn,*args):fn(*args)
        now=[1_000_000_000]
        tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        helper._socket=Mock()
        helper._write_frame=lambda line: True
        launcher=SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree())
        observer=WindowObserver(launcher,Executor(),SimpleNamespace(),None,external_keyboard=helper)
        try:
            helper._apply(dict(v=3,type="ready"))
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
            self.assertFalse(helper.visible) # missing activation stamp: manual only
            now[0]+=100_000_000; tap[0]=TouchIntent(now[0]-10)
            observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
            helper._apply(state(6,5,now[0]-1))
            self.app.processEvents()
            self.assertFalse(helper.visible) # focus learned after activate
            now[0]+=100_000_000; tap[0]=TouchIntent(now[0]) # tap in A
            now[0]+=10_000_000
            launcher.checked_tree=lambda:tree(10)
            observer.external_focus_observed(("focus",external_focus_details(tree(10))[0]))
            now[0]+=10_000_000
            helper._apply(state(7,6,now[0]))
            self.app.processEvents()
            self.assertFalse(helper.visible) # A tap cannot open autofocus in B
            now[0]+=10_000_000; tap[0]=TouchIntent(now[0])
            helper._apply(state(8,7,now[0]))
            self.app.processEvents()
            self.assertTrue(helper.visible) # fresh tap after B gained focus

        finally:
            helper.stop()
            observer.stopped=True

    def tapped(self):
        """Page focused its field by itself; the keyboard stayed hidden."""
        class Executor:
            def submit(self,fn,*args):fn(*args)
        env=SimpleNamespace(now=1_000_000_000,touch=None,tap=None,tree=tree())
        directory=self.enterContext(tempfile.TemporaryDirectory())
        helper=ExternalKeyboard(clock=lambda:env.now,touch_reader=lambda:env.touch,
                                tap_reader=lambda:env.tap,tap_dir=directory)
        helper._socket=Mock()
        helper._write_frame=lambda line:True
        launcher=SimpleNamespace(clock=lambda:env.now/1e9,checked_tree=lambda:env.tree)
        observer=WindowObserver(launcher,Executor(),SimpleNamespace(),None,external_keyboard=helper)
        def finish():
            helper.stop(); observer.stopped=True
        self.addCleanup(finish)
        helper._apply(dict(v=3,type="ready"))
        helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
        env.now+=3_000_000_000
        helper._apply(state(1,1,env.now))
        self.app.processEvents()
        self.assertFalse(helper.visible)
        def tap(settle=True):
            env.now+=1_000_000_000
            env.touch,env.tap=TouchIntent(env.now+7_000_000),TapIntent(env.now)  # as measured
            env.now+=90_000_000
            helper._tap_changed()
            if settle:self.settle(env,helper)
        env.helper,env.make_tap,env.directory=helper,tap,directory
        return env

    def settle(self,env,helper):
        self.assertTrue(helper._tap_settle.isActive())
        helper._tap_settle.stop()
        env.now+=350_000_000
        helper._tap_settled()
        self.app.processEvents()

    def test_tap_into_already_focused_field_shows(self):
        env=self.tapped()
        env.make_tap()
        self.assertTrue(env.helper.visible)
        env.helper.hide()
        env.helper._tap_changed()  # the same tap is never used twice
        self.assertFalse(env.helper._tap_settle.isActive())
        env.make_tap()  # and the field can be reopened after the hide key
        self.assertTrue(env.helper.visible)

    def test_tap_outside_scroll_or_other_window_does_not_show(self):
        env=self.tapped(); helper=env.helper
        env.make_tap(False)
        helper._apply(state(2,2,active=False))  # page took focus away
        self.settle(env,helper)
        self.assertFalse(helper.visible)
        helper._apply(state(3,3,env.now))
        env.make_tap(False)
        env.touch=TouchIntent(env.now+1)  # next contact began
        self.settle(env,helper)
        self.assertFalse(helper.visible)
        env.make_tap(False)
        env.tree=tree(10)
        self.settle(env,helper)
        self.assertFalse(helper.visible)

    def test_tap_is_ignored_while_blocked_or_without_a_field(self):
        env=self.tapped(); helper=env.helper
        helper.set_allowed(False)
        env.make_tap(False)
        self.assertFalse(helper._tap_settle.isActive())
        helper.set_allowed(True)
        helper._tap_changed()  # tapped before the overlay closed
        self.assertFalse(helper._tap_settle.isActive())
        helper._apply(state(2,2,active=False))
        env.make_tap(False)
        self.assertFalse(helper._tap_settle.isActive())

    def test_tap_directory_is_watched_while_a_field_is_active(self):
        env=self.tapped()
        seen=QSignalSpy(env.helper._tap_watch.directoryChanged)
        (Path(env.directory)/"tap").write_text("1\n")
        self.assertTrue(seen.count() or seen.wait(2000))

    def test_029zh_hide_menu_recovers_stale_focus(self):
        class Executor:
            def submit(self,fn,*args):fn(*args)
        now=[1_000_000_000]
        current=[9]
        tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        helper._socket=Mock()
        writes=[]
        helper._write_frame=lambda line:writes.append(json.loads(line)) or True
        launcher=SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree(current[0]))
        observer=WindowObserver(launcher,Executor(),SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop)
        self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"))
        helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree(9))[0]))
        now[0]+=100_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(1,1,now[0]));self.app.processEvents()
        self.assertTrue(helper.visible)
        now[0]+=100_000_000;tap[0]=TouchIntent(now[0])
        helper.hide()
        self.assertEqual(writes[-1]["con"],0)
        helper._apply(state(2,2,now[0]));self.app.processEvents()
        self.assertFalse(helper.visible) # own hide tap cannot reopen
        # The compositor is now in B, but cached A survived a missing event.
        current[0]=10
        now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(3,3,now[0]));self.app.processEvents()
        self.assertFalse(helper.visible) # no automatic authorization across identities
        observer.request_external_toggle(None);self.app.processEvents()
        self.assertTrue(helper.visible) # explicit Menu + fresh GET_TREE must recover
        self.assertEqual(observer.external_focus,external_focus_details(tree(10))[0])
        self.assertEqual(writes[-1]["con"],10)
        helper.hide()
        now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(4,4,now[0]));self.app.processEvents()
        self.assertTrue(helper.visible)

    def test_029zh_cancelled_auto_and_menu_release_gates(self):
        from concurrent.futures import Future
        class Executor:
            def __init__(self):self.cancel=False
            def submit(self,fn,*args):
                f=Future()
                if self.cancel:f.cancel()
                else:fn(*args);f.set_result(None)
                return f
        now=[1_000_000_000];tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        helper._socket=Mock();helper._write_frame=lambda line:True
        executor=Executor()
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=tree),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop)
        self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"));helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
        now[0]+=100_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(1,1,now[0]));self.app.processEvents()
        self.assertTrue(helper.visible);helper.hide()
        executor.cancel=True
        now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(2,2,now[0]));self.app.processEvents()
        self.assertFalse(observer._auto_inflight)
        self.assertIsNone(observer.external_pending)
        observer.request_external_toggle(None);self.app.processEvents()
        self.assertIsNone(observer.external_pending)
        executor.cancel=False
        now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(3,3,now[0]));self.app.processEvents()
        self.assertTrue(helper.visible)

    def test_029zh_manual_recovers_without_activation_and_keeps_notice_gate(self):
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,fn,*args):self.queue.append(lambda:fn(*args))
            def run(self):self.queue.pop(0)()
        now=[1_000_000_000]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock();helper._write_frame=lambda line:True
        current=[9];executor=Executor()
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree(current[0])),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop)
        self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"));helper._apply(state(1,1))
        helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree(9))[0]))
        self.assertTrue(helper.show_manual(observer.external_focus))
        helper.hide()
        current[0]=10
        observer.request_external_toggle(None)
        executor.run();self.app.processEvents()
        self.assertTrue(helper.visible)
        self.assertEqual(helper._target,external_focus_details(tree(10))[0])
        helper.hide()
        observer.request_external_toggle(None)
        executor.run()  # queued result, but focus event arrives before delivery
        current[0]=9
        observer.external_focus_observed(("focus",external_focus_details(tree(9))[0]))
        self.app.processEvents()
        self.assertFalse(helper.visible)
        observer.request_external_toggle(None)
        executor.run();self.app.processEvents()
        self.assertTrue(helper.visible)

    def test_029zh_obsolete_auto_completion_keeps_new_token(self):
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,fn,*args):self.queue.append(lambda:fn(*args))
            def run(self):self.queue.pop(0)()
        now=[1_000_000_000];tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        helper._socket=Mock();helper._write_frame=lambda line:True
        executor=Executor()
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=tree),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop);self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"));helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
        now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(1,1,now[0]))
        old=observer._auto_inflight
        observer.invalidate_external()
        self.assertIsNone(observer._auto_inflight)
        now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(2,2,now[0]))
        latest=observer._auto_inflight
        self.assertNotEqual(old,latest)
        executor.run();self.app.processEvents()
        self.assertEqual(observer._auto_inflight,latest)
        self.assertFalse(helper.visible)
        executor.run();self.app.processEvents()
        self.assertIsNone(observer._auto_inflight)
        self.assertTrue(helper.visible)

    def test_029zh3_new_context_supersedes_queued_or_running_auto(self):
        from concurrent.futures import Future
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,job):
                future=Future()
                self.queue.append((future,job))
                return future
            def run(self):
                future,job=self.queue.pop(0)
                if future.running() or future.set_running_or_notify_cancel():
                    job();future.set_result(None)
        for running in (False,True):
            with self.subTest(running=running):
                now=[1_000_000_000];tap=[None];reads=[]
                helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
                helper._socket=Mock();helper._write_frame=lambda line:True
                executor=Executor()
                def checked_tree():reads.append(True);return tree()
                observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=checked_tree),
                                        executor,SimpleNamespace(),None,external_keyboard=helper)
                try:
                    helper._apply(dict(v=3,type="ready"));helper.set_allowed(True)
                    observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
                    now[0]+=100_000_000;tap[0]=TouchIntent(now[0])
                    helper._apply(state(1,1,now[0]))
                    first=observer._show_future
                    old=observer._auto_inflight
                    if running:first.set_running_or_notify_cancel()
                    # Single worker occupied: neither confirmation delivered yet.
                    now[0]+=1_000_000
                    helper._apply(state(2,2,active=False))
                    self.assertIsNone(observer._auto_inflight)
                    self.assertIsNone(observer.external_pending)
                    self.assertEqual(first.cancelled(),not running)
                    now[0]+=1_000_000
                    helper._apply(state(3,3,now[0]))
                    latest=observer._auto_inflight
                    self.assertIsNotNone(latest)
                    self.assertNotEqual(old,latest)
                    self.assertEqual(observer.external_pending_kind,"auto")
                    self.assertEqual(len(executor.queue),2)
                    self.assertFalse(helper.visible)
                    executor.run();self.app.processEvents()
                    self.assertEqual(observer._auto_inflight,latest)
                    self.assertFalse(helper.visible)
                    executor.run();self.app.processEvents()
                    self.assertTrue(helper.visible)
                    self.assertEqual(len(reads),2 if running else 1)
                    self.assertIsNone(observer._auto_inflight)
                    self.assertIsNone(observer.external_pending)
                finally:
                    observer.stopped=True;helper.stop()

    def test_029zh3_context_cancellation_preserves_menu_and_touch_floor(self):
        from concurrent.futures import Future
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,job):
                f=Future();self.queue.append((f,job));return f
            def run(self):
                f,job=self.queue.pop(0)
                if f.set_running_or_notify_cancel():job();f.set_result(None)
        now=[1_000_000_000];tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        helper._socket=Mock();helper._write_frame=lambda line:True
        executor=Executor()
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=tree),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop);self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"));helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
        now[0]+=100_000_000;tap[0]=TouchIntent(now[0])
        helper._apply(state(1,1,now[0]));executor.run();self.app.processEvents()
        self.assertTrue(helper.visible)
        now[0]+=100_000_000;tap[0]=TouchIntent(now[0]);helper.hide()
        helper._apply(state(2,2,now[0]))
        helper._apply(state(3,3,active=False))
        helper._apply(state(4,4,now[0]))
        while executor.queue:executor.run();self.app.processEvents()
        self.assertFalse(helper.visible) # own hide tap remains consumed
        observer.request_external_toggle(None)
        menu=observer.external_pending
        future=observer._show_future
        helper._apply(state(5,5,active=False))
        helper._apply(state(6,6,now[0]))
        self.assertEqual(observer.external_pending,menu)
        self.assertFalse(future.cancelled())
        executor.run();self.app.processEvents()
        self.assertTrue(helper.visible)

    def test_029zh_late_notice_cannot_relock_menu(self):
        class Executor:
            def submit(self,fn,*args):fn(*args)
        now=[1_000_000_000]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock();helper._write_frame=lambda line:True
        current=[10]
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree(current[0])),
                                Executor(),SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop);self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"));helper._apply(state(1,1))
        helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree(9))[0]))
        self.assertTrue(helper.show_manual(observer.external_focus))
        helper.hide()
        # Synthetic out-of-order delivery: the watcher has already counted
        # both notices. An old callback must not restore A or reopen the gate.
        observer._focus_notice=3
        observer.external_focus_observed(("focus",external_focus_details(tree(10))[0],3))
        observer.external_focus_observed(("focus",external_focus_details(tree(9))[0],2))
        observer.request_external_toggle(None);self.app.processEvents()
        self.assertTrue(helper.visible)
        self.assertEqual(observer._processed_notice,3)
        self.assertEqual(helper._target,external_focus_details(tree(10))[0])

    def test_029zh_failed_submission_releases_show_gates(self):
        from concurrent.futures import Future
        class Executor:
            mode="normal"
            def submit(self,fn,*args):
                if self.mode=="raise":raise RuntimeError("synthetic executor failure")
                f=Future()
                if self.mode=="failed":f.set_exception(RuntimeError("synthetic worker failure"))
                else:fn(*args);f.set_result(None)
                return f
        now=[1_000_000_000];tap=[None]
        helper=ExternalKeyboard(clock=lambda:now[0],touch_reader=lambda:tap[0])
        helper._socket=Mock();helper._write_frame=lambda line:True
        executor=Executor()
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=tree),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop);self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"));helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
        serial=1
        for mode in ("raise","failed"):
            with self.subTest(mode=mode):
                executor.mode=mode
                now[0]+=150_000_000;tap[0]=TouchIntent(now[0])
                helper._apply(state(serial,serial,now[0]));serial+=1
                self.app.processEvents()
                self.assertFalse(helper.visible)
                self.assertIsNone(observer._auto_inflight)
                self.assertIsNone(observer.external_pending)
                observer.request_external_toggle(None);self.app.processEvents()
                self.assertFalse(helper.visible)
                self.assertIsNone(observer.external_pending)
                self.assertIsNone(observer.external_pending_kind)
                executor.mode="normal"
                observer.request_external_toggle(None);self.app.processEvents()
                self.assertTrue(helper.visible)
                helper.hide()

    def test_029zh_refusal_diagnostics_bounded_and_no_payload(self):
        now=[1_000_000_000];logs=[]
        helper=ExternalKeyboard(clock=lambda:now[0],log=logs.append)
        helper._socket=Mock();helper._write_frame=lambda line:True
        self.addCleanup(helper.stop)
        helper._apply(dict(v=3,type="ready"));helper._apply(state(1,1))
        helper.set_allowed(True)
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=tree),
                                Mock(),SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(setattr,observer,"stopped",True)
        observer._focus_notice=1
        for _ in range(20):
            observer.request_external_toggle(None)
            observer.request_external_auto((1,now[0]))
        self.assertEqual(logs.count("Системна клавіатура: menu notice"),1)
        self.assertEqual(logs.count("Системна клавіатура: auto notice"),1)
        now[0]+=5_000_000_000
        observer.request_external_toggle(None)
        self.assertEqual(logs.count("Системна клавіатура: menu notice"),2)
        self.assertTrue(all(line.split()[-1] in ("blocked","notice") for line in logs))

    def _own_touch_fixture(self):
        now=[1_000_000_000]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock()
        helper._write_frame=lambda line:True
        self.addCleanup(helper.stop)
        target=external_focus_details(tree())
        helper._apply(dict(v=3,type="ready"))
        helper._apply(state(1,1))
        helper.set_allowed(True)
        self.assertTrue(helper.show_manual(target[0]))
        return helper,now,target

    def _check_old_then_fresh_touch(self, helper, now, target, tap):
        now[0]+=100_000_000
        helper._apply(state(2,2,now[0]))
        self.assertFalse(helper.visible)
        self.assertFalse(helper.show_automatic(2,now[0],tap,target[0],target,0))
        self.assertFalse(helper.visible)
        # Another IM activation after a genuine new tap in the same window.
        now[0]+=100_000_000
        fresh=TouchIntent(now[0])
        helper._apply(state(3,3,now[0]))
        self.assertTrue(helper.show_automatic(3,now[0],fresh,target[0],target,0))
        self.assertTrue(helper.visible)

    def test_029ye1_hide_consumes_own_touch(self):
        helper,now,target=self._own_touch_fixture()
        now[0]+=100_000_000
        tap=TouchIntent(now[0])
        self.assertGreater(tap.stamp,helper._touch_floor)
        helper.hide()
        self.assertEqual(helper._touch_floor,tap.stamp)
        self.assertFalse(helper.visible)
        now[0]+=10_000_000
        helper.hide() # Already hidden: must not consume later taps.
        self.assertEqual(helper._touch_floor,tap.stamp)
        self._check_old_then_fresh_touch(helper,now,target,tap)

    def test_029ye1_enter_consumes_own_touch_before_im_feedback(self):
        helper,now,target=self._own_touch_fixture()
        now[0]+=100_000_000
        tap=TouchIntent(now[0])
        self.assertGreater(tap.stamp,helper._touch_floor)
        self.assertTrue(helper.send("enter",""))
        # Verify send itself, independently of hide during IM feedback.
        self.assertEqual(helper._touch_floor,tap.stamp)
        self.assertIsNotNone(helper._pending)
        self._check_old_then_fresh_touch(helper,now,target,tap)

    def test_029ye1_queued_and_refused_commands_consume_own_touch(self):
        helper,now,target=self._own_touch_fixture()
        for action,value,accepted in (("text","x",True),("text","y",True),("text","",False)):
            now[0]+=10_000_000
            self.assertGreater(now[0],helper._touch_floor)
            self.assertEqual(helper.send(action,value),accepted)
            self.assertEqual(helper._touch_floor,now[0])
        self.assertEqual(len(helper._queue),1)

    def test_authorization_race_and_restricted_inactive(self):
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,fn,*args):self.queue.append(lambda:fn(*args))
            def run(self):
                self.queue.pop(0)()
        now=[1_000_000_000]
        writes=[]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock()
        helper._write_frame=lambda line:(writes.append(json.loads(line)) or True)
        current=[9]
        launcher=SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree(current[0]))
        executor=Executor()
        observer=WindowObserver(launcher,executor,SimpleNamespace(),None,external_keyboard=helper)
        def focus(n):
            current[0]=n
            observer.external_focus_observed(("focus",external_focus_details(tree(n))[0]))
        def menu():
            observer.request_external_toggle(None)
            executor.run()
            self.app.processEvents()
        def ask():
            ticket=helper._pending[0]
            helper._apply(dict(v=3,type="check",ticket=ticket))
            return ticket
        def allows():
            return [x for x in writes if x["op"]=="allow"]
        try:
            helper._apply(dict(v=3,type="ready"))
            helper._apply(state(0,0,active=False))
            helper.set_allowed(True)
            focus(9);menu()
            self.assertTrue(helper.visible)
            self.assertTrue(helper.send("text","x"))
            ask()
            executor.run() # GET_TREE A completed, queued GUI result
            focus(10) # switch before GUI confirmation
            self.app.processEvents()
            self.assertFalse(allows())
            self.assertFalse(helper.visible)
            menu()
            self.assertTrue(helper.send("text","y"))
            ask()
            current[0]=9 # compositor changed before focus event arrived
            executor.run();self.app.processEvents()
            self.assertFalse(allows())
            self.assertFalse(helper.visible)
            focus(9);menu()
            self.assertTrue(helper.send("text","z"))
            ask()
            executor.run();self.app.processEvents()
            self.assertEqual(len(allows()),1)
            helper._apply(dict(v=3,type="accepted",ticket=helper._pending[0]))
            # New active password context, followed by deactivation while
            # the command is waiting for its fresh focus confirmation.
            helper._apply(state(1,1,purpose=8))
            menu()
            self.assertTrue(helper.visible)
            self.assertTrue(helper.send("text","x"))
            ask()
            helper._apply(state(2,2,active=False))
            executor.run();self.app.processEvents()
            self.assertEqual(len(allows()),1)
            self.assertFalse(helper.visible)
            menu()
            self.assertFalse(helper.visible) # no inactive fallback after password
            self.assertFalse(helper.send("text","x"))
            helper._apply(state(3,3,purpose=0))
            menu()
            self.assertTrue(helper.visible)
            self.assertTrue(helper.send("text","q"))
            ask()
            helper._apply(state(4,3,purpose=0)) # serial changes within epoch
            executor.run();self.app.processEvents()
            self.assertEqual(len(allows()),1)
        finally:
            observer.stopped=True
            helper.stop()

    def _fifo(self):
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,fn,*args):self.queue.append(lambda:fn(*args))
            def run(self):self.queue.pop(0)()
        now=[1_000_000_000]
        writes=[]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock()
        helper._write_frame=lambda line:writes.append(json.loads(line)) or True
        executor=Executor()
        current=[9]
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=lambda:tree(current[0])),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        helper._apply(dict(v=3,type="ready"))
        helper._apply(state(1,1))
        helper.set_allowed(True)
        def focus(n):
            current[0]=n
            observer.external_focus_observed(("focus",external_focus_details(tree(n))[0]))
        def show():
            observer.request_external_toggle(None)
            executor.run();self.app.processEvents()
            self.assertTrue(helper.visible)
        focus(9);show()
        self.addCleanup(helper.stop)
        self.addCleanup(setattr,observer,"stopped",True)
        def accept():
            pending=helper._pending
            helper._apply(dict(v=3,type="check",ticket=pending[0]))
            executor.run();self.app.processEvents()
            self.assertEqual(writes[-1]["op"],"allow")
            self.assertEqual(writes[-1]["ticket"],pending[0])
            self.assertEqual(writes[-1]["serial"],pending[2])
            helper._apply(dict(v=3,type="accepted",ticket=pending[0]))
        return helper,writes,focus,show,accept,executor

    def test_029z_cursor_batch_and_serial(self):
        helper,writes,focus,show,accept,executor=self._fifo()
        for bad in (0,-1,33,True,1.5):
            self.assertFalse(helper.send("cursor","→",False,False,bad))
        self.assertFalse(helper.send("text","x",False,False,2))
        self.assertTrue(helper.send("cursor","→",False,False,32))
        for count in (2,3):
            self.assertTrue(helper.send("cursor","←",False,False,count))
        accept()
        QTest.qWait(120)  # settle pause of an active IM without feedback
        self.assertEqual([x["repeat"] for x in writes if x["op"]=="key"],[32,5])
        self.assertEqual(sum(x["op"]=="allow" for x in writes),1)
        self.assertTrue(helper.send("cursor","→",False,False,4))
        accept()
        helper._apply(state(2,1))
        self.app.processEvents()
        # Ordinary serial feedback keeps the series; it is sent with the
        # new serial and still needs its own check/allow.
        self.assertFalse(helper._queue)
        self.assertEqual([(x["repeat"],x["serial"]) for x in writes if x["op"]=="key"],
                         [(32,1),(5,1),(4,2)])
        accept()
        self.assertFalse(helper._pending)
        for serial,purpose in ((3,8),(4,9)):
            helper._apply(state(serial,serial-1,purpose=purpose))
            show()
            self.assertFalse(helper.send("cursor","↑",False,False,2))
            self.assertTrue(helper.send("cursor","←",False,False,2))
            accept()

    def test_029z2_cursor_series_survive_async_serial_feedback(self):
        # Active clients (Chrome) answer an accepted series with
        # surrounding_text+done: a new serial in the same epoch/context.
        # Neither ordering may drop queued cursor series or show "busy".
        for early_state in (False, True):
            helper,writes,focus,show,accept,executor=self._fifo()
            self.assertTrue(helper.send("cursor","→",False,False,3))
            self.assertTrue(helper.send("cursor","←",False,False,2))
            accept()
            if early_state:
                helper._apply(state(2,1))        # done before the drain timer
            else:
                self.app.processEvents()          # the next series must wait...
                self.assertEqual(sum(x["op"]=="key" for x in writes),1)
                self.assertTrue(helper._queue)
                helper._apply(state(2,1))        # ...for the real feedback
            self.app.processEvents()
            keys=[x for x in writes if x["op"]=="key"]
            self.assertEqual([(x["repeat"],x["serial"]) for x in keys],[(3,1),(2,2)])
            self.assertFalse(helper.inputBusy)
            self.assertIsNotNone(helper._pending)
            # A new series still needs its own check/allow before any key.
            self.assertEqual(sum(x["op"]=="allow" for x in writes),1)
            accept()
            self.assertEqual(sum(x["op"]=="allow" for x in writes),2)
            helper.stop()

    def test_029z2_context_change_still_drops_cursor_queue(self):
        helper,writes,focus,show,accept,executor=self._fifo()
        self.assertTrue(helper.send("cursor","→",False,False,3))
        self.assertTrue(helper.send("cursor","←",False,False,2))
        accept()
        helper._apply(state(2,2))                # new epoch: hide() clears all
        self.app.processEvents()
        self.assertEqual(sum(x["op"]=="key" for x in writes),1)
        self.assertFalse(helper._queue)
        helper.stop()

    def _overlapping_checks(self):
        class Executor:
            def __init__(self):self.queue=[]
            def submit(self,fn,*args):self.queue.append(lambda:fn(*args))
            def run(self):self.queue.pop(0)()
        now=[1_000_000_000]
        helper=ExternalKeyboard(clock=lambda:now[0])
        helper._socket=Mock()
        writes=[]
        helper._write_frame=lambda line:writes.append(json.loads(line)) or True
        executor=Executor()
        current=[9]
        def checked_tree():return tree(current[0])
        observer=WindowObserver(SimpleNamespace(clock=lambda:now[0]/1e9,checked_tree=checked_tree),
                                executor,SimpleNamespace(),None,external_keyboard=helper)
        self.addCleanup(helper.stop)
        self.addCleanup(setattr,observer,"stopped",True)
        helper._apply(dict(v=3,type="ready"))
        helper._apply(state(1,1))
        helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree())[0]))
        self.assertTrue(helper.show_manual(observer.external_focus))
        def ask(serial):
            if serial!=1:
                helper._apply(state(serial,1))
            self.assertTrue(helper.send("text","x"))
            pending=helper._pending
            helper._apply(dict(v=3,type="check",ticket=pending[0]))
            return pending
        def run():
            executor.run()
            self.app.processEvents()
        return helper,observer,executor,writes,ask,run,current,now

    def test_029e_serial_feedback_queues_fresh_check_without_hide(self):
        helper,observer,executor,writes,ask,run,_,_=self._overlapping_checks()
        with patch.object(helper,"hide",wraps=helper.hide) as hide:
            first=ask(1)
            second=ask(2)
            self.assertTrue(helper.visible)
            self.assertEqual(len(executor.queue),1)
            self.assertEqual(observer._input_check_next[0],second)
            run()
            self.assertTrue(helper.visible)
            self.assertEqual(len(executor.queue),1)
            self.assertFalse(any(w["op"]=="allow" for w in writes))
            run()
            self.assertEqual([w["ticket"] for w in writes if w["op"]=="allow"],[second[0]])
            self.assertNotEqual(first,second)
            hide.assert_not_called()

    def test_029e_busy_keeps_only_latest_check(self):
        helper,observer,executor,writes,ask,run,_,_=self._overlapping_checks()
        with patch.object(helper,"hide",wraps=helper.hide) as hide:
            for serial in range(1,5):
                latest=ask(serial)
            self.assertEqual(len(executor.queue),1)
            self.assertEqual(observer._input_check_next[0],latest)
            run()
            self.assertEqual(len(executor.queue),1)
            run()
            self.assertFalse(executor.queue)
            self.assertEqual([w["ticket"] for w in writes if w["op"]=="allow"],[latest[0]])
            self.assertTrue(helper.visible)
            hide.assert_not_called()

    def test_029e_stale_queued_check_does_not_hide_new_panel(self):
        helper,observer,executor,writes,ask,run,current,_=self._overlapping_checks()
        ask(1);ask(2)
        current[0]=10
        observer.external_focus_observed(("focus",external_focus_details(tree(10))[0]))
        self.assertFalse(helper.visible) # legitimate focus invalidation
        self.assertTrue(helper.show_manual(observer.external_focus))
        with patch.object(helper,"hide",wraps=helper.hide) as hide:
            run()
            self.assertTrue(helper.visible)
            self.assertFalse(executor.queue)
            self.assertFalse(any(w["op"]=="allow" for w in writes))
            hide.assert_not_called()

    def test_029e_queued_check_revalidates_notice_block_and_deadline(self):
        for reason in ("notice","blocked","stopped","deadline"):
            with self.subTest(reason=reason):
                helper,observer,executor,writes,ask,run,_,now=self._overlapping_checks()
                ask(1);ask(2)
                if reason=="notice":observer._focus_notice+=1
                elif reason=="blocked":observer.osk_blocked=True
                elif reason=="stopped":observer.stopped=True
                run()
                if reason=="deadline":
                    self.assertEqual(len(executor.queue),1)
                    now[0]+=300_000_001
                    run()
                    self.assertFalse(helper.visible)
                self.assertFalse(executor.queue)
                self.assertFalse(any(w["op"]=="allow" for w in writes))

    def test_029e_waiting_does_not_extend_original_deadline(self):
        helper,observer,executor,writes,ask,run,_,now=self._overlapping_checks()
        ask(1);ask(2)
        now[0]+=200_000_000
        run()
        self.assertEqual(len(executor.queue),1)
        self.assertTrue(helper.visible)
        now[0]+=100_000_001
        run()
        self.assertFalse(helper.visible)
        self.assertFalse(any(w["op"]=="allow" for w in writes))

    def test_029e_apply_stops_after_hide_fault(self):
        for next_state in (state(2,2,123),state(2,1,purpose=8)):
            with self.subTest(next_state=next_state):
                helper=ExternalKeyboard(clock=lambda:1_000_000_000,log=lambda _:None)
                helper._socket=Mock()
                helper._apply(dict(v=3,type="ready"))
                helper._apply(state(1,1))
                helper.set_allowed(True)
                self.addCleanup(helper.stop)
                changed=QSignalSpy(helper.changed)
                context=QSignalSpy(helper.contextChanged)
                activation=QSignalSpy(helper.activationRequested)
                with patch.object(helper,"hide",side_effect=helper._fault):
                    helper._apply(next_state)
                # The fault itself emits one cleanup notification; _apply
                # must not emit additional changes or resurrect old state.
                self.assertEqual(changed.count(),1)
                self.assertEqual(context.count(),1)
                self.assertEqual(activation.count(),0)
                self.assertIsNone(helper._state)
                self.assertIsNone(helper._socket)
                self.assertFalse(helper._ready_seen)

    def test_029d2_ten_rapid_keys_with_serial_feedback(self):
        helper,writes,focus,show,accept,executor=self._fifo()
        letters="абвгдеєжзи"
        for c in letters:self.assertTrue(helper.send("text",c))
        self.assertEqual(len(helper._queue),9)
        self.assertEqual(len([x for x in writes if x["op"]=="text"]),1)
        for i in range(10):
            self.assertEqual(helper._pending[2],i+1)
            accept()
            # Same epoch; normal surrounding_text/done feedback after ACK.
            helper._apply(state(i+2,1))
            if i<9:
                for _ in range(30):
                    if helper._pending is not None:break
                    QTest.qWait(5)
                self.assertIsNotNone(helper._pending)
        commands=[x for x in writes if x["op"]=="text"]
        self.assertEqual("".join(bytes.fromhex(c["hex"]).decode() for c in commands),letters)
        self.assertEqual([x["ticket"] for x in commands],list(range(1,11)))
        self.assertEqual(len([x for x in writes if x["op"]=="allow"]),10)
        self.assertFalse(helper._queue)
        self.assertIsNone(helper._pending)

    def test_029d2_focus_change_mid_queue_drops_successors(self):
        helper,writes,focus,show,accept,executor=self._fifo()
        for c in "abcd":self.assertTrue(helper.send("text",c))
        accept()
        focus(10) # before the drain timer can run
        self.assertFalse(helper.visible)
        self.assertFalse(helper._queue)
        self.assertIsNone(helper._pending)
        show()
        self.assertTrue(helper.send("text","z"))
        accept();QTest.qWait(30)
        commands=[x for x in writes if x["op"]=="text"]
        self.assertEqual([(x["con"],bytes.fromhex(x["hex"]).decode()) for x in commands],[(9,"a"),(10,"z")])

    def test_029d2_overflow_and_sensitive_single_command(self):
        helper,writes,focus,show,accept,executor=self._fifo()
        for _ in range(MAX_QUEUED+1):self.assertTrue(helper.send("text","x"))
        self.assertEqual(len(helper._queue),MAX_QUEUED)
        self.assertFalse(helper.send("text","y"))
        self.assertTrue(helper.inputBusy)
        self.assertFalse(helper.send("text","z"))
        self.assertEqual(len(helper._queue),MAX_QUEUED)
        helper.hide()
        self.assertFalse(helper.inputBusy)
        self.assertFalse(helper._queue)
        for serial,purpose in ((2,8),(3,9),(4,13)):
            helper._apply(state(serial,serial,purpose=purpose))
            show()
            self.assertTrue(helper.send("text","x"))
            self.assertFalse(helper.send("text","y"))
            self.assertTrue(helper.inputBusy)
            self.assertFalse(helper._queue)
            helper.hide()

    def test_029d2_all_invalidations_drop_backlog(self):
        for reason in ("hide","not_allowed","epoch","serial","purpose","hint","ipc","fallback","rejected"):
            with self.subTest(reason=reason):
                helper,writes,focus,show,accept,executor=self._fifo()
                self.assertTrue(helper.send("text","x"))
                self.assertTrue(helper.send("text","y"))
                ticket=helper._pending[0]
                if reason=="hide":helper.hide()
                elif reason=="not_allowed":helper.set_allowed(False)
                elif reason=="epoch":helper._apply(state(2,2))
                elif reason=="serial":helper._apply(state(2,1))
                elif reason=="purpose":helper._apply(state(2,1,purpose=8))
                elif reason=="hint":helper._apply(dict(state(2,1),hint=128))
                elif reason=="ipc":helper._abort_connection()
                elif reason=="fallback":helper.set_fallback("qterminal")
                else:helper._apply(dict(v=3,type="rejected",ticket=ticket))
                self.assertFalse(helper._queue)
                self.assertIsNone(helper._pending)
                if helper._ready_seen:helper._apply(dict(v=3,type="accepted",ticket=ticket))
                QTest.qWait(25)
                self.assertEqual(len([x for x in writes if x["op"]=="text"]),1)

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
