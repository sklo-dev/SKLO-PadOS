# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional offscreen integration smoke test of the actual CLI and QML."""
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]


@unittest.skipUnless(importlib.util.find_spec("PySide6") is not None, "Потрібний PySide6")
class QmlSmokeTests(unittest.TestCase):
    def test_charging_100_text_clears_bolt_and_frame(self):
        # Compare actual 13pt label ink with the battery frame and bolt.
        # The new percentage label is outside the frame, never squeezed.
        code = '''
import sys
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication, QFontMetricsF
from PySide6.QtQuick import QQuickView
from main import HERE, load_config
app = QGuiApplication([])
view = QQuickView()
live = {"clock": "12:34", "date": "Субота, 5 грудня", "tone": "day",
        "battery": {"state": "charging", "percent": 100, "severity": "normal"},
        "wifi": {"state": "up", "arcs": 3}, "bluetooth": "on"}
view.setInitialProperties({"settings": load_config(HERE / "config/shell.example.json"),
                           "live": live, "asyncAssets": False})
view.setSource(QUrl.fromLocalFile(str(HERE / "qml/Main.qml")))
assert view.status() == QQuickView.Status.Ready, view.errors()
root=view.rootObject()
label=root.findChild(QObject,"batteryLabel")
frame=root.findChild(QObject,"batteryFrame")
bolt=root.findChild(QObject,"batteryBolt")
fill=root.findChild(QObject,"batteryFill")
assert label and frame and bolt and fill
assert label.property("text")=="100%" and label.property("logicalSize")==13
assert label.property("weight")==600
bounds=QFontMetricsF(label.property("font")).tightBoundingRect("100%")
left=label.property("x")+bounds.left()
right=label.property("x")+bounds.right()
frame_right=frame.property("x")+frame.property("width")
bolt_right=bolt.property("x")+bolt.property("width")
assert left>frame_right>bolt_right,(left,frame_right,bolt_right)
assert right<=88,(right,88)
assert abs(fill.property("width")-30*40/42)<1e-6
print(f"100% ink: {left}..{right}; gap to frame: {left-frame_right:.2f}pt")
'''
        result = subprocess.run([sys.executable, "-c", code], cwd=SHELL,
                                env={**os.environ, "QT_QPA_PLATFORM": "offscreen",
                                     "QT_QUICK_BACKEND": "software", "QML_DISABLE_DISK_CACHE": "1",
                                     "PYTHONDONTWRITEBYTECODE": "1"},
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_both_screens_and_tones_render_without_qml_warnings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "sys/class/power_supply/tablet"
            battery.mkdir(parents=True)
            for name, value in (("type", "Battery"), ("scope", "System"),
                                ("capacity", "100"), ("status", "Charging")):
                (battery / name).write_text(value)
            for screen, tone in (("home", "day"), ("apps", "night"), ("settings", "night")):
                with self.subTest(screen=screen, tone=tone):
                    png = root / f"{screen}-{tone}.png"
                    result = subprocess.run(
                        [sys.executable, str(SHELL / "main.py"), "--config",
                         str(SHELL / "config/shell.example.json"), "--screen", screen,
                         "--tone", tone, "--fake-root", str(root), "--screenshot", str(png)],
                        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                        capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertNotIn("Помилка", result.stderr)
                    self.assertNotIn(".qml:", result.stderr)
                    data = png.read_bytes()
                    self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                    self.assertEqual(struct.unpack(">II", data[16:24]), (1536, 2048))


if __name__ == "__main__":
    unittest.main()
