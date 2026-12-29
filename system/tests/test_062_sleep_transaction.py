# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the actual transaction worker without invoking live services."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
from threading import Event
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'usr/local/sbin'))
from sklo_power_state import SuspendTransaction, sleep_status, request_sleep


class TransactionTests(unittest.TestCase):
    def test_probe_preparing_and_jobs(self):
        for prop, jobs, expected in [
            ('b true', '', 'busy'),
            ('b false', '42 suspend.target start waiting\n', 'busy'),
            ('b false', '42 systemd-suspend.service start running\n', 'busy'),
            ('b false', '42 unrelated.service start running\n', 'idle'),
            ('b false', '', 'idle'),
            ('garbage', '', 'unknown'),
            ('garbage', '42 suspend.target start waiting\n', 'busy'),
            ('b false', 'unrecognized format\n42 suspend.target start waiting\n', 'busy'),
            ('b false', 'unrecognized format\n', 'unknown'),
        ]:
            with self.subTest(prop=prop, jobs=jobs):
                with patch('sklo_power_state.subprocess.run', side_effect=[
                    subprocess.CompletedProcess([], 0, prop),
                    subprocess.CompletedProcess([], 0, jobs),
                ]) as run:
                    self.assertEqual(sleep_status(), expected)
                    self.assertEqual(run.call_args_list[0].kwargs['timeout'], 3)
                    if prop == 'b false':
                        self.assertEqual(run.call_args_list[1].kwargs['timeout'], 2)

    def test_request_result(self):
        for outcome, expected in [
            (OSError(), 'not-sent'),
            (subprocess.TimeoutExpired('busctl', 3), 'uncertain'),
            (subprocess.CompletedProcess([], 1), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Access denied'), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Operation inhibited'), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Operation not permitted'), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Permission denied'), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Access denied due to active block inhibitor'), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Operation not supported'), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr="Call failed: Sleep verb 'suspend' is disabled by config"), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr="Call failed: Sleep verb 'suspend' is not configured or configuration is not supported by kernel"), 'refused'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Action suspend already in progress, refusing requested suspend operation.'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Operation already in progress'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Already in progress'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Software caused connection abort'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Unexpected diagnostic'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Failed to read inhibitor status'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Access denied while reading reply'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Call failed: Connection timed out'), 'uncertain'),
            (subprocess.CompletedProcess([], 1, stderr='Failed to connect to bus: No such file or directory'), 'uncertain'),
            (subprocess.CompletedProcess([], -15, stderr='Call failed: Access denied'), 'uncertain'),
            (subprocess.CompletedProcess([], 0), 'accepted'),
        ]:
            with self.subTest(expected=expected):
                with patch('sklo_power_state.subprocess.run', side_effect=[outcome] if isinstance(outcome, BaseException) else None, return_value=outcome):
                    self.assertEqual(request_sleep(), expected)

    def test_062b2_already_in_progress_observes_busy_then_idle(self):
        with ThreadPoolExecutor(max_workers=1) as pool, patch("sklo_power_state.subprocess.run",return_value=subprocess.CompletedProcess([],1,stderr="Call failed: Operation already in progress")):
            tx=SuspendTransaction(probe=Mock(side_effect=["idle","busy","idle"]),submit=request_sleep,executor=pool)
            self.assertTrue(tx.request(0))
            tx.future.result(timeout=2);tx.poll(0)
            self.assertEqual(tx.result,"uncertain")
            tx.future.result(timeout=2);tx.poll(1)
            self.assertTrue(tx.pending)
            self.assertFalse(tx.wake_allowed)
            tx.poll(2);tx.future.result(timeout=2);tx.poll(3)
            self.assertFalse(tx.pending)
            self.assertTrue(tx.wake_allowed)

    def test_worker_pending_cancel_before_send(self):
        entered, release = Event(), Event()
        def probe():
            entered.set()
            if not release.wait(5):
                raise RuntimeError('test timeout')
            return 'idle'
        submit = Mock(return_value='accepted')
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx = SuspendTransaction(probe=probe, submit=submit, executor=pool)
            try:
                self.assertTrue(tx.request(0))
                self.assertTrue(entered.wait(2))
                tx.poll(20)
                self.assertTrue(tx.pending)
                self.assertFalse(tx.request(21))
                tx.wake()
            finally:
                release.set()
            tx.future.result(timeout=2)
            tx.poll(22)
            self.assertFalse(tx.pending)
            self.assertTrue(tx.wake_allowed)
            submit.assert_not_called()

    def test_external_sleep_no_own_submission(self):
        submit = Mock(return_value='accepted')
        probe = Mock(side_effect=['busy', 'busy', 'idle'])
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx = SuspendTransaction(probe=probe, submit=submit, executor=pool)
            self.assertTrue(tx.request(0))
            tx.future.result(timeout=2)
            tx.poll(1)
            tx.wake()
            self.assertFalse(tx.wake_allowed)
            tx.future.result(timeout=2)
            tx.poll(2)
            self.assertTrue(tx.pending)
            self.assertFalse(tx.request(2))
            tx.poll(3)
            tx.future.result(timeout=2)
            tx.poll(4)
            self.assertFalse(tx.pending)
            self.assertTrue(tx.wake_allowed)
            submit.assert_not_called()

    def test_refused_closes_transaction_and_allows_next_request(self):
        log = Mock()
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx = SuspendTransaction(log=log, probe=lambda:'idle',
                                    submit=Mock(return_value='refused'), executor=pool)
            self.assertTrue(tx.request(0))
            tx.future.result(timeout=2);tx.poll(1)
            self.assertFalse(tx.pending)
            self.assertTrue(tx.wake_allowed)
            self.assertIsNone(tx.future)
            log.assert_called_with('suspend request refused')
            self.assertTrue(tx.request(301))
            tx.future.result(timeout=2);tx.poll(302)
            self.assertFalse(tx.pending)

    def test_uncertain_requires_three_consecutive_idle_observations(self):
        probe = Mock(side_effect=['idle','idle','unknown','idle','idle','idle'])
        log = Mock()
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx = SuspendTransaction(log=log,probe=probe,submit=lambda:'uncertain',executor=pool)
            self.assertTrue(tx.request(0))
            self.assertTrue(tx.wake_allowed) # unknown before submission result
            tx.future.result(timeout=2);tx.poll(0)
            for i,expected in enumerate((1,0,1,2,3)):
                now=i*2+1
                tx.future.result(timeout=2);tx.poll(now)
                self.assertEqual(tx.idle_count,expected)
                self.assertTrue(tx.wake_allowed)
                if expected<3:
                    self.assertTrue(tx.pending)
                    self.assertFalse(tx.request(now))
                    tx.poll(now+.9)
                    self.assertIsNone(tx.future)
                    tx.poll(now+1)
                else:
                    self.assertFalse(tx.pending)
            log.assert_called_with('suspend request uncertain; three idle observations, no sleep confirmed')

    def test_accepted_idle_then_busy_resume_idle(self):
        probe = Mock(side_effect=['idle', 'idle', 'busy', 'idle'])
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx = SuspendTransaction(probe=probe, submit=lambda: 'accepted', executor=pool)
            tx.request(0); tx.future.result(timeout=2); tx.poll(0)
            tx.future.result(timeout=2); tx.poll(1)
            self.assertTrue(tx.pending)
            self.assertEqual(tx.idle_count, 1)
            self.assertFalse(tx.request(1))
            tx.poll(2); tx.future.result(timeout=2); tx.poll(3)
            self.assertTrue(tx.pending)
            self.assertTrue(tx.saw_busy)
            self.assertEqual(tx.idle_count, 0)
            self.assertFalse(tx.wake_allowed)
            tx.resumed()
            self.assertTrue(tx.resume_seen)
            tx.poll(4); tx.future.result(timeout=2); tx.poll(5)
            self.assertFalse(tx.pending)
            self.assertTrue(tx.wake_allowed)

    def test_accepted_requires_three_consecutive_idle_observations(self):
        for observations in (['idle'] * 3, ['idle', 'unknown', 'idle', 'idle', 'idle']):
            with self.subTest(observations=observations):
                log = Mock()
                probe = Mock(side_effect=['idle', *observations])
                with ThreadPoolExecutor(max_workers=1) as pool:
                    tx = SuspendTransaction(log=log, probe=probe, submit=lambda: 'accepted', executor=pool)
                    tx.request(0); tx.future.result(timeout=2); tx.poll(0)
                    for i, status in enumerate(observations):
                        now = i * 2 + 1
                        tx.future.result(timeout=2); tx.poll(now)
                        self.assertEqual(tx.pending, i < len(observations) - 1)
                        if tx.pending:
                            self.assertFalse(tx.request(now))
                            tx.poll(now + 1)
                    self.assertEqual(tx.idle_count, tx.IDLE_CONFIRMATIONS)
                    log.assert_called_with('suspend request accepted; three idle observations, no sleep confirmed')

    def test_accepted_resume_without_busy_confirms_on_first_idle(self):
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx = SuspendTransaction(probe=lambda:'idle', submit=lambda:'accepted', executor=pool)
            tx.request(0); tx.future.result(timeout=2); tx.poll(0)
            tx.resumed()
            tx.future.result(timeout=2); tx.poll(1)
            self.assertFalse(tx.pending)
            self.assertEqual(tx.idle_count, 1)

    def test_uncertain_unknown_never_clears_and_busy_then_unknown_allows_wake(self):
        probe=Mock(side_effect=['idle','unknown','busy','unknown','idle'])
        with ThreadPoolExecutor(max_workers=1) as pool:
            tx=SuspendTransaction(probe=probe,submit=lambda:'uncertain',executor=pool)
            tx.request(0);tx.future.result(timeout=2);tx.poll(0)
            for i,status in enumerate(('unknown','busy','unknown','idle')):
                now=1000+i*10
                tx.future.result(timeout=2);tx.poll(now)
                self.assertEqual(tx.observed,status)
                self.assertEqual(tx.wake_allowed,status!='busy')
                self.assertEqual(tx.pending,status!='idle')
                if tx.pending:
                    self.assertFalse(tx.request(now))
                    tx.poll(now+1)

    def test_probe_jobs_positive_even_when_logind_unreachable(self):
        with patch('sklo_power_state.subprocess.run',side_effect=[
            subprocess.TimeoutExpired('busctl',3),
            subprocess.CompletedProcess([],0,'42 suspend.target start waiting\n'),
        ]):
            self.assertEqual(sleep_status(),'busy')


if __name__ == '__main__':
    unittest.main()
