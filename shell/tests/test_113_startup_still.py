# SPDX-License-Identifier: GPL-2.0-or-later
"""Нерухома заставка збігається з темою Plymouth і зникає після першого кадру."""
import importlib.util
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SHELL = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StartupStillTests(unittest.TestCase):
    def test_png_matches_theme(self):
        from PySide6.QtGui import QImage
        saved = QImage(str(SHELL / "startup/splash.png")).convertToFormat(QImage.Format.Format_RGB888)
        self.assertEqual((saved.width(), saved.height()), (1536, 2048))
        self.assertEqual(saved, load("still", SHELL / "startup/make-still.py").still())
        self.assertEqual(saved.pixelColor(0, 0).name(), "#000000")

    def test_layout_constants_follow_plymouth_script(self):
        script = (SHELL.parent / "plymouth/sklo-pad/sklo-pad.script").read_text()
        for part in ("H * 0.26", "Math.Int(12 * sc)", "Math.Int(16 * sc)", "Math.Int(18 * sc)", "(0.52 + 0.48 * v) * 0.65"):
            self.assertIn(part, script)

    def test_background_replaced_after_first_frame_only(self):
        module = load("supervisor113", SHELL / "bin/shell-supervisor.py")
        def run(code):
            sup = module.Supervisor(["python3", "-c", code], exit_sway=lambda: True)
            with patch.object(sup, "plain_background") as plain:
                sup.attempt()
            return plain.call_count
        self.assertEqual(run("import os;os.write(int(os.environ['SKLO_SHELL_READY_FD']),b'1')"), 1)
        self.assertEqual(run("pass"), 0)

    def test_swaymsg_failure_is_not_fatal(self):
        module = load("supervisor113b", SHELL / "bin/shell-supervisor.py")
        sup = module.Supervisor([], exit_sway=lambda: True)
        with patch.object(module.time, "sleep"), \
                patch.object(module.subprocess, "run", side_effect=subprocess.TimeoutExpired("swaymsg", 2)) as run:
            sup.plain_background()
        self.assertEqual(run.call_args.args[0][-1], "output * bg #000000 solid_color")


if __name__ == "__main__":
    unittest.main()
