# SPDX-License-Identifier: GPL-2.0-or-later
"""Запис яскравості: sysfs, а без права на нього — зрозуміла відмова."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import backlight


class BacklightWriteTests(unittest.TestCase):
    def test_sysfs_first_and_error_when_both_refuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = Path(tmp) / "brightness"
            node.write_text("90")
            with patch.dict(sys.modules, {"gi": None}):
                backlight.set_brightness(12, node)
                self.assertEqual(node.read_text()[:2], "12")
                missing = Path(tmp) / "none"
                with self.assertRaises(backlight.BacklightError):
                    backlight.set_brightness(12, missing)
                self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
