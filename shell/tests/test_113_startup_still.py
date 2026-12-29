# SPDX-License-Identifier: GPL-2.0-or-later
"""Кадр старту: справжні шпалери, напис заставки, тема оболонки; зникає після першого кадру."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class StartupStillTests(unittest.TestCase):
    def test_png_matches_wallpaper_and_theme(self):
        from PySide6.QtGui import QImage
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([sys.executable, "-B", str(SHELL / "startup/make-still.py"), temp],
                           check=True, timeout=60, capture_output=True)
            for tone in ("day", "night"):
                saved, fresh = (QImage(str(folder / f"start-{tone}.png")).convertToFormat(QImage.Format.Format_RGB888)
                                for folder in (SHELL / "startup", Path(temp)))
                self.assertEqual((saved.width(), saved.height()), (1536, 2048))
                self.assertEqual(saved, fresh, "перегенерувати: shell/startup/make-still.py")

    def test_tone_follows_the_shell(self):
        import startup_still
        from theme_preference import save_tone
        with tempfile.TemporaryDirectory() as temp:
            config = Path(temp) / "shell.json"
            clock = Mock(); clock.tone.return_value = "day"
            self.assertEqual(startup_still.choose(temp, config, clock), "day")
            clock.tone.return_value = None
            self.assertEqual(startup_still.choose(temp, config, clock), "night")
            config.write_text('{"tone":"day"}')
            self.assertEqual(startup_still.choose(temp, config, clock), "day")
            save_tone(temp, "night")
            self.assertEqual(startup_still.choose(temp, config, clock), "night")

    def test_prepare_links_a_real_still_and_survives_errors(self):
        import startup_still
        with tempfile.TemporaryDirectory() as temp:
            link, warmer = Path(temp) / "start.png", Mock()
            for tone in ("day", "night", "day"):
                with patch.object(startup_still, "choose", return_value=tone):
                    self.assertEqual(startup_still.prepare(temp, temp, warmer), tone)
                self.assertEqual(link.resolve(), SHELL / f"startup/start-{tone}.png")
                self.assertTrue(link.is_file())
            with patch.object(startup_still, "choose", side_effect=RuntimeError):
                self.assertEqual(startup_still.prepare(temp, temp, warmer), "night")
            self.assertIsNone(startup_still.prepare(Path(temp) / "missing", temp, warmer))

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
