# SPDX-License-Identifier: GPL-2.0-or-later
from pathlib import Path
import unittest

UNIT = Path(__file__).resolve().parents[1] / "etc/systemd/system/sklo-cstate-limit.service"


class CstateLimit(unittest.TestCase):
    def test_deep_idle_stays_forbidden_when_the_service_stops(self):
        lines = UNIT.read_text().splitlines()
        self.assertTrue(any(l.startswith("ExecStart=") and "state[2-9]/disable" in l and "echo 1" in l for l in lines))
        self.assertFalse([l for l in lines if l.startswith("ExecStop") or "echo 0" in l])


if __name__ == "__main__":
    unittest.main()
