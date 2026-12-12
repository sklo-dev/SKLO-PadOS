"""Supervisor tests: real harmless child processes, no sway/systemd."""
import importlib.util
import os
from pathlib import Path
import subprocess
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

    def test_failed_ipc_signals_only_verified_parent(self):
        sup=supervisor.Supervisor([])
        with patch.object(supervisor.subprocess,'run',side_effect=subprocess.CalledProcessError(1,'swaymsg')) as run, \
             patch.object(supervisor.os,'getppid',return_value=2345), \
             patch.object(supervisor.os,'pidfd_open',return_value=123) as pin, \
             patch('builtins.open',mock_open(read_data='sway\n')) as proc, \
             patch.object(supervisor.os,'close') as close, \
             patch.object(supervisor.signal,'pidfd_send_signal') as send, \
             patch.object(sup,'wait_sway_exit',return_value=True) as wait:
            self.assertTrue(sup.request_exit())
            self.assertEqual(run.call_count,3)
            wait.assert_called_once_with(123,5)
            pin.assert_called_once_with(2345)
            proc.assert_called_once_with('/proc/2345/comm',encoding='ascii')
            send.assert_called_once_with(123,supervisor.signal.SIGTERM)
            close.assert_called_once_with(123)

    def test_unsafe_parent_retries_shell_instead_of_exiting(self):
        sup=supervisor.Supervisor([],retry=0)
        attempts=[]
        def attempt():
            attempts.append(1)
            if len(attempts)==6:sup.stop()
            return 'crash'
        sup.attempt=attempt
        with patch.object(supervisor.subprocess,'run',side_effect=subprocess.TimeoutExpired('swaymsg',1)) as run, \
             patch.object(supervisor.os,'getppid',return_value=2345), \
             patch.object(supervisor.os,'pidfd_open',return_value=123), \
             patch('builtins.open',mock_open(read_data='bash\n')), \
             patch.object(supervisor.os,'close'), \
             patch.object(supervisor.signal,'pidfd_send_signal') as send:
            self.assertEqual(sup.run(),0)
            self.assertEqual(len(attempts),6)
            run.assert_not_called()
            send.assert_not_called()

    def test_parent_one_changed_or_signal_failure_is_not_success(self):
        for parent,name,send_error in (([1],'sway',None),([2345,3456],'sway',None),
                                       ([2345,2345],'sway',ProcessLookupError())):
            with self.subTest(parent=parent):
                sup=supervisor.Supervisor([])
                with patch.object(supervisor.subprocess,'run',side_effect=OSError()), \
                     patch.object(supervisor.os,'getppid',side_effect=parent), \
                     patch.object(supervisor.os,'pidfd_open',return_value=123) as pin, \
                     patch('builtins.open',mock_open(read_data=name+'\n')), \
                     patch.object(supervisor.os,'close'), \
                     patch.object(supervisor.signal,'pidfd_send_signal',side_effect=send_error) as send, \
                     patch.object(sup,'wait_sway_exit',return_value=False):
                    self.assertFalse(sup.request_exit())
                    if parent[0]==1:pin.assert_not_called()
                    if send_error is None:send.assert_not_called()

    def test_term_timeout_escalates_to_kill_on_same_pidfd(self):
        for confirmed in (True, False):
            with self.subTest(confirmed=confirmed):
                sup = supervisor.Supervisor([])
                with patch.object(supervisor.subprocess, 'run', side_effect=OSError()), \
                     patch.object(supervisor.os, 'getppid', return_value=2345), \
                     patch.object(supervisor.os, 'pidfd_open', return_value=123) as pin, \
                     patch('builtins.open', mock_open(read_data='sway\n')), \
                     patch.object(supervisor.os, 'close') as close, \
                     patch.object(supervisor.signal, 'pidfd_send_signal') as send, \
                     patch.object(sup, 'wait_sway_exit', side_effect=[False, confirmed]) as wait:
                    self.assertEqual(sup.request_exit(), confirmed)
                    pin.assert_called_once_with(2345)
                    send.assert_has_calls([call(123, supervisor.signal.SIGTERM),
                                           call(123, supervisor.signal.SIGKILL)])
                    self.assertEqual(send.call_count, 2)
                    self.assertEqual(wait.call_args_list, [call(123, 5), call(123, 2)])
                    close.assert_called_once_with(123)

    def test_ipc_pins_before_request_and_waits_for_confirmed_exit(self):
        for exited in (True, False):
            with self.subTest(exited=exited):
                sup = supervisor.Supervisor([])
                order = []
                def pin(pid):
                    order.append('pin')
                    return 123
                def run(*args, **kwargs):
                    order.append('ipc')
                with patch.object(supervisor.subprocess, 'run', side_effect=run), \
                     patch.object(supervisor.os, 'getppid', return_value=2345), \
                     patch.object(supervisor.os, 'pidfd_open', side_effect=pin), \
                     patch('builtins.open', mock_open(read_data='sway\n')), \
                     patch.object(supervisor.os, 'close') as close, \
                     patch.object(supervisor.signal, 'pidfd_send_signal') as send, \
                     patch.object(sup, 'wait_sway_exit', side_effect=[exited, True]) as wait:
                    self.assertTrue(sup.request_exit())
                    self.assertEqual(order, ['pin', 'ipc'])
                    if exited:
                        send.assert_not_called()
                        wait.assert_called_once_with(123, 5)
                    else:
                        send.assert_called_once_with(123, supervisor.signal.SIGKILL)
                        self.assertEqual(wait.call_args_list, [call(123, 5), call(123, 2)])
                    close.assert_called_once_with(123)

    def test_unavailable_pidfd_retries_shell_instead_of_exiting(self):
        sup = supervisor.Supervisor([], retry=0)
        attempts = []
        def attempt():
            attempts.append(1)
            if len(attempts) == 6:
                sup.stop()
            return 'crash'
        sup.attempt = attempt
        with patch.object(supervisor.os, 'getppid', return_value=2345), \
             patch.object(supervisor.os, 'pidfd_open', side_effect=OSError()) as pin, \
             patch.object(supervisor.subprocess, 'run') as run, \
             patch.object(supervisor.signal, 'pidfd_send_signal') as send:
            self.assertEqual(sup.run(), 0)
            self.assertEqual(len(attempts), 6)
            self.assertEqual(pin.call_count, 3)
            run.assert_not_called()
            send.assert_not_called()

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
