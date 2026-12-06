# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual Settings QML, backed exclusively by synthetic services."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
from types import SimpleNamespace
from PySide6.QtCore import QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from settings_model import SettingsModel,fixture_state
from power_model import PowerModel
from nm_model import FALLBACK
from unittest.mock import patch

app=QGuiApplication([])
view=QQuickView()
view.resize(768,1024)
state=fixture_state()
calls=[]
class Radio:
    def snapshot(self):return dict(state["radio"])
    def airplane(self,value):state["radio"]["airplane"]=value;calls.append(("airplane",value))
    def set_radio(self,kind,value):
        state["radio"]["wifi" if kind=="wlan" else kind]=value
        calls.append(("radio",kind,value))
class Wifi:
    def refresh(self):return state["wifi"]
    def connect(self,ident,password):
        calls.append(("wifi",ident,password));return self.refresh()
    def forget(self,ident):calls.append(("forget",ident));return self.refresh()
    def scan(self):calls.append(("scan",));return self.refresh()
class Blue:
    def refresh(self):return state["bluetooth"]
    def stop_discovery(self):calls.append(("stopDiscovery",))
power=PowerModel("fixture-power")
def fake_run(argv,**kwargs):
    import json
    calls.append(tuple(argv))
    response=json.dumps({k:v for k,v in state["power"].items() if k!="available"})+"\n" if argv[1:]==["status"] else "OK\n"
    return SimpleNamespace(returncode=0,stdout=response.encode(),stderr=b"")
with patch("power_model.subprocess.run",side_effect=fake_run):
    controller=SettingsModel(view,radio=Radio(),power=power,bluez=Blue(),nm=Wifi())
    app.aboutToQuit.connect(controller.stop)
    live={"clock":"12:34","date":"Неділя, 6 грудня","today":{"day":"6","month":"Грудень","weekday":"Неділя"},
          "tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
          "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
    view.setInitialProperties({"settings":load_config(HERE/"config/shell.example.json"),"live":live,
        "screenName":"settings","returnScreen":"apps","settingsModel":controller,"asyncAssets":False})
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    view.show()
    def items(parent):
        yield parent
        for child in parent.childItems():yield from items(child)
    def named(name):
        return [v for v in items(root) if v.objectName()==name and v.isVisible()]
    def one(name):
        found=named(name)
        assert len(found)==1,(name,len(found))
        return found[0]
    def wait(predicate):
        deadline=time.monotonic()+5
        while not predicate() and time.monotonic()<deadline:QTest.qWait(20)
        assert predicate(),"deadline"
    def ready():
        wait(lambda:not controller.busy)
        QTest.qWait(40)
    def tap(name,offset=None):
        target=one(name)
        pos=target.mapToItem(root,QPointF(offset if offset is not None else target.width()/2,target.height()/2))
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(pos.x()),round(pos.y())))
        QTest.qWait(40)
    def page(value):
        wait(lambda:one("settingsPanel").property("page")==value)
        ready()
        assert one("settingsPageLoader").property("item") is not None
    def back():
        QTest.keyClick(view,Qt.Key.Key_Back)
        QTest.qWait(40)
    def commands():
        return [c for c in calls if c[0]=="fixture-power" and c[1] in ("power","reboot-kernel")]
    try:
        page("root")
        for key in ("airplane","wifi","bluetooth","power"):
            row=one("settingRow-"+key)
            assert row.height()>=44
        tap("settingToggle-airplane")
        ready()
        assert ("airplane",True) in calls
        tap("settingToggle-wifi")
        ready()
        assert ("radio","wlan",False) in calls
        assert one("settingsPanel").property("page")=="root"
        tap("settingToggle-wifi")
        ready()
        assert ("radio","wlan",True) in calls
        tap("settingRow-wifi",70)
        page("wifi")
        assert not named("settingRow-airplane")
        # A protected new network requires a password; cancellation does
        # not initiate a connection and accepted input is cleared.
        tap("settingRow-/fixture/ap2",90)
        assert controller.dialog["kind"]=="password"
        one("settingsSecret").setProperty("text","synthetic-secret")
        tap("settingsCancel")
        assert not [c for c in calls if c[0]=="wifi"]
        tap("settingRow-/fixture/ap2",90)
        one("settingsSecret").setProperty("text","synthetic-secret")
        tap("settingsConfirm")
        ready()
        assert ("wifi","/fixture/ap2","synthetic-secret") in calls
        assert not controller.dialog
        assert not named("settingsSecret")
        back()
        page("root")
        state["wifi"]=dict(available=False,message=FALLBACK,networks=[],saved=[],current="example0",ip="")
        tap("settingRow-wifi",70)
        page("wifi")
        assert one("settingRow-unavailable")
        assert one("settingToggle-wifi")
        tap("settingsBack")
        page("root")
        tap("settingRow-bluetooth",70)
        page("bluetooth")
        assert one("settingRow-/fixture/device1")
        back()
        page("root")
        assert ("stopDiscovery",) in calls
        tap("settingRow-power")
        page("power")
        tap("settingRow-battery")
        page("battery")
        for key in ("default","travel","fast","perm"):assert one("settingRow-"+key)
        back()
        page("power")
        tap("settingRow-shutdown")
        page("shutdown")
        assert one("settingRow-currentKernel")
        for key,argv in (("poweroff",("fixture-power","power","poweroff")),
                         ("reboot",("fixture-power","power","reboot")),
                         ("firmware",("fixture-power","power","firmware")),
                         ("cp1",("fixture-power","reboot-kernel","cp1")),
                         ("debian",("fixture-power","reboot-kernel","debian"))):
            before=commands()
            tap("settingRow-"+key)
            assert controller.dialog["kind"]=="confirm"
            assert commands()==before
            back()
            assert commands()==before and not controller.dialog
            tap("settingRow-"+key)
            tap("settingsConfirm")
            ready()
            assert commands()==before+[argv]
        back()
        page("power")
        back()
        page("root")
        tap("settingsClose")
        wait(lambda:root.property("screenName")=="apps")
        assert root.findChild(type(root),"settingsPanel") is None
        assert not named("settingsPanel")
        assert not warnings,warnings
        print("PASS Settings navigation, modal Back, independent toggles, unavailable NM, password and five power confirmations")
    finally:
        controller.stop()
        view.close()
'''

class SettingsQmlTests(unittest.TestCase):
    def test_navigation_password_and_power_confirmation(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
          capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn("synthetic-secret",result.stderr)
        self.assertNotIn(".qml:",result.stderr)

if __name__=="__main__":unittest.main()
