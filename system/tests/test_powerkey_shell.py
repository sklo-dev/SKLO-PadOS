# SPDX-License-Identifier: GPL-2.0-or-later
"""Graphical-session and charge integration tests, with no live devices."""
import importlib.machinery
import importlib.util
import os
from pathlib import Path
import stat
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from contextlib import ExitStack
from unittest.mock import patch, mock_open, Mock

SBIN = Path(__file__).resolve().parents[1] / 'usr/local/sbin'
sys.path.insert(0, str(SBIN))


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace('-', '_') + '_fixture', str(SBIN / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


pk = load('sklo-powerkey')
ch = load('sklo-charge')


class VTTests(unittest.TestCase):
    def test_graphical_and_text_kd_modes_authoritative(self):
        for mode, expected in ((pk.KD_GRAPHICS, True), (pk.KD_TEXT, False)):
            with self.subTest(mode=mode), \
                 patch.object(pk, 'rd', return_value='tty4') as rd, \
                 patch.object(pk.os, 'open', return_value=42) as op, \
                 patch.object(pk.os, 'close') as close, \
                 patch.object(pk.fcntl, 'ioctl', side_effect=lambda fd, req, data, mutate: data.__setitem__(slice(None), struct.pack('i', mode))) as ioctl, \
                 patch.object(pk.subprocess, 'run') as run:
                self.assertEqual(pk.graphical_session(), expected)
                rd.assert_called_once_with(pk.ACTIVE_VT)
                self.assertEqual(op.call_args.args[0], '/dev/tty4')
                self.assertEqual(op.call_args.args[1] & os.O_ACCMODE, os.O_RDONLY)
                self.assertEqual(ioctl.call_args.args[:2], (42, pk.KDGETMODE))
                close.assert_called_once_with(42)
                run.assert_not_called()

    def test_ioctl_failure_falls_back_to_service(self):
        for rc, stdout, expected in ((0,'active\n',True),(3,'inactive\n',False)):
            with self.subTest(rc=rc), \
                 patch.object(pk, 'rd', return_value='tty1'), \
                 patch.object(pk.os, 'open', return_value=42), \
                 patch.object(pk.os, 'close') as close, \
                 patch.object(pk.fcntl, 'ioctl', side_effect=OSError('unavailable')), \
                 patch.object(pk.subprocess, 'run', return_value=SimpleNamespace(returncode=rc,stdout=stdout)) as run:
                self.assertEqual(pk.graphical_session(), expected)
                close.assert_called_once_with(42)
                self.assertEqual(run.call_args.args[0], ['systemctl','is-active','sklo-shell'])

    def test_invalid_active_vt_uses_fgconsole_for_menu(self):
        with patch.object(pk, 'rd', return_value='tty999'), \
             patch.object(pk.subprocess, 'run', return_value=SimpleNamespace(returncode=0,stdout='3\n')):
            self.assertEqual(pk.current_vt(),'3')

    def test_unknown_vt_does_not_probe_guessed_tty1_for_graphics(self):
        menu=pk.Menu()
        def run(args, **kwargs):
            if args == ['fgconsole']:
                return SimpleNamespace(returncode=1,stdout='')
            self.assertEqual(args,['systemctl','is-active','sklo-shell'])
            return SimpleNamespace(returncode=0,stdout='active')
        with patch.object(pk,'rd',return_value=''), \
             patch.object(pk.subprocess,'run',side_effect=run), \
             patch.object(pk.os,'open') as op, \
             patch.object(pk,'shell_request',return_value=True) as request:
            menu.open(pk.CHARGE_ITEMS)
            op.assert_not_called()
            request.assert_called_once_with('charge-mode')
            self.assertFalse(menu.active)

    def test_nested_open_keeps_initial_graphical_vt(self):
        menu = pk.Menu()
        with patch.object(pk, 'current_vt', side_effect=['4','8']) as current, \
             patch.object(pk, 'graphical_session', return_value=True), \
             patch.object(pk, 'open', mock_open(), create=True), \
             patch.object(pk.subprocess,'run'), \
             patch.object(menu,'draw'), \
             patch.object(pk,'switch_vt',return_value=True) as switch, \
             patch.object(pk.os.path,'exists',return_value=True), \
             patch.object(pk,'wait_vt',return_value=True) as wait:
            menu.open()
            self.assertTrue(menu.active)
            self.assertEqual(menu.prev_vt,'4')
            menu.open()
            self.assertEqual(menu.prev_vt,'4')
            self.assertTrue(menu.prev_graphics)
            menu.close()
            self.assertEqual([c.args for c in switch.call_args_list],[('8',),('4',)])
            current.assert_called_once()
            wait.assert_called_once_with('4')
            self.assertFalse(menu.active)

    def test_close_missing_vt_falls_back_to_one(self):
        menu=pk.Menu()
        menu.active, menu.prev_vt, menu.prev_graphics = True,'7',True
        with patch.object(pk.os.path,'exists',return_value=False) as exists, \
             patch.object(pk,'switch_vt',return_value=True) as switch, \
             patch.object(pk,'wait_vt',return_value=True) as wait, \
             patch.object(pk,'log') as log:
            menu.close()
            exists.assert_called_once_with('/dev/tty7')
            switch.assert_called_once_with('1')
            wait.assert_called_once_with('1')
            self.assertTrue(any('fallback to VT 1' in x.args[0] for x in log.call_args_list))

    def test_text_close_uses_saved_vt_without_graphics_wait(self):
        menu=pk.Menu()
        menu.active, menu.prev_vt = True,'5'
        with patch.object(pk.os.path,'exists',return_value=True), \
             patch.object(pk,'switch_vt',return_value=True) as switch, \
             patch.object(pk,'wait_vt') as wait:
            menu.close()
            switch.assert_called_once_with('5')
            wait.assert_not_called()

    def test_wait_vt_success_and_timeout(self):
        for values, expected in ((['8','4'],True),(['8']*30,False)):
            clock=SimpleNamespace(now=0.)
            def sleep(s): clock.now+=s
            with self.subTest(expected=expected), \
                 patch.object(pk,'active_vt',side_effect=values), \
                 patch.object(pk.time,'monotonic',side_effect=lambda:clock.now), \
                 patch.object(pk.time,'sleep',side_effect=sleep), \
                 patch.object(pk,'log') as log:
                self.assertEqual(pk.wait_vt('4'),expected)
                self.assertLessEqual(clock.now,pk.VT_WAIT_S)
                self.assertEqual(any('not active' in x.args[0] for x in log.call_args_list),not expected)

    def test_switch_vt_is_bounded_and_reports_failure(self):
        with patch.object(pk.subprocess,'run',side_effect=subprocess.TimeoutExpired('chvt',3)) as run, \
             patch.object(pk,'log') as log:
            self.assertFalse(pk.switch_vt('4'))
            run.assert_called_once_with(['chvt','4'],timeout=3)
            log.assert_called_once()

    def test_power_menu_charge_submenu_deferred_in_graphics(self):
        menu=pk.Menu()
        menu.active,menu.prev_graphics=True,True
        menu.sel=next(i for i,(name,_) in enumerate(pk.ITEMS) if name=='charge')
        with patch.object(pk,'shell_request',return_value=True) as request, \
             patch.object(menu,'close') as close, patch.object(menu,'draw') as draw:
            menu.confirm()
            request.assert_called_once_with('charge-mode')
            close.assert_called_once()
            draw.assert_not_called()


class RequestTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.run=root/'powerkey'
        self.run.mkdir()
        self.charge=root/'charge'
        self.charge.mkdir()
        self.state=pk.PowerState(0,True)
        self.state.off(0)
        self.menu=pk.Menu()
        self.sync=Mock()
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(pk,'REQUEST_DIR',str(self.run)))
        stack.enter_context(patch.object(pk,'CHARGE_RUN',str(self.charge)))
        self.mode=self.charge/'mode'
        self.mode.write_text('travel')
        self.ask=self.charge/'ask'
        self.ask.write_text('1')
        self.logs=stack.enter_context(patch.object(pk,'log'))

    def handle(self, permanent=False):
        pk.handle_charge_request(self.menu,self.state,10,None,self.sync,permanent)

    def test_graphical_ask_delivered_atomically_without_vt_or_mode_change(self):
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(self.menu,'open') as op, \
             patch.object(pk.subprocess,'run') as run, \
             patch.object(pk.os,'replace',wraps=os.replace) as replace:
            self.handle()
            replace.assert_called_once()
            source,target=replace.call_args.args
            self.assertEqual(Path(source).parent,self.run)
            self.assertEqual(Path(target),self.run/'charge-mode')
            op.assert_not_called()
            run.assert_not_called()
        self.assertFalse(self.ask.exists())
        self.assertEqual((self.run/'charge-mode').read_text(),'charge-mode\n')
        self.assertEqual(stat.S_IMODE((self.run/'charge-mode').stat().st_mode),0o644)
        self.assertEqual(list(self.run.iterdir()),[self.run/'charge-mode'])
        self.assertEqual(self.mode.read_text(),'travel')
        self.sync.assert_not_called()
        self.assertFalse(self.state.on)

    def test_text_mode_opens_existing_menu(self):
        with patch.object(pk,'graphical_session',return_value=False), \
             patch.object(self.menu,'open') as op:
            self.handle()
            op.assert_called_once_with(pk.CHARGE_ITEMS)
        self.assertFalse(self.ask.exists())
        self.assertEqual(list(self.run.iterdir()),[])
        self.assertTrue(self.state.on)
        self.sync.assert_called_once_with(10)

    def test_failed_publication_retains_original_ask(self):
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(pk.os,'replace',side_effect=OSError('failure')), \
             patch.object(self.menu,'open') as op:
            self.handle()
            op.assert_not_called()
        self.assertTrue(self.ask.exists())
        self.assertEqual(list(self.run.iterdir()),[])

    def test_ask_waits_for_confirmed_power(self):
        self.state.charging=False
        with patch.object(pk,'graphical_session') as graphics, \
             patch.object(self.menu,'open') as op:
            self.handle()
            graphics.assert_not_called()
            op.assert_not_called()
        self.assertTrue(self.ask.exists())

    def test_graphical_power_menu_does_not_lose_saved_vt_on_ask(self):
        self.menu.active,self.menu.prev_graphics,self.menu.prev_vt=True,True,'4'
        with patch.object(pk,'graphical_session') as graphics, \
             patch.object(self.menu,'open') as op:
            self.handle()
            graphics.assert_not_called()
            op.assert_not_called()
        self.assertEqual(self.menu.prev_vt,'4')
        self.assertEqual((self.run/'charge-mode').read_text(),'charge-mode\n')

    def test_graphical_perm_offer_keeps_existing_policy(self):
        self.state.wake(0)
        perm=self.charge/'ask_perm'
        perm.write_text('1')
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(pk.time,'localtime',return_value=SimpleNamespace(tm_hour=12)), \
             patch.object(self.menu,'open') as op:
            self.handle(permanent=True)
            op.assert_not_called()
        self.assertFalse(perm.exists())
        self.assertEqual((self.run/'charge-perm').read_text(),'charge-perm\n')
        self.assertFalse((self.charge/'perm_answer').exists())
        self.assertEqual(self.mode.read_text(),'travel')

    def test_perm_night_offer_remains_pending(self):
        self.state.wake(0)
        perm=self.charge/'ask_perm'
        perm.write_text('1')
        with patch.object(pk.time,'localtime',return_value=SimpleNamespace(tm_hour=2)), \
             patch.object(pk,'graphical_session') as graphics:
            self.handle(permanent=True)
            graphics.assert_not_called()
        self.assertTrue(perm.exists())

    def test_unplug_clears_only_charge_requests(self):
        self.assertTrue(pk.shell_request('charge-mode'))
        self.assertTrue(pk.shell_request('charge-perm'))
        (self.run/'wake').touch()
        pk.clear_shell_charge_requests()
        self.assertEqual(list(self.run.iterdir()),[self.run/'wake'])

    def test_request_directory_symlink_refused(self):
        self.run.rmdir()
        self.run.symlink_to(self.charge,target_is_directory=True)
        self.assertFalse(pk.shell_request('charge-mode'))
        self.assertFalse((self.charge/'charge-mode').exists())


class DebounceTests(unittest.TestCase):
    def test_same_filter_exact_threshold_and_unknown_reset(self):
        self.assertEqual(ch.DEBOUNCE_S,3)
        self.assertEqual(pk.DEBOUNCE_S,3)
        for mod in (pk,ch):
            with self.subTest(service=mod.__name__):
                f=mod.ChargerDebounce(False)
                for t in range(10):
                    self.assertIs(f.sample(str(1-t%2),t),False)
                for t in (10,11,12,12.999):
                    self.assertIs(f.sample('1',t),False)
                self.assertIs(f.sample('1',13),True)
                self.assertIs(f.sample('0',14),True)
                self.assertIs(f.sample('',15),True)
                self.assertIs(f.sample('0',16),True)
                self.assertIs(f.sample('0',17),True)
                self.assertIs(f.sample('0',18),True)
                self.assertIs(f.sample('0',19),False)

    def test_long_gap_is_not_stable_evidence(self):
        for mod in (pk,ch):
            f=mod.ChargerDebounce(False)
            self.assertIs(f.sample('1',1),False)
            self.assertIs(f.sample('1',20),False)
            for t in (21,22):
                self.assertIs(f.sample('1',t),False)
            self.assertIs(f.sample('1',23),True)


class ChargeLoopTests(unittest.TestCase):
    def run_loop(self, frames, initial_db=None, start_mode=None):
        """Actual charge.main, fake files and time. OFF prevents hardware plan writes."""
        frames=iter(frames)
        first=next(frames)
        clock=SimpleNamespace(now=first[0],raw=first[1])
        files={}
        logs=[]
        writes=[]
        db=dict(initial_db or {})
        def rd(path, default=None):
            return clock.raw if path==ch.CHG+'/online' else files.get(path,default)
        def wr(path,value):
            writes.append((clock.now,path,str(value)))
            files[path]=str(value)
            return True
        def advance(seconds):
            self.assertEqual(seconds,1)
            t,raw,*mode=next(frames)
            clock.now,clock.raw=t,raw
            if mode: files[ch.MODE_F]=mode[0]
        def remove(path):
            if path not in files: raise FileNotFoundError(path)
            del files[path]
        with ExitStack() as stack:
            for name,value in [('rd',rd),('wr',wr),('load',lambda:db),
                               ('save',lambda _db:None),('battery',Mock(side_effect=AssertionError('unexpected hardware read')))]:
                stack.enter_context(patch.object(ch,name,value))
            stack.enter_context(patch.object(ch.os,'makedirs'))
            stack.enter_context(patch.object(ch.os,'remove',side_effect=remove))
            stack.enter_context(patch.object(ch.os.path,'exists',side_effect=lambda p:p==ch.OFF or p in files))
            stack.enter_context(patch.object(ch.syslog,'syslog',side_effect=lambda *v:logs.append((clock.now,v[-1]))))
            stack.enter_context(patch.object(ch.time,'time',side_effect=lambda:100000+clock.now))
            stack.enter_context(patch.object(ch.time,'monotonic',side_effect=lambda:clock.now))
            stack.enter_context(patch.object(ch.time,'sleep',side_effect=advance))
            with self.assertRaises(StopIteration):
                ch.main()
        return logs,writes,files,db

    def test_alternating_then_stable_plug_exactly_one_ask(self):
        frames=[(0,'0')]+[(i,str(i%2)) for i in range(1,11)]+[(i,'1') for i in range(11,17)]
        logs,writes,files,db=self.run_loop(frames)
        self.assertEqual([(t,v) for t,p,v in writes if p==ch.ASK_F],[(14,'1')])
        self.assertEqual([t for t,m in logs if 'ask for charge mode' in m],[14])
        self.assertFalse(any(m=='unplugged' for t,m in logs))
        self.assertEqual(files[ch.MODE_F],'default')

    def test_flicker_does_not_reset_any_charge_mode(self):
        for mode in ('travel','fast','perm'):
            with self.subTest(mode=mode):
                frames=[(0,'1'),(1,'1',mode),(2,'0'),(3,'0'),(4,'1'),(5,'1')]
                logs,writes,files,db=self.run_loop(frames)
                self.assertEqual(files[ch.MODE_F],mode)
                self.assertFalse(any(m=='unplugged' or 'ask for charge mode' in m for t,m in logs))
                self.assertFalse(any(p==ch.ASK_F for t,p,v in writes))

    def test_confirmed_unplug_resets_travel_and_fast(self):
        for mode in ('travel','fast'):
            with self.subTest(mode=mode):
                frames=[(0,'1'),(1,'1',mode)]+[(i,'0') for i in range(2,7)]
                logs,writes,files,db=self.run_loop(frames)
                self.assertEqual(files[ch.MODE_F],'default')
                self.assertEqual([t for t,m in logs if m=='unplugged'],[5])
                self.assertEqual(db['unplug_since'],100005)

    def test_perm_30_minutes_unchanged(self):
        frames=[(0,'1')]+[(i,'0') for i in range(1,5)]+[(1803,'0'),(1804,'0')]
        logs,writes,files,db=self.run_loop(frames,{'mode':'perm'})
        self.assertEqual([t for t,m in logs if m=='unplugged'],[4])
        self.assertEqual([t for t,m in logs if 'perm -> default' in m],[1804])
        self.assertEqual(files[ch.MODE_F],'default')

    def test_perm_short_disconnect_replug_keeps_mode(self):
        frames=[(0,'1')]+[(i,'0') for i in range(1,5)]+[(i,'1') for i in range(5,9)]
        logs,writes,files,db=self.run_loop(frames,{'mode':'perm'})
        self.assertEqual(files[ch.MODE_F],'perm')
        self.assertEqual([t for t,m in logs if 'ask for charge mode' in m],[8])
        self.assertNotIn('unplug_since',db)


if __name__=='__main__':
    unittest.main()
