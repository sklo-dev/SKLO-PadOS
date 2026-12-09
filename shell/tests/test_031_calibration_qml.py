# SPDX-License-Identifier: GPL-2.0-or-later
"""Real QML settings navigation with an isolated battery fixture."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from pathlib import Path
import sys
sys.path.insert(0,str(Path("tests").resolve()))
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
import time
from test_031_calibration import CalibrationTests
from calibration_model import CalibrationModel
from settings_model import SettingsModel
from main import load_config, external_settings, HERE

app=QGuiApplication([])
fixture=CalibrationTests()
fixture.setUp()
view=QQuickView()
controller=SettingsModel(view,fixture=True)
model=CalibrationModel(view,engine=fixture.engine)
controller.attach_calibration(model)
config=external_settings(load_config(HERE/"config/shell.example.json"))
live={"clock":"12:34","date":"Середа","tone":"night",
      "battery":{"state":"battery","percent":50,"severity":"normal"},
      "wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
view.resize(768,1024)
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.setInitialProperties(dict(settings=config,live=live,screenName="settings",
    settingsPage="battery",settingsModel=controller,asyncAssets=False))
warnings=[]
view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
def until(predicate):
    deadline=time.monotonic()+5
    while not predicate():
        assert time.monotonic()<deadline,"deadline"
        QTest.qWait(20)
try:
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    view.show()
    until(view.isExposed)
    root=view.rootObject()
    def items(item):
        yield item
        for child in item.childItems():
            yield from items(child)
    def named(name):
        return next((i for i in items(root) if i.objectName()==name and i.isVisible()),None)
    def tap(name):
        until(lambda:named(name) and named(name).isEnabled())
        item=named(name)
        point=item.mapToScene(item.boundingRect().center()).toPoint()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
        QTest.qWait(50)
    until(lambda:not model.busy and model.data["available"])
    assert "42.6" in named("settingLabel-health").property("text")
    tap("settingRow-calibration")
    until(lambda:named("batteryCalibration") and not model.busy)
    tap("calibrationStart")
    until(lambda:model.data["stage"]=="charge" and not model.busy)
    assert fixture.power.mode=="travel"
    root.back()
    until(lambda:named("settingRow-calibration"))
    assert not named("settingRow-fast").property("available")
    tap("settingRow-calibration")
    until(lambda:named("batteryCalibration") and not model.busy)
    assert named("calibrationStep").property("text")=="Зарядіть до 100 %"
    root.setProperty("live",dict(live,tone="day"))
    tap("calibrationCancel")
    until(lambda:model.data["stage"]=="cancelled" and not model.busy)
    assert fixture.power.mode=="default"
    root.back()
    until(lambda:named("settingRow-fast") and named("settingRow-fast").property("available"))
    assert not warnings,warnings
finally:
    controller.stop()
    view.setSource(QUrl())
    delete(view)
    fixture.doCleanups()
    assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class CalibrationQmlTests(unittest.TestCase):
    def test_settings_wizard_and_cancel(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                 "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
