# SPDX-License-Identifier: GPL-2.0-or-later
"""Graphical-session and charge integration tests, with no live devices."""
import json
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
sys.path.insert(0, str(SBIN.parent/'lib/sklo'))
import sklo_volume

if Path(sklo_volume.__file__).resolve() != SBIN.parent / 'lib/sklo/sklo_volume.py':
    raise ImportError(f'expected repository sklo_volume, got {sklo_volume.__file__}')


def load(name):
    loader = importlib.machinery.SourceFileLoader(name.replace('-', '_') + '_fixture', str(SBIN / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


pk = load('sklo-powerkey')
ch = load('sklo-charge')


class InlineExecutor:
    def submit(self, fn, *args):
        from concurrent.futures import Future
        f=Future()
        try: f.set_result(fn(*args))
        except Exception as error: f.set_exception(error)
        return f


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
                 patch.object(pk.subprocess, 'run', return_value=SimpleNamespace(returncode=rc,stdout=stdout)) as run, \
                 patch.object(pk, 'log') as log:
                self.assertEqual(pk.graphical_session(), expected)
                close.assert_called_once_with(42)
                self.assertTrue(any('KD mode VT 1: unavailable' in c.args[0] for c in log.call_args_list))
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
        with patch.object(pk,'rd',return_value='') as rd, \
             patch.object(pk.subprocess,'run',side_effect=run), \
             patch.object(pk.os,'open') as op, \
             patch.object(pk,'log') as log:
            menu.open(pk.CHARGE_ITEMS)
            op.assert_not_called()
            self.assertTrue(any('suppressed' in c.args[0] for c in log.call_args_list))
            self.assertFalse(menu.active)
            rd.assert_called_once_with(pk.ACTIVE_VT)

    def test_nested_graphical_open_keeps_session_without_vt_switch(self):
        menu = pk.Menu()
        with patch.object(pk, 'current_vt', return_value='4') as current, \
             patch.object(pk, 'graphical_session', return_value=True), \
             patch.object(pk, 'open', mock_open(), create=True) as op, \
             patch.object(pk.subprocess,'run') as run, \
             patch.object(menu,'draw') as draw, \
             patch.object(pk,'switch_vt') as switch, \
             patch.object(pk,'publish_power_menu',return_value=True) as event, \
             patch.object(pk,'wait_vt') as wait:
            menu.open()
            self.assertTrue(menu.active)
            self.assertEqual(menu.prev_vt,'4')
            menu.open()
            self.assertEqual(menu.prev_vt,'4')
            self.assertTrue(menu.prev_graphics)
            self.assertEqual([key for key,_ in menu.items],['cancel','poweroff','reboot'])
            menu.close()
            self.assertEqual([c.args for c in event.call_args_list],[('open',),('close',)])
            current.assert_called_once()
            for mock in (switch,wait,draw,op,run): mock.assert_not_called()
            self.assertFalse(menu.active)

    def test_text_close_missing_vt_falls_back_to_one(self):
        menu=pk.Menu(return_executor=InlineExecutor())
        menu.active, menu.prev_vt, menu.prev_graphics = True,'7',False
        with patch.object(pk.os.path,'exists',return_value=False) as exists, \
             patch.object(pk,'confirm_vt_return',return_value=True) as switch, \
             patch.object(pk,'publish_power_menu') as event, patch.object(pk,'log') as log:
            menu.close()
            self.assertEqual(menu.prev_vt,'7')
            menu.poll_return(pk.time.monotonic())
            exists.assert_called_once_with('/dev/tty7')
            switch.assert_called_once_with('1',1.0)
            event.assert_not_called()
            self.assertIsNone(menu.prev_vt)
            self.assertTrue(any('fallback to VT 1' in x.args[0] for x in log.call_args_list))

    def test_text_close_uses_saved_vt_and_checks_confirmation(self):
        menu=pk.Menu(return_executor=InlineExecutor())
        menu.active, menu.prev_vt = True,'5'
        with patch.object(pk.os.path,'exists',return_value=True), \
             patch.object(pk,'active_vt',side_effect=['8','5']), \
             patch.object(pk,'switch_vt',return_value=True) as switch:
            menu.close()
            self.assertTrue(menu.returning)
            menu.poll_return(pk.time.monotonic())
            switch.assert_called_once_with('5',timeout=1.0,quiet=True)
            self.assertFalse(menu.returning)
            self.assertIsNone(menu.prev_vt)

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

    def test_power_menu_charge_submenu_available_only_in_text(self):
        menu=pk.Menu()
        menu.active,menu.prev_graphics,menu.prev_vt=True,False,'4'
        menu.sel=next(i for i,(name,_) in enumerate(pk.ITEMS) if name=='charge')
        with patch.object(pk,'switch_vt') as switch, \
             patch.object(pk.time,'monotonic',return_value=123), \
             patch.object(menu,'close') as close, patch.object(menu,'draw') as draw:
            menu.confirm()
            switch.assert_not_called()
            close.assert_not_called()
            draw.assert_called_once()
        self.assertIs(menu.items,pk.CHARGE_ITEMS)
        self.assertEqual((menu.sel,menu.t0,menu.prev_vt),(0,123,'4'))
        self.assertTrue(menu.active)
        menu.sel=next(i for i,(name,_) in enumerate(pk.CHARGE_ITEMS) if name=='chg_travel')
        with patch.object(pk,'wr') as wr, patch.object(menu,'close') as close:
            menu.confirm()
            wr.assert_called_once_with(pk.CHARGE_RUN+'/mode','travel')
            close.assert_called_once()

    def test_service_check_errors_are_logged(self):
        for error in (OSError('missing'), subprocess.TimeoutExpired('systemctl',2)):
            with self.subTest(error=error), \
                 patch.object(pk,'current_vt',return_value=None) as current, \
                 patch.object(pk.os,'open') as op, \
                 patch.object(pk.subprocess,'run',side_effect=error) as run, \
                 patch.object(pk,'log') as log:
                self.assertFalse(pk.graphical_session())
                current.assert_called_once()
                op.assert_not_called()
                run.assert_called_once_with(['systemctl','is-active','sklo-shell'],
                                            capture_output=True,text=True,timeout=2)
                log.assert_called_once()
                self.assertIn('graphical session check:',log.call_args.args[0])

    def test_menu_vt_is_not_saved_as_return_target(self):
        menu=pk.Menu(return_executor=InlineExecutor())
        with patch.object(pk,'current_vt',return_value='8'), \
             patch.object(pk,'graphical_session',return_value=False), \
             patch.object(pk,'open',mock_open(),create=True), \
             patch.object(pk.subprocess,'run'), patch.object(menu,'draw'), \
             patch.object(pk,'switch_vt',return_value=True) as switch, \
             patch.object(pk,'confirm_vt_return',return_value=True) as ret, \
             patch.object(pk.os.path,'exists',return_value=True), \
             patch.object(pk,'log') as log:
            menu.open()
            self.assertEqual(menu.prev_vt,'1')
            self.assertTrue(any('menu VT 8; fallback to VT 1' in c.args[0] for c in log.call_args_list))
            menu.close(); menu.poll_return(pk.time.monotonic())
            self.assertEqual(switch.call_args.args,('8',))
            self.assertEqual(ret.call_args.args[0],'1')
            self.assertIsNone(menu.prev_vt)

    def test_open_switch_failure_rolls_back(self):
        menu=pk.Menu(return_executor=InlineExecutor())
        with patch.object(pk,'current_vt',return_value='4'), \
             patch.object(pk,'graphical_session',return_value=False), \
             patch.object(pk,'open',mock_open(),create=True), \
             patch.object(pk.subprocess,'run'), patch.object(menu,'draw'), \
             patch.object(pk,'switch_vt',return_value=False) as switch, \
             patch.object(pk,'confirm_vt_return',return_value=True) as ret, \
             patch.object(pk.os.path,'exists',return_value=True):
            menu.open()
            self.assertTrue(menu.returning)
            menu.poll_return(pk.time.monotonic())
            self.assertEqual(switch.call_args.args,('8',))
            self.assertEqual(ret.call_args.args[0],'4')
        self.assertEqual((menu.active,menu.prev_vt,menu.prev_graphics),(False,None,False))

    def test_062_close_failed_switch_preserves_target_and_retries(self):
        for successes in ([False,False,True],[False,False,False]):
            with self.subTest(successes=successes):
                menu=pk.Menu(return_executor=InlineExecutor())
                menu.active,menu.prev_vt,menu.prev_graphics=True,'4',False
                with patch.object(pk.os.path,'exists',return_value=True), \
                     patch.object(pk,'confirm_vt_return',side_effect=successes) as switch, \
                     patch.object(pk,'active_vt',return_value=str(pk.MENU_TTY)), \
                     patch.object(pk.time,'monotonic',return_value=0), patch.object(pk,'log') as log:
                    menu.close()
                    self.assertFalse(menu.active)
                    for now in (0,.5,1,1.1,2.1,2.2,20):
                        menu.poll_return(now)
                    self.assertEqual(switch.call_count,3)
                    self.assertEqual(menu.prev_vt,None if successes[-1] else '4')
                    self.assertEqual(menu.returning,not successes[-1])
                    self.assertEqual(sum('return pending' in c.args[0] for c in log.call_args_list),1)

    def test_062b2_late_or_manual_vt_return_after_attempt_limit(self):
        for target in ("4","5"):
            with self.subTest(target=target):
                menu=pk.Menu(return_executor=InlineExecutor())
                menu.return_target=menu.prev_vt="4"
                menu.prev_graphics=True
                menu.return_attempts=3
                with patch.object(pk,"active_vt",side_effect=[None,str(pk.MENU_TTY),target]) as active, \
                     patch.object(pk,"confirm_vt_return") as switch,patch.object(pk,"log") as log:
                    for now in (0,.5,1,1.5):
                        menu.poll_return(now)
                        self.assertTrue(menu.returning)
                    menu.poll_return(2)
                    self.assertFalse(menu.returning)
                    self.assertIsNone(menu.prev_vt)
                    self.assertFalse(menu.prev_graphics)
                    self.assertEqual(active.call_count,3)
                    switch.assert_not_called()
                    log.assert_called_once_with("menu close")

    def test_062_return_never_waits_for_worker(self):
        from concurrent.futures import Future
        future=Future()
        executor=Mock()
        executor.submit.return_value=future
        menu=pk.Menu(return_executor=executor)
        menu.active,menu.prev_vt=True,'4'
        with patch.object(pk.os.path,'exists',return_value=True):
            menu.close()
            self.assertEqual(menu.prev_vt,'4')
            menu.poll_return(pk.time.monotonic()+10)
            executor.submit.assert_called_once()
            future.set_result(True)
            menu.poll_return(pk.time.monotonic()+11)
            self.assertIsNone(menu.prev_vt)


class GuiEventTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.directory=self.root/'run'
        self.directory.mkdir(mode=0o755)
        self.directory.chmod(0o755)
        self.path=self.directory/'power-menu'
        stack=ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(pk,'REQUEST_DIR',str(self.directory)))
        stack.enter_context(patch.object(pk,'_power_menu_seq',0))
        stack.enter_context(patch.object(pk,'log'))

    def test_atomic_format_and_monotonic_sequence(self):
        previous=b''
        sequence=[]
        replace=os.replace
        def atomic(src,dst,**kwargs):
            self.assertEqual(dst,'power-menu')
            info=os.stat(src,dir_fd=kwargs['src_dir_fd'],follow_symlinks=False)
            self.assertEqual(stat.S_IMODE(info.st_mode),0o644)
            self.assertEqual((info.st_uid,info.st_gid),(os.geteuid(),os.getegid()))
            self.assertEqual(self.path.read_bytes() if self.path.exists() else b'',previous)
            self.assertTrue(src.startswith('.power-menu-'))
            return replace(src,dst,**kwargs)
        with patch.object(pk.time,'clock_gettime_ns',return_value=1234000), \
             patch.object(pk.os,'replace',side_effect=atomic) as mocked:
            for event in ('open','up','down','confirm','close'):
                self.assertTrue(pk.publish_power_menu(event))
                previous=self.path.read_bytes()
                value=json.loads(previous)
                self.assertEqual(set(value),{'seq','event'})
                self.assertIs(type(value['seq']),int)
                self.assertEqual(value['event'],event)
                self.assertEqual(previous.count(b'\n'),1)
                self.assertTrue(previous.endswith(b'\n'))
                sequence.append(value['seq'])
                self.assertEqual(list(self.directory.iterdir()),[self.path])
        self.assertEqual(mocked.call_count,5)
        self.assertEqual(sequence,[1234,1235,1236,1237,1238])

    def test_replace_failure_preserves_previous_event(self):
        self.assertTrue(pk.publish_power_menu('open'))
        before=self.path.read_bytes()
        seq=pk._power_menu_seq
        with patch.object(pk.os,'replace',side_effect=OSError('failure')):
            self.assertFalse(pk.publish_power_menu('up'))
        self.assertEqual(self.path.read_bytes(),before)
        self.assertEqual(pk._power_menu_seq,seq)
        self.assertEqual(list(self.directory.iterdir()),[self.path])

    def test_symlink_directory_and_writable_directory_refused(self):
        self.directory.chmod(0o777)
        self.assertFalse(pk.publish_power_menu('open'))
        self.directory.chmod(0o755)
        self.directory.rmdir()
        target=self.root/'target'
        target.mkdir()
        (target/'power-menu').write_text('unchanged')
        self.directory.symlink_to(target,target_is_directory=True)
        self.assertFalse(pk.publish_power_menu('open'))
        pk.clear_power_menu()
        self.assertEqual((target/'power-menu').read_text(),'unchanged')

    def test_publication_replaces_symlink_and_fifo_without_opening_them(self):
        target = self.root / 'victim'
        target.write_text('unchanged')
        for create in (lambda: self.path.symlink_to(target), lambda: os.mkfifo(self.path)):
            create()
            self.assertTrue(pk.publish_power_menu('open'))
            self.assertTrue(stat.S_ISREG(self.path.lstat().st_mode))
            self.assertEqual(json.loads(self.path.read_bytes())['event'], 'open')
            self.assertEqual(target.read_text(), 'unchanged')
            pk.clear_power_menu()
            create()
            pk.clear_power_menu()
            self.assertFalse(os.path.lexists(self.path))
            self.assertEqual(target.read_text(), 'unchanged')

    def test_startup_and_exit_cleanup_only_own_file(self):
        self.path.write_text('stale')
        other=[self.directory/name for name in ('wake','charge-mode','charge-perm')]
        for path in other:path.touch()
        def loop(queue_volume_step, volume_busy):
            self.assertFalse(self.path.exists())
            self.assertTrue(pk.publish_power_menu('open'))
            pk.terminate(15,None)
        with patch.object(pk,'run_loop',side_effect=loop):
            with self.assertRaises(SystemExit) as stopped:pk.main()
        self.assertEqual(stopped.exception.code,0)
        self.assertFalse(self.path.exists())
        self.assertEqual(set(self.directory.iterdir()),set(other))

    def test_publication_failure_never_falls_back_to_console(self):
        menu=pk.Menu()
        with patch.object(pk,'current_vt',return_value='4'), \
             patch.object(pk,'graphical_session',return_value=True), \
             patch.object(pk,'publish_power_menu',return_value=False) as event, \
             patch.object(pk,'switch_vt') as switch, patch.object(menu,'draw') as draw, \
             patch.object(pk,'open',mock_open(),create=True) as op, \
             patch.object(pk.subprocess,'run') as run:
            menu.open()
            event.assert_called_once_with('open')
            self.assertFalse(menu.active)
            for mock in (switch,draw,op,run):mock.assert_not_called()


class VolumeWrapperTests(unittest.TestCase):
    def test_get_set_and_step_use_shared_volume(self):
        volume = Mock(spec=sklo_volume.Volume)
        volume.get.return_value = 9
        volume.step.return_value = 10
        with patch.object(pk, 'Volume', return_value=volume) as factory, patch.object(pk, 'log') as log:
            self.assertEqual(pk.vol_get(), 9)
            pk.vol_set(17)
            pk.vol_step(1)
        self.assertEqual(factory.call_count, 3)
        factory.assert_called_with(pk.VOL_FILE)
        volume.get.assert_called_once_with()
        volume.set.assert_called_once_with(16, pk.run_volume_command)
        volume.step.assert_called_once_with(1, pk.run_volume_command, next_delta=None)
        log.assert_any_call('volume level 16 (0 dB)')
        log.assert_any_call('volume level 10 (-18 dB)')

    def test_volume_error_codes_are_logged(self):
        volume = Mock(spec=sklo_volume.Volume)
        volume.get.side_effect = sklo_volume.VolumeError('io')
        volume.set.side_effect = sklo_volume.VolumeError('range')
        volume.step.side_effect = sklo_volume.VolumeError('busy')
        with patch.object(pk, 'Volume', return_value=volume), patch.object(pk, 'log') as log:
            self.assertEqual(pk.vol_get(), pk.VOL_DEFAULT)
            pk.vol_set(5)
            pk.vol_step(-1)
        log.assert_any_call('volume get failed: io')
        log.assert_any_call('volume set failed: range')
        log.assert_any_call('volume step failed: busy')


class RequestTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root=Path(tmp.name)
        self.run=root/'powerkey'
        self.run.mkdir(mode=0o755)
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

    def test_graphical_ask_suppressed_without_publication_vt_or_mode_change(self):
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(self.menu,'open') as op, \
             patch.object(self.menu,'draw') as draw, \
             patch.object(pk.subprocess,'run') as run, \
             patch.object(pk.os,'replace',wraps=os.replace) as replace:
            self.handle()
            replace.assert_not_called()
            op.assert_not_called()
            draw.assert_not_called()
            run.assert_not_called()
        self.assertFalse(self.ask.exists())
        self.assertEqual(list(self.run.iterdir()),[])
        self.assertEqual(self.mode.read_text(),'travel')
        self.sync.assert_not_called()
        self.assertFalse(self.state.on)
        self.logs.assert_called_once_with('charge menu suppressed (graphics)')

    def test_text_mode_opens_existing_menu(self):
        with patch.object(pk,'graphical_session',return_value=False), \
             patch.object(self.menu,'open') as op:
            self.handle()
            op.assert_called_once_with(pk.CHARGE_ITEMS)
        self.assertFalse(self.ask.exists())
        self.assertEqual(list(self.run.iterdir()),[])
        self.assertTrue(self.state.on)
        self.sync.assert_called_once_with(10)

    def test_failed_removal_retains_original_ask_without_publication(self):
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(pk.os,'remove',side_effect=OSError('failure')), \
             patch.object(self.menu,'open') as op:
            self.handle()
            op.assert_not_called()
        self.assertTrue(self.ask.exists())
        self.assertEqual(list(self.run.iterdir()),[])
        self.logs.assert_called_once()
        with patch.object(pk,'graphical_session',return_value=True):
            self.handle()
        self.assertFalse(self.ask.exists())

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
        self.assertEqual(list(self.run.iterdir()),[])
        self.assertFalse(self.ask.exists())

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
        self.assertEqual(list(self.run.iterdir()),[])
        self.assertEqual((self.charge/'perm_answer').read_text(),'none')
        self.assertEqual(self.mode.read_text(),'travel')

    def test_text_perm_night_offer_remains_pending(self):
        self.state.wake(0)
        perm=self.charge/'ask_perm'
        perm.write_text('1')
        with patch.object(pk.time,'localtime',return_value=SimpleNamespace(tm_hour=2)), \
             patch.object(pk,'graphical_session',return_value=False) as graphics:
            self.handle(permanent=True)
            graphics.assert_called_once()
        self.assertTrue(perm.exists())

    def test_unplug_clears_only_charge_requests(self):
        (self.run/'charge-mode').write_text('legacy')
        (self.run/'charge-perm').write_text('legacy')
        (self.run/'wake').touch()
        pk.clear_shell_charge_requests()
        self.assertEqual(list(self.run.iterdir()),[self.run/'wake'])

    def test_graphical_request_never_writes_to_symlinked_shell_directory(self):
        self.run.rmdir()
        self.run.symlink_to(self.charge,target_is_directory=True)
        with patch.object(pk,'graphical_session',return_value=True):
            self.handle()
        self.assertFalse(self.ask.exists())
        self.assertFalse((self.charge/'charge-mode').exists())

    def test_graphical_request_does_not_extend_or_redraw_active_power_menu(self):
        self.menu.active,self.menu.prev_graphics=True,True
        self.menu.t0=10
        with patch.object(self.menu,'draw') as draw:
            self.handle()
            self.assertEqual(self.menu.t0,10)
            self.assertIsNone(self.menu.notice)
            draw.assert_not_called()
        self.assertFalse(self.ask.exists())
        self.assertEqual(list(self.run.iterdir()),[])

    def test_perm_write_failure_retains_request_then_retries_silently(self):
        perm=self.charge/'ask_perm'
        perm.write_text('1')
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(pk,'wr',return_value=False) as wr, \
             patch.object(self.menu,'open') as op:
            self.handle(permanent=True)
            wr.assert_called_once_with(str(self.charge/'perm_answer'),'none')
            op.assert_not_called()
        self.assertTrue(perm.exists())
        self.assertFalse((self.charge/'perm_answer').exists())
        self.assertEqual(list(self.run.iterdir()),[])
        with patch.object(pk,'graphical_session',return_value=True), \
             patch.object(pk.time,'localtime',return_value=SimpleNamespace(tm_hour=2)), \
             patch.object(self.menu,'open') as op:
            self.handle(permanent=True)
            op.assert_not_called()
        self.assertFalse(perm.exists())
        self.assertEqual((self.charge/'perm_answer').read_text(),'none')
        self.assertFalse(self.state.on)
        self.sync.assert_not_called()

    def test_text_perm_day_offer_keeps_existing_menu(self):
        self.state.wake(0)
        perm=self.charge/'ask_perm'
        perm.write_text('1')
        with patch.object(pk,'graphical_session',return_value=False), \
             patch.object(pk.time,'localtime',return_value=SimpleNamespace(tm_hour=12)), \
             patch.object(self.menu,'open') as op:
            self.handle(permanent=True)
            op.assert_called_once_with(pk.PERM_ITEMS)
        self.assertFalse(perm.exists())
        self.assertFalse((self.charge/'perm_answer').exists())

    def test_console_reboot_is_soft_and_never_falls_back(self):
        self.assertNotIn("more",dict(pk.ITEMS))
        self.assertNotIn("reboot_grub",dict(pk.ITEMS))
        self.menu.active,self.menu.prev_graphics=True,False
        self.menu.items=pk.ITEMS
        self.menu.sel=next(i for i,(name,_) in enumerate(pk.ITEMS) if name=="reboot")
        command = ["/usr/bin/systemctl", "soft-reboot"]
        for error, detail in ((subprocess.CalledProcessError(3, command), "returncode=3"),
                              (subprocess.TimeoutExpired(command, 5), "TimeoutExpired")):
            with self.subTest(error=error), patch.object(self.menu, "close"), \
                 patch.object(pk.os, "lstat", side_effect=FileNotFoundError) as lstat, \
                 patch.object(pk.subprocess, "run", side_effect=error) as run, \
                 patch.object(pk, "log") as log:
                self.menu.confirm()
                lstat.assert_called_once_with("/run/nextroot")
                run.assert_called_once_with(command, check=True, timeout=5, stdin=subprocess.DEVNULL,
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                log.assert_any_call(f"power command failed command=/usr/bin/systemctl soft-reboot; {detail}")
        with patch.object(self.menu,"close"),patch.object(pk.os,"lstat",return_value=object()), \
             patch.object(pk.subprocess,"run") as run:
            self.menu.confirm()
            run.assert_not_called()

    def test_graphical_stale_submenu_actions_are_refused(self):
        self.menu.active,self.menu.prev_graphics=True,True
        # Even a stale synthetic legacy menu must never execute a hard reboot.
        legacy=[('more','legacy'),('reboot_grub','legacy')]
        for items,key in ((pk.ITEMS,'charge'),(legacy,'more'),(pk.ITEMS,'airplane'),
                          (legacy,'reboot_grub'),(pk.CHARGE_ITEMS,'chg_fast'),
                          (pk.PERM_ITEMS,'perm_yes')):
            self.menu.items=items
            self.menu.sel=next(i for i,(name,_) in enumerate(items) if name==key)
            with patch.object(pk,'wr') as wr, patch.object(pk.subprocess,'run') as run, \
                 patch.object(pk,'airplane_toggle') as air, patch.object(self.menu,'close') as close, \
                 patch.object(pk,'publish_power_menu') as event:
                self.menu.confirm()
                wr.assert_not_called()
                run.assert_not_called()
                air.assert_not_called()
                close.assert_not_called()
                event.assert_not_called()

    def test_062b_clear_requests_refuses_writable_directory_and_nonregular(self):
        for name in ('charge-mode','charge-perm','wake'):
            (self.run/name).write_text(name)
        self.run.chmod(0o777)
        pk.clear_shell_charge_requests()
        for name in ('charge-mode','charge-perm','wake'):
            self.assertEqual((self.run/name).read_text(),name)
        self.logs.assert_any_call('shell request cleanup: directory unavailable or unsafe; ignored')
        self.run.chmod(0o755)
        (self.run/'charge-mode').unlink()
        (self.run/'charge-mode').symlink_to('wake')
        pk.clear_shell_charge_requests()
        self.assertTrue((self.run/'charge-mode').is_symlink())
        self.assertFalse((self.run/'charge-perm').exists())
        self.assertEqual((self.run/'wake').read_text(),'wake')

    def test_clear_requests_does_not_follow_directory_symlink(self):
        for name in ('charge-mode','charge-perm','wake'):
            (self.charge/name).write_text(name)
        self.run.rmdir()
        self.run.symlink_to(self.charge,target_is_directory=True)
        pk.clear_shell_charge_requests()
        for name in ('charge-mode','charge-perm','wake'):
            self.assertEqual((self.charge/name).read_text(),name)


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
    def run_loop(self, frames, initial_db=None, hardware=False):
        """Actual charge.main with fake files, clock and optional hardware plan."""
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
                               ('save',lambda _db:None),
                               ('battery',(lambda:(70,70)) if hardware else Mock(side_effect=AssertionError('unexpected hardware read'))),
                               ('log_row',Mock())]:
                stack.enter_context(patch.object(ch,name,value))
            stack.enter_context(patch.object(ch.os,'makedirs'))
            stack.enter_context(patch.object(ch.os,'remove',side_effect=remove))
            stack.enter_context(patch.object(ch.os.path,'exists',side_effect=lambda p:(p==ch.OFF and not hardware) or p in files))
            stack.enter_context(patch.object(ch.syslog,'syslog',side_effect=lambda *v:logs.append((clock.now,v[-1]))))
            stack.enter_context(patch.object(ch.time,'time',side_effect=lambda:100000+clock.now))
            stack.enter_context(patch.object(ch.time,'monotonic',side_effect=lambda:clock.now))
            stack.enter_context(patch.object(ch.time,'sleep',side_effect=advance))
            with self.assertRaises(StopIteration):
                ch.main()
        return logs,writes,files,db

    def test_unknown_start_first_confirmed_online_applies_input_limit_immediately(self):
        frames=[(0,None),(1,'1'),(2,'1'),(3,'1'),(4,'1'),(5,'1')]
        logs,writes,files,db=self.run_loop(frames,hardware=True)
        self.assertEqual([t for t,p,v in writes if p==ch.CHG+'/input_current_limit'],[4])
        self.assertEqual(db['online_since'],100004)
        self.assertFalse(any('ask for charge mode' in m or m=='unplugged' for t,m in logs))
        self.assertNotIn(ch.ASK_F,files)

    def test_hiz_changes_reset_pending_and_do_not_create_false_unplug(self):
        resets=[]
        base=ch.ChargerDebounce
        class RecordingDebounce(base):
            def reset_pending(self):
                resets.append((ch.time.monotonic(),getattr(self,'pending',None),getattr(self,'since',None)))
                super().reset_pending()
        frames=[(0,'1'),(1,'0','perm'),(2,'0'),(21,'0','default')]
        frames += [(t,'0') for t in range(22,27)]
        with patch.object(ch,'ChargerDebounce',RecordingDebounce):
            logs,writes,files,db=self.run_loop(frames,hardware=True)
        self.assertIn((1,False,1),resets)  # pending physical sample cleared on entry
        self.assertIn((21,None,None),resets)  # exit also resets evidence before polling resumes
        self.assertEqual([(t,m) for t,m in logs if m.startswith('hiz ->')],
                         [(1,'hiz -> 1'),(21,'hiz -> 0')])
        self.assertEqual([t for t,m in logs if m=='unplugged'],[25])
        self.assertEqual([(t,v) for t,p,v in writes if p==ch.CHG+'/online'],
                         [(0,'1'),(1,'0'),(21,'1')])
        self.assertEqual(files[ch.MODE_F],'default')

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
