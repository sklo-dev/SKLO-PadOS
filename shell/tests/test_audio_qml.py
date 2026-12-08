# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen smoke: the real Settings and QuickShade in a synthetic audio session."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import load_config
from settings_model import SettingsModel
from pathlib import Path
app = QGuiApplication([])
view = QQuickView()
model = SettingsModel(view, fixture=True, audio_enabled=True)
config = load_config(Path('config/shell.example.json'))
view.setInitialProperties(dict(settings=config, settingsModel=model, settingsPage='volume'))
view.setSource(QUrl.fromLocalFile(str(Path('qml/Main.qml').resolve())))
assert view.rootObject(), view.errors()
view.resize(768,1024); view.show()
root = view.rootObject()
try:
    root.setProperty('screenName','settings')
    QTest.qWait(250)
    def named(name):
        def visit(item):
            if item.objectName() == name: return item
            for child in item.childItems():
                found = visit(child)
                if found: return found
        return visit(root)
    assert named('volumeSlider') and named('audioMute')
    assert named('audioOutputList')
    model.setMute(True); QTest.qWait(50)
    assert model.muted
    model.setVolume(5); QTest.qWait(50)
    assert model.volume == 5
    root.setProperty('shadeOpen',True); QTest.qWait(250)
    assert named('shadeVolume') and named('shadeVolume').isVisible()
finally:
    model.stop();view.close()
'''

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
class AudioQmlTests(unittest.TestCase):
    def test_sound_settings_and_shade(self):
        result = subprocess.run([sys.executable,'-c',SCRIPT],cwd=SHELL,
            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software',
                 'QML_DISABLE_DISK_CACHE':'1','PYTHONDONTWRITEBYTECODE':'1'},
            capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
