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
from threading import Event
from unittest.mock import Mock, patch
import time
from test_031_calibration import BOOT2, CalibrationTests, FakePower, DWELL, REST
from calibration_model import CalibrationModel
from settings_model import SettingsModel
from main import load_config, external_settings, HERE

app=QGuiApplication([])
fixture=CalibrationTests()
fixture.setUp()
fixture.store.save(dict(fixture.store.load(), last="2026-12-09T12:34:56.123456+00:00"))
view=QQuickView()
controller=SettingsModel(view, power=fixture.power, bus=Mock())
model=CalibrationModel(view,engine=fixture.engine)
controller.attach_calibration(model)
config=external_settings(load_config(HERE/"tests/legacy-shell.json"))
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
    last=named("settingRow-lastCalibration").property("spec").toVariant()["detail"]
    assert "2026" in last,last

    refresh=fixture.power.refresh
    release=Event()
    def blocked_refresh():
        assert release.wait(5)
        return refresh()
    with patch.object(fixture.power, "refresh", blocked_refresh):
        model.poll()
        try:
            assert model.busy and not model.locked
            assert named("settingRow-perm").property("available")
            assert named("settingIndicator-default").property("text")=="✓"
            tap("settingRow-perm")
        finally:
            release.set()
        until(lambda:not model.busy and controller.data["power"]["mode"]=="perm")
    assert fixture.power.mode=="perm"

    fixture.values(temp=99)
    queries=fixture.power.refreshes
    tap("settingRow-calibration")
    until(lambda:named("batteryCalibration") and not model.busy)
    assert fixture.power.refreshes==queries+1
    assert not named("calibrationStart").isEnabled()
    assert "10 °C" in named("calibrationChargeBlock").property("text")
    assert "9,9 °C" in named("calibrationReadings").property("text")
    assert "3,900 В" in named("calibrationReadings").property("text")
    fixture.values(temp=250,voltage_now=4460000)
    model.poll()
    until(lambda:not model.busy)
    assert not named("calibrationStart").isEnabled()
    assert "4,45 В" in named("calibrationChargeBlock").property("text")
    fixture.values(voltage_now=3900000)
    fixture.power.fail_refresh=True
    model.poll()
    until(lambda:not model.busy)
    assert named("calibrationError").property("text")=="Помилка читання режиму"
    assert not named("settingsError").property("text")
    fixture.power.fail_refresh=False
    model.poll()
    tap("calibrationStart")
    assert model.data["stage"] in ("idle","cancelled")
    tap("uiDialogAccept")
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
    tap("uiDialogReject")
    assert model.data["stage"]=="charge"
    tap("calibrationCancel")
    tap("uiDialogAccept")
    until(lambda:model.data["stage"]=="cancelled" and not model.busy)
    assert fixture.power.mode=="perm"
    root.back()
    until(lambda:named("settingRow-fast") and named("settingRow-fast").property("available"))

    tap("settingRow-calibration")
    tap("calibrationStart")
    assert model.data["stage"] in ("idle","cancelled")
    tap("uiDialogAccept")
    until(lambda:model.data["stage"]=="charge" and not model.busy)
    root.back()
    root.back()
    until(lambda:named("settingToggle-perm") and not model.busy)
    assert not named("settingToggle-perm").isEnabled()
    assert controller.data["power"]["mode"]=="travel"
    fixture.values(capacity=100,status="Full",voltage_now=4390000)
    model.poll()
    until(lambda:not model.busy)
    fixture.up+=DWELL
    fixture.now+=DWELL
    model.poll()
    until(lambda:model.data["stage"]=="unplug" and not model.busy)
    fixture.plug(False)
    fixture.power.mode="default"
    fixture.values(capacity=5,status="Discharging",temp=99,voltage_now=3606000)
    model.poll()
    until(lambda:model.data["stage"]=="discharge" and not model.busy)
    model.poll()
    until(lambda:not model.busy)
    fixture.up,fixture.boot=60,BOOT2
    fixture.now+=REST+600
    fixture.plug(True)
    fixture.values(status="Charging")
    model.poll()
    until(lambda:model.data["stage"]=="rest" and not model.busy)
    tap("settingRow-battery")
    tap("settingRow-calibration")
    assert named("calibrationStep").property("text")=="Дайте батареї відпочити"
    tap("calibrationRestConfirm")
    until(lambda:model.data["stage"]=="final_wait" and not model.busy)
    assert not named("calibrationResume").isEnabled()
    fixture.values(temp=250)
    model.poll()
    tap("calibrationResume")
    until(lambda:model.data["stage"]=="final" and not model.busy)
    assert named("calibrationStep").property("text")=="Зарядіть одним заходом"
    assert not named("calibrationResume")
    root.back()
    root.back()
    until(lambda:named("settingToggle-perm") and not model.busy)
    fixture.values(capacity=100,status="Full",charge_full=3355000,voltage_now=4390000)
    model.poll()
    until(lambda:model.data["stage"]=="done" and not model.busy)
    assert named("settingToggle-perm").isEnabled()
    assert controller.data["power"]["mode"]=="perm"
    tap("settingRow-battery")
    tap("settingRow-calibration")
    assert named("calibrationStep").property("text")=="Готово"

    # Re-scheduling an active poll timer must not postpone the next poll.
    model._visible=True
    model._schedule()
    assert model._timer.isActive()
    starts=[]
    real_start=model._timer.start
    model._timer.start=lambda *a:(starts.append(a),real_start(*a))
    for _ in range(3):
        model._schedule()
    del model._timer.start
    assert starts==[],starts

    model.stop()
    assert not fixture.power.stopped
    with patch("calibration_model.PowerModel", FakePower), patch("calibration_model.Path.home", return_value=fixture.home):
        owned=CalibrationModel(view)
        until(lambda:not owned.busy)
        owned.stop()
        assert owned.engine.power.stopped
    assert not warnings,warnings
finally:
    controller.stop()
    assert fixture.power.stopped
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
