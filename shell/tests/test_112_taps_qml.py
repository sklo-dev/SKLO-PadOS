# SPDX-License-Identifier: GPL-2.0-or-later
"""Натиск кнопки не проходить до елемента під нею; гортання з кнопки працює."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

QML = Path(__file__).resolve().parents[1] / "qml"
PROGRAM = r'''
import sys
from PySide6.QtCore import QUrl, QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlComponent
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
base = QUrl.fromLocalFile(sys.argv[1] + "/")
app = QGuiApplication([])
device = QTest.createTouchDevice()

def show(source):
    view = QQuickView()
    component = QQmlComponent(view.engine())
    component.setData(source.encode(), base.resolved(QUrl("probe.qml")))
    item = component.create()
    assert item is not None, component.errors()
    view.setContent(QUrl(), component, item)
    view.resize(300, 300)
    view.show()
    assert QTest.qWaitForWindowExposed(view)
    QTest.qWait(30)
    kept.append((component, item))  # інакше Python звільнить об'єкт раніше за вікно
    return view, item

kept = []
for button in sys.argv[2:]:
    view, item = show("""import QtQuick
Item { id: page; width: 300; height: 300; property int below: 0; property int upper: 0
    Theme { id: colors }
    Rectangle { anchors.fill: parent; TapHandler { onTapped: page.below++ } }
    %s { x: 50; y: 100; width: 200; height: 60; theme: colors; onClicked: page.upper++ } }""" % button)
    point = QPoint(150, 130)
    QTest.touchEvent(view, device).press(0, point)
    QTest.qWait(20)
    QTest.touchEvent(view, device).release(0, point)
    QTest.qWait(30)
    assert (item.property("upper"), item.property("below")) == (1, 0), (button, "touch", item.property("below"))
    QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
    QTest.qWait(30)
    assert (item.property("upper"), item.property("below")) == (2, 0), (button, "mouse", item.property("below"))
    view.close()
    view, item = show("""import QtQuick
Flickable { id: list; width: 300; height: 300; contentHeight: 2400; property int upper: 0
    Theme { id: colors }
    Column { Repeater { model: 40; %s { width: 300; height: 60; theme: colors; onClicked: list.upper++ } } } }""" % button)
    y = 250
    QTest.touchEvent(view, device).press(0, QPoint(150, y))
    for _ in range(12):
        y -= 12
        QTest.qWait(12)
        QTest.touchEvent(view, device).move(0, QPoint(150, y))
    moved = item.property("contentY")
    QTest.touchEvent(view, device).release(0, QPoint(150, y))
    QTest.qWait(50)
    assert moved > 60 and item.property("upper") == 0, (button, moved, item.property("upper"))
    view.close()
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class TapTests(unittest.TestCase):
    def test_buttons_do_not_leak_taps_and_keep_flicking(self):
        result = subprocess.run([sys.executable, "-B", "-c", PROGRAM, str(QML), "TnButton", "UiButton"],
                                text=True, capture_output=True, timeout=60,
                                env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
