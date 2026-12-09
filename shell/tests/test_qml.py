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
import xml.etree.ElementTree as ET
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
assert label.property("text")=="100" and label.property("logicalSize")==12
assert label.property("weight")==600
bounds=QFontMetricsF(label.property("font")).tightBoundingRect("100")
left=label.property("x")+bounds.left()
right=label.property("x")+bounds.right()
frame_right=frame.property("x")+frame.property("width")
bolt_right=bolt.property("x")+bolt.property("width")
assert frame.property("x")<left<right<=bolt.property("x")<bolt_right<frame_right,(left,right,bolt_right,frame_right)
reference = ET.parse(HERE / "icons/status-symbols.svg").getroot()
outline = ET.parse(HERE / "icons/status-battery-outline.svg").getroot()
svg_x, svg_y, svg_width, _ = map(float, outline.get("viewBox").split())
scale = frame.property("width") / svg_width

def rect(element):
    return tuple(float(element.get(key)) for key in ("x", "y", "width", "height", "rx"))

def fill_rect():
    return tuple(fill.property(key) for key in ("x", "y", "width", "height", "radius"))

frame_x, frame_y = frame.property("x"), frame.property("y")
x, y, w, h, r = rect(outline[0][0])
half_stroke = float(outline[0].get("stroke-width")) / 2
inner_left = frame_x + (x - svg_x + half_stroke) * scale
inner_top = frame_y + (y - svg_y + half_stroke) * scale
inner_right = inner_left + (w - 2 * half_stroke) * scale
inner_bottom = inner_top + (h - 2 * half_stroke) * scale
fx, fy, fw, fh, fr = fill_rect()
gaps = (fx - inner_left, fy - inner_top, inner_right - (fx + fw), inner_bottom - (fy + fh))
assert min(gaps) > 0 and max(gaps) - min(gaps) <= .1, gaps
assert abs(fr - ((r - half_stroke) * scale - gaps[0])) <= .1, (fr, r, gaps)

rx, ry, rw, rh, rr = rect(reference[1])
expected = (frame_x + (rx - svg_x) * scale, frame_y + (ry - svg_y) * scale,
            rw * scale, rh * scale, rr * scale)
assert all(abs(actual - ref) <= .1 for actual, ref in zip(fill_rect(), expected)), (fill_rect(), expected)

for percent, severity in ((100, "normal"), (80, "normal"), (15, "low"), (5, "critical")):
    live["battery"] = dict(state="charging", percent=percent, severity=severity)
    root.setProperty("live", dict(live))
    bx, by, bw, bh = (bolt.property(key) for key in ("x", "y", "width", "height"))
    px, py, pw, ph, pr = fill_rect()
    assert abs(pw - fw * percent / 100) <= .1, (percent, pw)
    assert bx >= px and bx+bw <= px+fw+.1, (percent, px, fw, bx, bw)
    assert abs((py + ph / 2) - (by + bh / 2)) <= .1, (percent, py, ph, by, bh)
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
            for tone in ("day", "night"):
                with self.subTest(wallpaper=tone):
                    home = QImage(str(root / f"home-{tone}.png"))
                    apps = QImage(str(root / f"apps-{tone}.png"))
                    self.assertFalse(home.isNull() or apps.isNull())
                    # The margin is clear from below the status bar through the
                    # former overlay edge above the Dock at y=1788.
                    margin = (8, 64, 32, 1730)
                    self.assertTrue(home.copy(*margin) == apps.copy(*margin))


if __name__ == "__main__":
    unittest.main()
