# SPDX-License-Identifier: GPL-2.0-or-later
"""Deterministic preparation ticks and real Image.Error cancellation."""
import importlib.util
import os
import re
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
from PySide6.QtCore import QUrl,QObject,QMetaObject
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine,QQmlComponent
from PySide6.QtTest import QTest
from pathlib import Path
app=QGuiApplication([])
engine=QQmlEngine()
component=QQmlComponent(engine)
qml=Path('qml').resolve().as_uri()
component.setData((''' + "'''" + '''import QtQuick
import "QMLDIR"
Item {
    id: scene
    objectName: "root"
    property var theme: paletteTheme
    property var asset: testAsset
    Theme { id: paletteTheme; sceneRoot: scene }
    Item {
        id: testAsset
        objectName: "svgAsset"
        property bool ready: false
        property bool failed: false
    }
}
''' + "'''" + ''').replace('QMLDIR',qml).encode(),QUrl())
root=component.create()
assert root,component.errors()
theme=root.property('theme')
asset=root.property('asset')
changes=[]
theme.blendChanged.connect(lambda: changes.append(theme.property('blend')))
assert theme.setProperty('day',True)
assert theme.property('preparing')
for i in range(624):
    assert QMetaObject.invokeMethod(theme,'preparationStep')
assert theme.property('preparing') and theme.property('preparationTicks')==624
assert theme.property('blend')==0 and changes==[]
QMetaObject.invokeMethod(theme,'preparationStep')
assert not theme.property('preparing') and theme.property('blend')==0
assert not theme.property('stableDay')
# A failure cancels on the next timer trigger, far before the limit.
theme.setProperty('day',False)
asset.setProperty('failed',True)
QMetaObject.invokeMethod(theme,'preparationStep')
assert not theme.property('preparing') and theme.property('preparationTicks')==1
asset.setProperty('failed',False)
asset.setProperty('ready',True)
theme.setProperty('day',True)
QMetaObject.invokeMethod(theme,'preparationStep')
assert theme.property('blend')==1 and theme.property('stableDay')
assert changes==[1],changes
asset.setProperty('ready',False)
theme.setProperty('day',False)
QMetaObject.invokeMethod(theme,'preparationStep')
assert theme.property('blend')==1 and theme.property('preparing')
asset.setProperty('ready',True)
QMetaObject.invokeMethod(theme,'preparationStep')
assert theme.property('blend')==0 and not theme.property('stableDay')
assert changes==[1,0],changes
# Use a real Image.Error in SvgArt: its failure notification cancels immediately.
component2=QQmlComponent(engine)
component2.setData((''' + "'''" + '''import QtQuick
import "QMLDIR"
Item {
    id: scene
    property var theme: paletteTheme
    Theme { id: paletteTheme; sceneRoot: scene }
    SvgArt { artwork: "status-sound"; theme: paletteTheme; renderScale: 1; width: 22; height: 20.24 }
}
''' + "'''" + ''').replace('QMLDIR',qml).encode(),QUrl())
root2=component2.create()
assert root2,component2.errors()
theme2=root2.property('theme')
theme2.setProperty('day',True)
image=root2.findChild(QObject,'dayRaster')
image.setProperty('source',QUrl.fromLocalFile('/nonexistent/sklo-theme-error.svg'))
deadline=time.monotonic()+1
while theme2.property('preparing') and time.monotonic()<deadline: QTest.qWait(1)
assert not theme2.property('preparing') and theme2.property('blend')==0
assert theme2.property('preparationTicks')<10
assert not theme2.property('stableDay')
print('PASS monotonic 625-tick timeout, failure, recovery, actual Image.Error')
'''


class ThemeTests(unittest.TestCase):
    @unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
    def test_timeout_error_and_recovery(self):
        result=subprocess.run([sys.executable,'-c',SCRIPT],cwd=SHELL,
                              env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software'},
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertIn('ресурс не готовий',result.stderr)

    def test_only_bounded_desktop_animations_and_wait_indicator(self):
        allowed = {"Apps.qml": [("opacity", 100)],
                   "VolumePopup.qml": [("height", 120)],
                   "KeyboardPanel.qml": [("opacity",120),("y",120)]}
        for path in (SHELL/'qml').rglob('*.qml'):
            source = path.read_text()
            matches = re.findall(r'\b(?:Behavior|\w*Animation|\w*Animator|Transition)\b', source)
            if path.name == "WaitIndicator.qml":
                self.assertEqual(matches, ["RotationAnimation", "Animation"])
            elif path.name == "StatusBar.qml":
                self.assertEqual(matches, ["NumberAnimation"])
                clock = re.search(r'NumberAnimation\s*\{[^}]*property:\s*"clockExpansion"[^}]*duration:\s*(\d+)', source)
                self.assertIsNotNone(clock, path.name)
                self.assertLessEqual(int(clock[1]), 180)
                self.assertNotRegex(source, r'layer\.enabled|ShaderEffect')
            else:
                expected = allowed.get(path.name, [])
                self.assertEqual(matches, ["Behavior", "NumberAnimation"] * len(expected), path.name)
                actual = re.findall(r'Behavior on (\w+)\s*\{[^}]*NumberAnimation\s*\{[^}]*duration:\s*(\d+)', source)
                self.assertEqual([name for name, _ in actual], [name for name, _ in expected], path.name)
                for (_, duration), (_, maximum) in zip(actual, expected):
                    self.assertLessEqual(int(duration), maximum, path.name)
                self.assertNotRegex(source, r'layer\.enabled|ShaderEffect')

    def test_background_gradients_are_static_curve_shapes_without_msaa(self):
        self.assertNotIn('Date.now', (SHELL/'qml/Theme.qml').read_text())
        source=(SHELL/'qml/BackgroundLayer.qml').read_text()
        self.assertNotIn('colorFor',source)
        self.assertNotIn('blend',source)
        self.assertEqual(source.count('Shape {'),source.count('preferredRendererType: Shape.CurveRenderer'))
        self.assertEqual(source.count('PathArc {'),2)
        self.assertIn('startX: 0; startY: 0',source)
        self.assertIn('GraphicsInfo.api === GraphicsInfo.Software', (SHELL/'qml'/'Background.qml').read_text())
        for path in (SHELL/'qml').glob('*.qml'):
            self.assertNotIn('layer.enabled',path.read_text())
            self.assertNotIn('layer.samples',path.read_text())
        self.assertNotIn('setSamples(', (SHELL/'main.py').read_text())
