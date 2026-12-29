# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual Settings QML, backed exclusively by synthetic services."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
from threading import Event
from types import SimpleNamespace
from PySide6.QtCore import QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from settings_model import SettingsModel,fixture_state
from power_model import PowerModel
from nm_model import FALLBACK
from dbus_adapter import NM,BLUEZ,BusError
from unittest.mock import MagicMock,patch

app=QGuiApplication([])
view=QQuickView()
view.resize(768,1024)
state=fixture_state()
calls=[]
class Radio:
    hold=None
    entered=Event()
    def snapshot(self):return dict(state["radio"])
    def airplane(self,value):state["radio"]["airplane"]=value;calls.append(("airplane",value))
    def set_radio(self,kind,value):
        if self.hold is not None:
            self.entered.set()
            assert self.hold.wait(4)
        state["radio"]["wifi" if kind=="wlan" else kind]=value
        calls.append(("radio",kind,value))
class Bus:
    callback=None
    starts=0
    stops=0
    def watch(self,callback):
        if self.callback is None:
            self.starts+=1
            self.callback=callback
    def unwatch(self):
        assert self.callback is not None
        self.stops+=1
        self.callback=None
    def stop(self):
        if self.callback is not None:self.unwatch()
bus=Bus()
class Wifi:
    hold=None
    def refresh(self):
        calls.append(("wifi-refresh",))
        if self.hold is not None:
            self.hold.wait(4)
        return state["wifi"]
    def connect(self,ident,password):
        calls.append(("wifi",ident,password));return self.refresh()
    def forget(self,ident,uuid):
        assert uuid=="11111111-1111-4111-8111-111111111111"
        calls.append(("forget",ident,uuid))
        if ident=="/fixture/saved1":
            state["wifi"]["saved"]=[]
            state["wifi"]["networks"][0].update(saved=False,connected=False)
            state["wifi"]["current"]="Не під’єднано"
        return self.refresh()
    def scan(self):
        calls.append(("scan",))
        raise BusError("Сканування відхилено")
class Blue:
    hold=None
    entered=Event()
    def refresh(self):
        if self.hold is not None:
            self.entered.set()
            self.hold.wait(4)
        return state["bluetooth"]
    def stop_discovery(self):calls.append(("stopDiscovery",))
    def action(self,action,ident,prompt):
        calls.append(("bluetooth",action,ident))
        return self.refresh()
power=PowerModel("fixture-power")
def fake_popen(argv,**kwargs):
    import json
    calls.append(tuple(argv))
    if argv[1]=="charge-mode":
        state["power"]["mode"]=argv[2]
    response=json.dumps({k:v for k,v in state["power"].items() if k!="available"})+"\n" if argv[1:]==["status"] else "OK\n"
    process=MagicMock()
    process.returncode=0
    process.communicate.return_value=(response.encode(),None)
    context=MagicMock()
    context.__enter__.return_value=process
    return context
wifi=Wifi()
blue=Blue()
with patch("power_model.subprocess.Popen",side_effect=fake_popen):
    controller=SettingsModel(view,radio=Radio(),power=power,bluez=blue,nm=wifi,bus=bus)
    app.aboutToQuit.connect(controller.stop)
    live={"clock":"12:34","date":"Неділя, 6 грудня","today":{"day":"6","month":"Грудень","weekday":"Неділя"},
          "tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
          "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
    from keyboard_bridge import attach_keyboard
    keyboard_bridge=attach_keyboard(view)
    view.setInitialProperties({"settings":load_config(HERE/"tests/legacy-shell.json"),"live":live,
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
    def keyboard_open():
        return next(v for v in items(root) if v.objectName()=="shellKeyboard").property("opened")
    def press_key(label):
        target=next(v for v in named("shellKey") if v.property("label")==label)
        pos=target.mapToScene(target.boundingRect().center()).toPoint()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        QTest.qWait(20)
    def page(value):
        wait(lambda:one("settingsPanel").property("page")==value)
        ready()
        assert one("settingsPageLoader").property("item") is not None
    def back():
        QTest.keyClick(view,Qt.Key.Key_Back)
        QTest.qWait(40)
    def center_y(item):
        return item.mapToItem(root,QPointF(0,item.height()/2)).y()
    def check_root_alignment():
        expectations={
            "airplane": ("Авіарежим", True, False),
            "wifi": ("Wi-Fi", True, True),
            "bluetooth": ("Bluetooth", True, True),
            "power": ("Живлення", False, True),
            "volume": ("Гучність", False, True),
            "status": ("Смуга стану", False, True),
            "gestures": ("Жести", False, True),
        }
        for key,(title,has_switch,has_indicator) in expectations.items():
            row=one("settingRow-"+key)
            label=one("settingLabel-"+key)
            indicator=one("settingIndicator-"+key)
            assert row.height()>=44 and label.property("text")==title
            assert indicator.property("text")==("›" if has_indicator else "")
            assert bool(named("settingSwitch-"+key))==has_switch
            for item in (label,indicator,*named("settingSwitch-"+key)):
                assert abs(center_y(item)-center_y(row))<0.6,(key,item.objectName(),center_y(item),center_y(row))
    def check_detail_alignment(key,control):
        row=one("settingRow-"+key)
        assert row.property("spec").toVariant()["detail"]
        assert row.height()>56
        item=one("setting"+control+"-"+key)
        assert abs(center_y(item)-center_y(row))<0.6,(key,control,center_y(item),center_y(row))
    def commands():
        return [c for c in calls if c[0]=="fixture-power" and c[1] in ("power","reboot-kernel")]
    def abandon_queued_pair(leave):
        blue.hold=Event()
        blue.entered.clear()
        try:
            bus.callback(BLUEZ)
            wait(blue.entered.is_set)
            assert not controller.busy
            tap("settingRow-/fixture/device3",50)
            assert controller._queued_action is not None
            prompt=controller._pair
            assert prompt is not None
            leave()
            assert controller._queued_action is None
            assert controller._pair is None and prompt.cancelled
        finally:
            blue.hold.set()
        wait(lambda:controller._future is None)
        assert ("bluetooth","pair","/fixture/device3") not in calls
    try:
        page("root")
        assert (bus.starts,bus.stops)==(1,0)
        check_root_alignment()
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.resize(1200,1100)
        wait(lambda:root.width()==1200)
        check_root_alignment()
        view.resize(768,1024)
        wait(lambda:root.width()==768)
        tap("settingToggle-airplane")
        ready()
        assert ("airplane",True) in calls
        rows={key:one("settingRow-"+key) for key in ("airplane","wifi","bluetooth","power","volume","status","gestures")}
        changes=[]
        for key,row in rows.items():
            row.specChanged.connect(lambda key=key: changes.append(key))
        switch_colors={key:one("settingSwitch-"+key).property("color") for key in ("airplane","wifi","bluetooth")}
        controller.radio.hold=Event()
        try:
            tap("settingToggle-wifi")
            wait(controller.radio.entered.is_set)
            assert controller.busy
            for key in ("airplane","bluetooth"):
                toggle=one("settingToggle-"+key)
                assert not toggle.isEnabled() and toggle.opacity()==1
                assert one("settingSwitch-"+key).property("color")==switch_colors[key]
                assert one("settingRow-"+key) is rows[key]
        finally:
            controller.radio.hold.set()
        ready()
        controller.radio.hold=None
        assert ("radio","wlan",False) in calls
        assert one("settingsPanel").property("page")=="root"
        assert changes==["wifi"],changes
        assert all(one("settingRow-"+key) is row for key,row in rows.items())
        for key,color in switch_colors.items():
            assert (one("settingSwitch-"+key).property("color")!=color)==(key=="wifi")
        check_root_alignment()
        tap("settingToggle-wifi")
        ready()
        assert ("radio","wlan",True) in calls
        tap("settingRow-wifi",70)
        page("wifi")
        check_detail_alignment("/fixture/ap2","Indicator")
        state["radio"]["wifiHard"]=True
        controller.refresh()
        wait(lambda:controller.data["radio"]["wifiHard"])
        check_detail_alignment("wifi","Switch")
        state["radio"]["wifiHard"]=False
        controller.refresh()
        wait(lambda:not controller.data["radio"]["wifiHard"])
        wait(lambda:controller._future is None)
        assert not named("settingRow-airplane")
        assert controller._fallback.interval()>=30000
        delegate=one("settingRow-/fixture/ap2")
        data_changes=[]
        busy_changes=[]
        controller.dataChanged.connect(lambda:data_changes.append(True))
        controller.busyChanged.connect(lambda:busy_changes.append(controller.busy))
        tap("settingRow-scan")
        ready()
        assert controller.error=="Сканування відхилено"
        assert one("settingRow-/fixture/ap2") is delegate
        assert data_changes==[]
        busy_changes.clear()
        before=calls.count(("wifi-refresh",))
        wifi.hold=Event()
        try:
            bus.callback(NM)
            bus.callback(NM)
            wait(lambda:calls.count(("wifi-refresh",))==before+1)
            assert not controller.busy and busy_changes==[]
            assert controller.error=="Сканування відхилено"
            assert one("settingRow-/fixture/ap2") is delegate
        finally:
            wifi.hold.set()
        wait(lambda:controller._future is None)
        assert not data_changes and not busy_changes
        assert one("settingRow-/fixture/ap2") is delegate
        assert controller.error=="Сканування відхилено"
        state["wifi"]["networks"][1]["strength"]=58
        bus.callback(NM)
        wait(lambda:controller.data["wifi"]["networks"][1]["strength"]==58)
        assert data_changes==[True]
        assert controller.error=="Сканування відхилено"
        assert not busy_changes
        delegate=one("settingRow-/fixture/ap2")
        before=calls.count(("wifi-refresh",))
        bus.callback(BLUEZ)
        QTest.qWait(260)
        assert calls.count(("wifi-refresh",))==before
        # A protected new network requires a password; cancellation does
        # not initiate a connection and accepted input is cleared.
        tap("settingRow-/fixture/ap2",90)
        assert controller.dialog["kind"]=="password"
        secret=one("settingsSecret")
        assert not keyboard_open() and not secret.hasActiveFocus()
        assert one("settingRow-/fixture/ap2") is delegate
        QTest.keyClick(view,Qt.Key.Key_Return)
        assert controller.dialog["kind"]=="password"
        assert not [c for c in calls if c[0]=="wifi"]
        secret.setProperty("text","synthetic-secret")
        # The padding of the 48 pt card is part of the touch target.
        assert secret.height()==48 and secret.property("topPadding")==12
        padding=secret.mapToScene(QPointF(secret.width()/2,6)).toPoint()
        secret.setFocus(False)
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,padding)
        assert secret.hasActiveFocus()
        wait(keyboard_open)
        padding=secret.mapToScene(QPointF(secret.width()/2,6)).toPoint()
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,padding)
        wait(lambda:named("textContextMenu"))
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,padding)
        def text_action(action):
            return next(row for row in named("dockMenuRow") if row.property("actionKey")==action)
        select_all=text_action("all").mapToScene(QPointF(30,24)).toPoint()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,select_all)
        QTest.qWait(45)
        assert secret.property("selectionEnd")-secret.property("selectionStart")==len("synthetic-secret"), (secret.property("selectionStart"), secret.property("selectionEnd"), named("textContextMenu"))
        assert not text_action("copy").property("actionEnabled")
        assert not text_action("cut").property("actionEnabled")
        QGuiApplication.clipboard().setText("synthetic-paste")
        wait(lambda:text_action("paste").property("actionEnabled"))
        paste=text_action("paste").mapToScene(QPointF(30,24)).toPoint()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,paste)
        assert secret.property("text")=="synthetic-paste"
        tap("settingsCancel")
        assert secret.property("text")==""
        assert not [c for c in calls if c[0]=="wifi"]
        tap("settingRow-/fixture/ap2",90)
        secret.setProperty("text","synthetic-secret")
        tap("settingsConfirm")
        ready()
        assert ("wifi","/fixture/ap2","synthetic-secret") in calls
        assert not controller.dialog
        assert not named("settingsSecret")
        assert secret.property("text")==""
        before_wifi=len([c for c in calls if c[0]=="wifi"])
        assert not named("settingRow-/fixture/ap1")
        assert not named("settingRow-/fixture/saved1")
        assert named("settingRow-/fixture/ap2")
        for ident in ("current",):
            info=one("settingInfo-"+ident)
            assert info.width()>=44 and info.height()>=44
            tap("settingInfo-"+ident)
            page("wifiDetail")
            assert not controller.dialog
            for key,expected in (("networkFrequency","5 ГГц"),("networkIP","IP-адреса (IPv4)"),
                                 ("networkGateway","Шлюз"),("networkDNS","DNS"),("networkAuto","Підключатися автоматично")):
                row=one("settingRow-"+key)
                values=row.property("spec").toVariant()
                assert expected in values["label"]+" "+values["detail"],values
            assert one("settingRow-networkGateway").property("spec").toVariant()["detail"]=="192.0.2.1"
            assert one("settingRow-networkDNS").property("spec").toVariant()["detail"]=="192.0.2.53"
            assert named("settingToggle-networkAuto") and not one("settingToggle-networkAuto").isEnabled()
            assert one("settingLabel-/fixture/saved1").property("text")=="Забути цю мережу"
            back();page("wifi")
        assert len([c for c in calls if c[0]=="wifi"])==before_wifi
        tap("settingInfo-current");page("wifiDetail")
        scroller=one("settingsPageLoader").property("item")
        scroller.setProperty("contentY",max(0,scroller.property("contentHeight")-scroller.height()))
        QTest.qWait(20)
        tap("settingRow-/fixture/saved1")
        assert controller.dialog["source"]=="wifi-forget" and not keyboard_open()
        assert controller.dialog["uuid"]=="11111111-1111-4111-8111-111111111111"
        assert "пароль" in controller.dialog["message"]
        assert ("forget","/fixture/saved1","11111111-1111-4111-8111-111111111111") not in calls
        tap("settingsCancel")
        assert ("forget","/fixture/saved1","11111111-1111-4111-8111-111111111111") not in calls
        tap("settingRow-/fixture/saved1")
        tap("settingsConfirm")
        ready()
        assert ("forget","/fixture/saved1","11111111-1111-4111-8111-111111111111") in calls
        wait(lambda:named("settingRow-missingNetwork"))
        back();page("wifi")
        assert not named("settingRow-/fixture/saved1")
        tap("settingRow-/fixture/ap1",90)
        assert controller.dialog["kind"]=="password" and not keyboard_open()
        tap("settingsSecret")
        wait(keyboard_open)
        assert one("shellKeyboard").property("purpose")=="password"
        assert secret.mapToScene(QPointF(0,secret.height())).y()<one("shellKeyboard").mapToScene(QPointF()).y()
        tap("settingsSecretEye")
        assert secret.property("passwordRevealed") and keyboard_open()
        assert one("shellKeyboard").property("language")=="en"
        assert not any(v.property("actionKey")=="language" for v in named("shellKey"))
        for char in "synthetic-secret":press_key(char)
        assert secret.property("text")=="synthetic-secret"
        tap("settingsSecretEye")
        assert not secret.property("passwordRevealed") and keyboard_open()
        press_key("Готово")
        ready()
        assert ("wifi","/fixture/ap1","synthetic-secret") in calls
        assert not controller.dialog and not keyboard_open() and secret.property("text")==""
        back()
        page("root")
        state["wifi"]=dict(available=False,message=FALLBACK,networks=[],saved=[],current="example0",ip="")
        tap("settingRow-wifi",70)
        page("wifi")
        assert one("settingRow-unavailable")
        assert one("settingToggle-wifi")
        back()
        page("root")
        tap("settingRow-bluetooth",70)
        page("bluetooth")
        assert one("settingRow-/fixture/device1")
        check_detail_alignment("/fixture/device1","Extra")
        check_detail_alignment("/fixture/device3","Indicator")
        tap("settingRow-/fixture/device1",50)
        ready()
        assert ("bluetooth","disconnect","/fixture/device1") in calls
        tap("settingRow-/fixture/device2",one("settingRow-/fixture/device2").width()-35)
        ready()
        assert one("settingsLocalConfirm")
        assert ("bluetooth","forget","/fixture/device2") not in calls
        tap("uiDialogReject")
        assert not named("settingsLocalConfirm") and ("bluetooth","forget","/fixture/device2") not in calls
        tap("settingRow-/fixture/device2",one("settingRow-/fixture/device2").width()-35)
        tap("uiDialogAccept")
        ready()
        assert ("bluetooth","forget","/fixture/device2") in calls
        abandon_queued_pair(back)
        page("root")
        assert ("stopDiscovery",) in calls
        assert (bus.starts,bus.stops)==(1,0)
        previous_callback=bus.callback
        tap("settingRow-power")
        page("power")
        assert (bus.starts,bus.stops)==(1,1) and bus.callback is None
        status=("fixture-power","status")
        count=calls.count(status)
        controller.refresh()
        previous_callback(NM)
        previous_callback(BLUEZ)
        QTest.qWait(280)
        assert calls.count(status)==count
        assert not controller._fallback.isActive()
        tap("settingToggle-perm")
        ready()
        assert calls[-2:]==[("fixture-power","charge-mode","perm"),status]
        tap("settingToggle-perm")
        ready()
        assert calls[-2:]==[("fixture-power","charge-mode","default"),status]
        tap("settingRow-battery")
        page("battery")
        for key in ("default","travel","fast","perm"):assert one("settingRow-"+key)
        tap("settingRow-fast")
        ready()
        assert calls[-2:]==[("fixture-power","charge-mode","fast"),status]
        back()
        page("power")
        tap("settingRow-shutdown")
        page("shutdown")
        before=commands()
        for action,ident in (("reboot-full",""),("firmware",""),("kernel","cp1")):
            controller.preparePower(action,ident)
            assert not controller.dialog and commands()==before
        for key,argv in (("poweroff",("fixture-power","power","poweroff")),
                         ("reboot",("fixture-power","power","reboot")),
                         ("reboot-full",("fixture-power","power","reboot-full")),
                         ("firmware",("fixture-power","power","firmware")),
                         ("cp1",("fixture-power","reboot-kernel","cp1")),
                         ("debian",("fixture-power","reboot-kernel","debian"))):
            if key=="reboot-full":
                tap("settingRow-advanced")
                page("advanced")
                assert one("settingRow-currentKernel")
                before=commands()
                for action in ("reboot","poweroff"):
                    controller.preparePower(action,"")
                    assert not controller.dialog and commands()==before
            before=commands()
            tap("settingRow-"+key)
            assert controller.dialog["kind"]=="confirm"
            assert ("Може зависнути після сну" in controller.dialog["message"])==(key not in ("poweroff","reboot"))
            assert commands()==before
            back()
            assert commands()==before and not controller.dialog
            tap("settingRow-"+key)
            tap("settingsConfirm")
            ready()
            assert commands()==before+[argv]
            assert calls[-1]==status
            assert controller.error=="Запит прийнято"
            controller.refresh()
            assert controller.error=="Запит прийнято"
        back()
        page("shutdown")
        back()
        page("power")
        back()
        page("root")
        assert (bus.starts,bus.stops)==(2,1) and bus.callback is not None
        tap("settingRow-bluetooth",70)
        page("bluetooth")
        def leave():
            root.longBack();QTest.qWait(40)
        abandon_queued_pair(leave)
        wait(lambda:root.property("screenName")=="home")
        assert (bus.starts,bus.stops)==(2,2) and bus.callback is None
        assert root.findChild(type(root),"settingsPanel") is None
        assert not named("settingsPanel")
        root.showSettings()
        page("root")
        tap("settingRow-power")
        page("power")
        tap("settingRow-shutdown")
        page("shutdown")
        before=commands()
        tap("settingRow-poweroff")
        assert controller.dialog["kind"]=="confirm"
        root.longBack()
        wait(lambda:root.property("screenName")=="home" and not controller.dialog)
        assert not named("settingsPanel") and commands()==before
        assert not warnings,warnings

        class SlowBus(Bus):
            def stop(self): wifi.hold.set()
        wifi.hold=Event()
        slow=SettingsModel(view,radio=Radio(),power=PowerModel("fixture-power"),
                           bluez=Blue(),nm=wifi,bus=SlowBus())
        before=calls.count(("wifi-refresh",))
        slow.openPage("wifi")
        wait(lambda:calls.count(("wifi-refresh",))==before+1)
        started=time.monotonic()
        slow.stop()
        assert time.monotonic()-started<2
        assert wifi.hold.is_set()
        print("PASS Settings navigation, D-Bus refresh, cancellation, secret clearing, power and radio actions")
    finally:
        controller.stop()
        view.close()
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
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
