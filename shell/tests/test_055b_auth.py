# SPDX-License-Identifier: GPL-2.0-or-later
import errno
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from vault_auth import UnlockThrottle, MAX_DELAY, MAX_FAILURES

class AuthRecoveryTests(unittest.TestCase):
    def test_temporary_reservation_error_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            now=[100.]
            gate=UnlockThrottle(Path(tmp),clock=lambda:now[0])
            self.assertTrue(gate._ready.wait(3))
            for _ in range(4):
                token=gate.begin(now[0])
                self.assertTrue(gate.reserve(token,now[0]))
                self.assertTrue(gate.record(token,now[0],"password"))
                gate.finish(token,now[0],"password")
            token=gate.begin(now[0])
            with patch.object(gate,"_save",side_effect=OSError(errno.ENOSPC,"fixture")):
                self.assertFalse(gate.reserve(token,now[0]))
                gate.finish(token,now[0],"error")
                self.assertGreaterEqual(gate.failures,4)
                self.assertIsNone(gate.begin(now[0]))
                now[0]+=MAX_DELAY
                token=gate.begin(now[0])
                self.assertIsNotNone(token)
                self.assertFalse(gate.reserve(token,now[0]))
                gate.finish(token,now[0],"error")
                self.assertIsNone(gate.begin(now[0]))
            now[0]+=MAX_DELAY
            token=gate.begin(now[0])
            self.assertIsNotNone(token)
            self.assertTrue(gate.reserve(token,now[0]))
            self.assertGreaterEqual(gate.failures,4)
            self.assertFalse(gate.error)
            self.assertTrue(gate.record(token,now[0],"ok"))
            gate.finish(token,now[0],"ok")
            self.assertEqual(gate.failures,0)
