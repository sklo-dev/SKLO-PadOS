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
    def test_charging_fill_geometry_and_label_clearance(self):
        code = '''
from PySide6.QtCore import QObject, QUrl
from PySide6.QtGui import QGuiApplication, QFontMetricsF
from PySide6.QtQuick import QQuickView
from main import HERE, load_config
app = QGuiApplication([])
view = QQuickView()
live = {"clock": "12:34", "date": "Субота, 5 грудня", "tone": "day",
        "battery": {"state": "charging", "percent": 100, "severity": "normal"},
        "wifi": {"state": "up", "arcs": 3}, "bluetooth": "on"}
view.setInitialProperties({"settings": load_config(HERE / "tests/legacy-shell.json"),
                           "live": live, "asyncAssets": False})
view.setSource(QUrl.fromLocalFile(str(HERE / "qml/Main.qml")))
assert view.status() == QQuickView.Status.Ready, view.errors()
root=view.rootObject()
label=root.findChild(QObject,"batteryLabel")
frame=root.findChild(QObject,"batteryFrame")
bolt=root.findChild(QObject,"batteryBolt")
fill=root.findChild(QObject,"batteryFill")
assert label and frame and bolt and fill
assert label.property("text")=="100" and label.property("logicalSize")==11
assert label.property("weight")==700
bounds=QFontMetricsF(label.property("font")).tightBoundingRect("100")
left=label.property("x")+bounds.left()
right=label.property("x")+bounds.right()
frame_right=frame.property("x")+frame.property("width")
bolt_right=bolt.property("x")+bolt.property("width")
# 101: native capsule; the number is inside, the power glyph left of it.
assert frame.property("x")<left<right<frame_right and bolt_right<=frame.property("x"),(left,right,bolt_right,frame_right)
assert frame.property("width")==30 and frame.property("height")==16

def fill_rect():
    return tuple(fill.property(key) for key in ("x", "y", "width", "height", "radius"))

fx, fy, fw, fh, fr = fill_rect()
gaps = (fx - frame.property("x"), fy - frame.property("y"),
        frame_right - (fx + fw), frame.property("y") + frame.property("height") - (fy + fh))
assert min(gaps) > 0 and max(gaps) - min(gaps) <= .1, gaps

for percent, severity in ((100, "normal"), (80, "normal"), (15, "low"), (5, "critical")):
    live["battery"] = dict(state="charging", percent=percent, severity=severity)
    root.setProperty("live", dict(live))
    px, py, pw, ph, pr = fill_rect()
    assert abs(pw - fw * percent / 100) <= .1, (percent, pw)
    assert abs((py + ph / 2) - (bolt.property("y") + bolt.property("height") / 2)) <= .1
    assert abs(pr - min(fr, pw / 2)) <= .1, (percent, pr)
print(f"100% ink inside frame: {left}..{right}; frame right {frame_right:.2f}pt")
'''
        result = subprocess.run([sys.executable, "-c", code], cwd=SHELL,
                                env={**os.environ, "QT_QPA_PLATFORM": "offscreen",
                                     "QT_QUICK_BACKEND": "software", "QML_DISABLE_DISK_CACHE": "1",
                                     "PYTHONDONTWRITEBYTECODE": "1"},
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_both_screens_and_tones_render_without_qml_warnings(self):
        from PySide6.QtGui import QImage

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            battery = root / "sys/class/power_supply/tablet"
            battery.mkdir(parents=True)
            for name, value in (("type", "Battery"), ("scope", "System"),
                                ("capacity", "100"), ("status", "Charging")):
                (battery / name).write_text(value)
            for screen, tone in (("home", "day"), ("apps", "day"),
                                 ("home", "night"), ("apps", "night"), ("settings", "night")):
                with self.subTest(screen=screen, tone=tone):
                    png = root / f"{screen}-{tone}.png"
                    result = subprocess.run(
                        [sys.executable, str(SHELL / "main.py"), "--config",
                         str(SHELL / "tests/legacy-shell.json"), "--screen", screen,
                         "--tone", tone, "--fake-root", str(root), "--screenshot", str(png)],
                        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                        capture_output=True, text=True, timeout=20)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertNotIn("Помилка", result.stderr)
                    self.assertNotIn(".qml:", result.stderr)
                    data = png.read_bytes()
                    self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                    self.assertEqual(struct.unpack(">II", data[16:24]), (1536, 2048))
            for tone in ("day", "night"):
                with self.subTest(wallpaper=tone):
                    home = QImage(str(root / f"home-{tone}.png"))
                    apps = QImage(str(root / f"apps-{tone}.png"))
                    self.assertFalse(home.isNull() or apps.isNull())
                    # 101: both screens share the flat canvas above the waves
                    # (their waves differ, as in the prototype).
                    margin = (8, 64, 32, 900)
                    self.assertTrue(home.copy(*margin) == apps.copy(*margin))


if __name__ == "__main__":
    unittest.main()
