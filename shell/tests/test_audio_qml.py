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
from PySide6.QtCore import QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import load_config
from audio_backend import SPEAKER
from settings_model import SettingsModel
from pathlib import Path
app = QGuiApplication([])
view = QQuickView()
model = SettingsModel(view, fixture=True, audio_enabled=True)
config = load_config(Path('tests/legacy-shell.json'))
live = {"clock":"12:34","date":"Вівторок, 8 грудня","tone":"night",
        "battery":{"state":"battery","percent":84,"severity":"normal"},
        "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
view.setInitialProperties(dict(settings=config, settingsModel=model, settingsPage='volume',
                               live=live, asyncAssets=False, screenName='settings'))
warnings = []
view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(Path('qml/Main.qml').resolve())))
assert view.rootObject(), view.errors()
view.resize(768,1024); view.show()
root = view.rootObject()
try:
    QTest.qWait(150)
    def find(predicate, parent=root):
        def visit(item):
            if item.isVisible() and predicate(item): return item
            for child in item.childItems():
                found = visit(child)
                if found: return found
        return visit(parent)
    def named(name, parent=root):
        return find(lambda item: item.objectName() == name, parent)
    def click(item, fraction=.5):
        assert item is not None
        point = item.mapToScene(QPointF(item.width()*fraction, item.height()/2)).toPoint()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        QTest.qWait(60)
    def sample(**changes):
        audio = dict(volume=model.volume, muted=model.muted, outputs=model.audioOutputs,
                     active=model.audioActive, error='')
        model.desktopSample(dict(event=None, audio={**audio, **changes}))

    volume = named('volumeSlider')
    outputs = named('audioOutputList')
    assert volume and outputs and outputs.property('count') == 1
    usb = 'alsa_output.usb-test'
    sample(outputs=model.audioOutputs + [dict(name=usb, label='USB · ' + 'Тест ' * 20, kind='usb')])
    QTest.qWait(60)
    assert outputs.property('count') == 2
    click(find(lambda item: str(item.property('label')).startswith('USB ·'), outputs))
    assert model.audioActive == usb
    sample(error='Помилка звуку')
    assert named('settingsError').property('text') == 'Помилка звуку'
    click(named('audioMute'))
    status_sound = named('statusSoundTarget')
    assert model.muted and status_sound.property('muted')
    assert not model.popup
    click(volume, .3)
    assert model.volume == 5 and not model.muted and not model.popup

    root.setProperty('shadeOpen', True)
    QTest.qWait(150)
    # 1б: повзунка гучності в шторці немає (рішення власника), лишається плитка тиші.
    assert named('quickShade') and not named('shadeVolume') and not named('volumeSlider', named('quickShade'))
    mute_tile = named('shadeTile-mute')
    assert mute_tile and mute_tile.isEnabled()
    model._set_dialog({'source':'power'})
    assert not mute_tile.isEnabled()
    model._set_dialog({})
    QTest.qWait(100)
    level = model.volume
    assert not model.muted
    click(mute_tile)
    assert model.muted and not model.popup, (model.muted, model.popup)
    click(mute_tile)
    assert not model.muted and model.volume == level and not model.popup
    root.setProperty('shadeOpen', False)
    sample(active=SPEAKER, muted=True, error='Помилка звуку')
    QTest.qWait(200)
    assert named('volumePopup') and named('volumeMuted')
    assert status_sound.property('muted')
    sample(muted=False, outputs=[model.audioOutputs[0]])
    QTest.qWait(150)
    assert outputs.property('count') == 1
    assert not warnings, warnings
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
        self.assertNotRegex(result.stderr, r'Warning|TypeError|ReferenceError')
