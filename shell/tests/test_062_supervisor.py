"""Supervisor tests: real harmless child processes, no sway/systemd."""
import importlib.util
import os
from pathlib import Path
import subprocess
import socket
import struct
import io
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch, mock_open, call

spec = importlib.util.spec_from_file_location('supervisor', Path(__file__).resolve().parents[1] / 'bin/shell-supervisor.py')
supervisor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(supervisor)


class SupervisorTests(unittest.TestCase):
    def test_three_failures_exit_sway(self):
        with tempfile.TemporaryDirectory() as d:
            counter = Path(d) / 'starts'
            child = [sys.executable, '-c', 'import os,sys; open(sys.argv[1],"a").write("start\\n"); os.write(int(os.environ["SKLO_SHELL_READY_FD"]),b"1"); sys.exit(7)', str(counter)]
            exit_sway = Mock(return_value=True)
            sup = supervisor.Supervisor(child, retry=0, exit_sway=exit_sway)
            self.assertEqual(sup.run(), 1)
            self.assertEqual(counter.read_text().splitlines(), ['start'] * 3)
            exit_sway.assert_called_once_with()

    def test_crash_then_normal_stop(self):
        with tempfile.TemporaryDirectory() as d:
            counter = Path(d) / 'starts'
            child = [sys.executable, '-c', 'import os,sys,time; from pathlib import Path; p=Path(sys.argv[1]); first=not p.exists(); open(p,"a").write("start\\n"); os.write(int(os.environ["SKLO_SHELL_READY_FD"]),b"1"); sys.exit(7) if first else time.sleep(60)', str(counter)]
            exit_sway = Mock(return_value=True)
            sup = supervisor.Supervisor(child, retry=0, exit_sway=exit_sway)
            result = []
            worker = threading.Thread(target=lambda: result.append(sup.run()))
            worker.start()
            try:
                end = time.monotonic() + 5
                while (not counter.exists() or counter.read_text().count('start') < 2) and time.monotonic() < end:
                    time.sleep(.02)
                self.assertEqual(counter.read_text().splitlines(), ['start'] * 2)
            finally:
                sup.stop()
                worker.join(6)
            self.assertFalse(worker.is_alive())
            self.assertEqual(result, [0])
            exit_sway.assert_not_called()

    def test_no_first_frame_counts_as_failure(self):
        exit_sway = Mock(return_value=True)
        sup = supervisor.Supervisor([sys.executable, '-c', 'import time; time.sleep(60)'],
                                    ready_timeout=.1, retry=0, exit_sway=exit_sway)
        self.assertEqual(sup.run(), 1)
        exit_sway.assert_called_once_with()

    def socket_fixture(self):
        # A real UNIX listener in a harmless child. Only /proc/comm is
        # simulated, so SO_PEERCRED, cgroup and pidfd use the actual kernel.
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path=Path(tmp.name)/"sway.sock"
        child=subprocess.Popen([sys.executable,"-c",
            "import socket,sys; s=socket.socket(socket.AF_UNIX); s.bind(sys.argv[1]); s.listen(); print('ready',flush=True); c,_=s.accept(); c.recv(1); c.close(); import time; time.sleep(60)",str(path)],
            stdout=subprocess.PIPE,text=True)
        def cleanup():
            if child.poll() is None:child.kill()
            child.wait(timeout=3)
            child.stdout.close()
        self.addCleanup(cleanup)
        self.assertEqual(child.stdout.readline().strip(),"ready")
        return tmp.name,path,child

    def test_062b2_real_socket_pins_peer_even_with_ppid_one(self):
        runtime,path,child=self.socket_fixture()
        original=open
        def read(name,*a,**kw):
            if name==f"/proc/{child.pid}/comm":return io.StringIO("sway\n")
            return original(name,*a,**kw)
        with patch.dict(os.environ,XDG_RUNTIME_DIR=runtime,SWAYSOCK=str(path)), \
             patch('builtins.open',side_effect=read), \
             patch.object(supervisor.os,'getppid',return_value=1), \
             patch.object(supervisor.os,'pidfd_open',wraps=os.pidfd_open) as pin:
            sup=supervisor.Supervisor([])
            self.addCleanup(sup.close)
            self.assertIsNotNone(sup.sway_fd)
            fd=sup.sway_fd
            pin.assert_called_once_with(child.pid)
            with patch.object(supervisor.subprocess,'run',side_effect=OSError()) as ipc, \
                 patch.object(supervisor.signal,'pidfd_send_signal') as send, \
                 patch.object(sup,'wait_sway_exit',side_effect=[False,False,True]) as wait:
                self.assertTrue(sup.request_exit())
                self.assertEqual(ipc.call_count,3)
                send.assert_has_calls([call(fd,supervisor.signal.SIGTERM),call(fd,supervisor.signal.SIGKILL)])
                self.assertEqual(wait.call_args_list,[call(fd,0),call(fd,5),call(fd,2)])
                pin.assert_called_once_with(child.pid)
            sup.close()
            with self.assertRaises(OSError):os.fstat(fd)

    def test_062b2_reject_other_uid_cgroup_or_name(self):
        for reason in ("uid","cgroup","name","outside"):
            with self.subTest(reason=reason):
                runtime,path,child=self.socket_fixture()
                original=open
                def read(name,*a,**kw):
                    if name==f"/proc/{child.pid}/comm":
                        return io.StringIO("sh\n" if reason=="name" else "sway\n")
                    if reason=="cgroup" and name==f"/proc/{child.pid}/cgroup":
                        return io.BytesIO(b"0::/unrelated\n")
                    return original(name,*a,**kw)
                with patch.dict(os.environ,XDG_RUNTIME_DIR=runtime if reason!="outside" else runtime+"/other",SWAYSOCK=str(path)), \
                     patch('builtins.open',side_effect=read), \
                     patch.object(supervisor.os,"getuid",return_value=os.getuid()+1 if reason=="uid" else os.getuid()), \
                     patch.object(supervisor.subprocess,"run",return_value=None) as ipc, \
                     patch.object(supervisor.signal,"pidfd_send_signal") as send:
                    sup=supervisor.Supervisor([])
                    self.assertIsNone(sup.sway_fd)
                    self.assertFalse(sup.request_exit())
                    ipc.assert_called_once()
                    send.assert_not_called()

    def test_062b2_ipc_success_still_needs_exit_confirmation(self):
        for confirmed in (True,False):
            with self.subTest(confirmed=confirmed), \
                 patch.object(supervisor.Supervisor,"pin_sway",return_value=123), \
                 patch.object(supervisor.subprocess,"run") as ipc, \
                 patch.object(supervisor.signal,"pidfd_send_signal") as send, \
                 patch.object(supervisor.os,"close") as close:
                sup=supervisor.Supervisor([])
                with patch.object(sup,"wait_sway_exit",side_effect=[False,confirmed,confirmed]) as wait:
                    self.assertEqual(sup.request_exit(),confirmed)
                    ipc.assert_called_once()
                    if confirmed:send.assert_not_called()
                    else:send.assert_called_once_with(123,supervisor.signal.SIGKILL)
                sup.close()
                close.assert_called_once_with(123)

    def test_062b2_esrch_without_poll_confirmation_is_not_success(self):
        with patch.object(supervisor.Supervisor,"pin_sway",return_value=123), \
             patch.object(supervisor.subprocess,"run",side_effect=OSError()), \
             patch.object(supervisor.signal,"pidfd_send_signal",side_effect=ProcessLookupError()) as send, \
             patch.object(supervisor.os,"close"):
            sup=supervisor.Supervisor([])
            with patch.object(sup,"wait_sway_exit",return_value=False) as wait:
                self.assertFalse(sup.request_exit())
                send.assert_called_once_with(123,supervisor.signal.SIGTERM)
                self.assertEqual(wait.call_args_list,[call(123,0),call(123,0)])
            sup.close()

    def test_062b2_without_pidfd_retries_ipc_and_never_signals(self):
        with patch.object(supervisor.Supervisor,"pin_sway",return_value=None) as pin, \
             patch.object(supervisor.subprocess,"run",side_effect=OSError()) as ipc, \
             patch.object(supervisor.signal,"pidfd_send_signal") as send:
            sup=supervisor.Supervisor([],retry=0)
            attempts=[]
            def attempt():
                attempts.append(1)
                if len(attempts)==6:sup.stop()
                return "crash"
            sup.attempt=attempt
            self.assertEqual(sup.run(),0)
            self.assertEqual(len(attempts),6)
            pin.assert_called_once_with()
            self.assertEqual(ipc.call_count,9)
            send.assert_not_called()

    def test_062b2_second_reap_timeout_does_not_abort_recovery(self):
        sup=supervisor.Supervisor([],retry=0,exit_sway=Mock(return_value=True))
        child=Mock()
        child.poll.return_value=None
        child.wait.side_effect=subprocess.TimeoutExpired("fixture",2)
        with patch.object(supervisor,"log") as log:
            sup.reap(child)
            child.terminate.assert_called_once()
            child.kill.assert_called_once()
            self.assertEqual(child.wait.call_args_list,[call(timeout=2),call(timeout=2)])
            log.assert_called_once()
            sup.attempt=lambda: (sup.reap(child),"first frame deadline")[1]
            self.assertEqual(sup.run(),1)
            sup.exit_sway.assert_called_once()

    def test_062b2_retry_reset_precedes_delay_after_long_good_run(self):
        now=[0.]
        sup=supervisor.Supervisor([],clock=lambda:now[0],exit_sway=Mock(return_value=False))
        times=[]
        def attempt():
            if len(times)==4:now[0]+=supervisor.WINDOW+1
            times.append(now[0])
            if len(times)==6:sup.stop()
            return "crash"
        sup.attempt=attempt
        with patch.object(supervisor.time,"sleep",side_effect=lambda n:now.__setitem__(0,now[0]+n)):
            self.assertEqual(sup.run(),0)
        self.assertAlmostEqual(times[5]-times[4],1.)

    def test_062b2_ready_fd_private_before_qt_import(self):
        # Stop at the first Qt import: no QML or live desktop.
        import ast
        import builtins
        source=Path(__file__).resolve().parents[1]/"main.py"
        fn=next(n for n in ast.parse(source.read_text()).body if isinstance(n,ast.FunctionDef) and n.name=="run_qt")
        ns={"os":os,"sys":sys}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(source),"exec"),ns)
        read,write=os.pipe()
        try:
            os.set_inheritable(write,True)
            original=builtins.__import__
            class Checked(Exception):pass
            def import_module(name,*args,**kw):
                if name.startswith("PySide6"):
                    self.assertNotIn("SKLO_SHELL_READY_FD",os.environ)
                    self.assertFalse(os.get_inheritable(write))
                    raise Checked
                return original(name,*args,**kw)
            with patch.dict(os.environ,SKLO_SHELL_READY_FD=str(write)), \
                 patch("builtins.__import__",side_effect=import_module):
                with self.assertRaises(Checked):ns["run_qt"]({"renderer":"software"},None,None)
        finally:
            os.close(read);os.close(write)

    def test_real_pidfd_poll_confirms_only_exit(self):
        # Harmless child, not actual sway. Exercise the actual poll path.
        child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        fd = None
        try:
            fd = os.pidfd_open(child.pid)
            sup = supervisor.Supervisor([])
            self.assertFalse(sup.wait_sway_exit(fd, .02))
            child.terminate()
            self.assertTrue(sup.wait_sway_exit(fd, 2))
            child.wait(timeout=2)
            self.assertTrue(sup.wait_sway_exit(fd, 0))
        finally:
            if fd is not None:
                os.close(fd)
            if child.poll() is None:
                child.kill()
                child.wait(timeout=2)

    def test_poll_error_does_not_confirm_exit(self):
        sup = supervisor.Supervisor([])
        poller = Mock()
        poller.poll.return_value = [(123, supervisor.select.POLLNVAL)]
        with patch.object(supervisor.select, 'poll', return_value=poller):
            with self.assertRaises(OSError):
                sup.wait_sway_exit(123, 1)

    def test_backoff_is_bounded_and_stop_interrupts_it(self):
        now=[0.0]
        sup=supervisor.Supervisor([],clock=lambda:now[0],exit_sway=Mock(return_value=False))
        times=[]
        def attempt():
            times.append(now[0])
            if len(times)==11:sup.stop()
            return 'crash'
        sup.attempt=attempt
        def sleep(seconds):now[0]+=seconds
        with patch.object(supervisor.time,'sleep',side_effect=sleep):
            self.assertEqual(sup.run(),0)
        gaps=[round(b-a,3) for a,b in zip(times,times[1:])]
        self.assertEqual(gaps,[1,1,1,2,4,8,16,30,30,30])

    def test_rolling_window(self):
        sup = supervisor.Supervisor([], retry=0, clock=Mock(side_effect=[0, 0, 0, 90, 90, 90, 181, 181, 181, 182, 182, 182, 183, 183, 183]), exit_sway=Mock(return_value=True))
        # Use retry=0 so there are three clock reads per failure at most.
        times = iter([0, 90, 181, 182])
        now = [0]
        sup.clock = lambda: now[0]
        def attempt():
            now[0] = next(times)
            return 'crash'
        sup.attempt = Mock(side_effect=attempt)
        self.assertEqual(sup.run(), 1)
        self.assertEqual(sup.attempt.call_count, 4)
        sup.exit_sway.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
