# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from back_button import (Focus, Gesture, PREFIX, close_focused, decode, modal_blocked,
                         protected, safe_process, snapshot)
from runtime_lock import acquire_lock


def window(ident=31, pid=4567, app='qterminal', focused=True):
    return dict(type='con', id=ident, pid=pid, app_id=app, focused=focused, nodes=[])


def tree(*windows, workspace='Термінал'):
    return dict(type='root', nodes=[dict(type='workspace', name=workspace, nodes=list(windows))])


class GestureTests(unittest.TestCase):
    def setUp(self):
        self.target = snapshot(tree(window()))
        self.g = Gesture()

    def test_short_and_threshold(self):
        for elapsed in (0, .1, 1.499):
            self.g.press(10, self.target)
            self.assertEqual(self.g.release(10+elapsed, self.target), 'short')
        self.g.press(10, self.target)
        self.assertEqual(decode(self.g.release(11.5, self.target), 11.5), (31,4567))
        self.assertIsNone(self.g.release(12, self.target))

    def test_duplicate_press_and_missing_release(self):
        self.g.press(10, self.target)
        self.g.press(11, self.target)
        self.assertEqual(self.g.release(11.5, self.target), 'short')
        self.g.press(20, self.target)
        self.assertIsNone(self.g.release(31, self.target))
        self.g.press(40, self.target)
        self.g.press(51, self.target)
        self.assertEqual(self.g.release(51.1, self.target), 'short')

    def test_changed_focus_or_modal_cancels(self):
        self.g.press(10, self.target)
        self.assertIsNone(self.g.release(12, snapshot(tree(window(32)))))
        self.g.press(10, self.target)
        self.g.cancel()
        self.assertIsNone(self.g.release(12, self.target))
        self.g.press(10, self.target)
        self.assertIsNone(self.g.release(12, snapshot(tree(window()), True)))

    def test_long_home_modal_and_protected_is_short(self):
        for target in (Focus('дім',31,4567,'python3'), snapshot(tree(window()),True),
                       snapshot(tree(window(app='squeekboard'))), Focus('')):
            self.g.press(10,target)
            self.assertEqual(self.g.release(12,target),'short')

    def test_bad_tree_and_notification(self):
        self.assertIsNone(snapshot({}))
        self.assertIsNone(snapshot(tree(window(),window(32))))
        self.assertFalse(snapshot(tree(dict(window(),window_type='notification'))).external)
        self.assertFalse(snapshot(tree(window(pid=True))).external)

    def test_tick_bounds(self):
        for action in ('sklo-back-close:31:1:10000000000', 'sklo-back-close:31:4567:10000000000;kill',
                       'sklo-back-close:31:4567:14000000000', 'sklo-back-close:31:4567:6000000000'):
            self.assertIsNone(decode(action,10))

    def test_protected(self):
        for name in ('/usr/bin/python3.13','sway','sklo-shell','squeekboard','systemd-logind','pipewire','sshd'):
            self.assertTrue(protected(name))
        self.assertFalse(protected('/usr/bin/qterminal'))
        self.assertFalse(safe_process(1))

    def test_modal_lock(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {'XDG_RUNTIME_DIR':tmp,'SWAYSOCK':'/tmp/sway.sock'}):
            self.assertFalse(modal_blocked())
            p=Path(tmp)/'sklo-osk-block.sway.sock'
            fd=acquire_lock(p)
            try:self.assertTrue(modal_blocked())
            finally:os.close(fd)
            self.assertFalse(modal_blocked())
            p.unlink();p.symlink_to('/dev/null')
            self.assertTrue(modal_blocked())


class Child:
    pid=4567
    def __init__(self, owner):self.owner=owner;self.signals=[];self.code=None
    def poll(self):return self.code
    def terminate(self):
        self.signals.append('TERM')
        if self.owner.mode=='term':self.owner.closed=True;self.code=0
    def kill(self):
        self.signals.append('KILL');self.owner.closed=True;self.code=-9


class Launcher:
    def __init__(self,mode='kill',owned=True):
        self.mode=mode;self.closed=False;self.changed=False;self.shared=False;self.fail=False
        self.t=10;self.stopping=threading.Event();self.power_menu_active=False
        self.commands=[];self.home=0;self.foreground_until={'qterminal':99}
        self.child=Child(self);self.children=[self.child] if owned else []
        self.owned={'qterminal':list(self.children)}
    def clock(self):return self.t
    def sleep(self,s):self.t+=s
    def reap(self):pass
    def checked_tree(self):
        if self.fail:return None
        wins=[] if self.closed else [window(32 if self.changed else 31)]
        if self.shared:wins.append(window(33,focused=False))
        return tree(*wins)
    def command(self,c):
        self.commands.append(c)
        if self.mode=='graceful':self.closed=True
        if self.mode=='reject':return False
        return True
    def switch_home(self,**kwargs):self.home+=1;return True


class CloseTests(unittest.TestCase):
    def run_close(self,launcher,programs=None,blocked=lambda:False,process_ok=lambda p:True):
        notes=[]
        result=close_focused(launcher,{'qterminal':{'command':['qterminal']}} if programs is None else programs,
                             PREFIX+'31:4567:10000000000',blocked,notes.append,process_ok)
        self.assertEqual(notes,[] if result is None else [result]);return result

    def test_graceful(self):
        l=Launcher('graceful');self.assertEqual(self.run_close(l),'Програму закрито')
        self.assertEqual(l.commands,['[con_id=31] kill']);self.assertEqual(l.child.signals,[]);self.assertEqual(l.home,1)

    def test_term_and_kill(self):
        for mode,signals in [('term',['TERM']),('kill',['TERM','KILL'])]:
            l=Launcher(mode);self.assertEqual(self.run_close(l),'Програму закрито примусово')
            self.assertEqual(l.child.signals,signals);self.assertGreaterEqual(l.t,12)
            self.assertEqual(l.home,1)

    def test_foreign_shared_never_signal(self):
        for shared,owned in ((False,False),(True,True)):
            l=Launcher(owned=owned);l.shared=shared
            self.assertIn('небезпечне',self.run_close(l));self.assertEqual(l.child.signals,[])
            self.assertEqual(l.commands,['[con_id=31] kill'])

    def test_focus_change_protected_unknown_modal(self):
        l=Launcher();l.changed=True;self.assertIsNone(self.run_close(l));self.assertEqual(l.commands,[])
        for programs,ok,blocked in (({},lambda p:True,lambda:False),
            ({'qterminal':{'command':['python3']}},lambda p:True,lambda:False),
            (None,lambda p:False,lambda:False),(None,lambda p:True,lambda:True)):
            l=Launcher();self.run_close(l,programs,blocked,ok);self.assertEqual(l.commands,[])

    def test_refused_command_and_tree_failure(self):
        l=Launcher('reject');self.assertIn('Не вдалося',self.run_close(l));self.assertEqual(l.home,0)
        l=Launcher();l.fail=True;self.assertIsNone(self.run_close(l));self.assertEqual(l.child.signals,[])

    def test_revalidate_before_escalation(self):
        l=Launcher();calls=[]
        def process_ok(pid):
            calls.append(pid);return len(calls)<3
        self.assertIn('небезпечне',self.run_close(l,process_ok=process_ok));self.assertEqual(l.child.signals,[])


if __name__=='__main__':unittest.main()
