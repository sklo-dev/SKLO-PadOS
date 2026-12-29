# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 4: Налаштування нового вигляду. Лише вигадані служби й дані."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]

SCRIPT = r'''
import os,time
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QMetaObject,QObject,QPointF,QUrl,Qt,Q_ARG,Q_RETURN_ARG
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete,isValid
from main import load_config,external_settings,HERE
from builtin_programs import TILES
from programs_model import ProgramsModel
from settings_model import SettingsModel
from app_manager import AppManager
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])
def until(predicate,seconds=6):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

with TemporaryDirectory() as tmp:
    home=Path(tmp)
    config=external_settings(load_config(HERE/"tests/legacy-shell.json"))
    view=QQuickView()
    programs=ProgramsModel(view,home=home,sound=False)
    settings=SettingsModel(view,fixture=True,audio_enabled=True)
    manager=AppManager(view,config=config,tiles=TILES,programs=programs,fixture=True)
    manager.syncDock(config)
    keyboard=attach_keyboard(view)
    tones=[];settings.toneModeChanged.connect(tones.append)
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
          "wifi":{"state":"up","arcs":3},"wifiBand":"5","bluetooth":"on","bluetoothDevices":[{"kind":"headphones","percent":50}],"volume":11}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="apps",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,appManager=manager,
        keyboardBridge=keyboard))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show();until(view.isExposed)
        root=view.rootObject()
        def items(item):
            yield item
            for child in item.childItems():
                if isValid(child):yield from items(child)
        def named(name):
            return [x for x in items(root) if x.objectName()==name and x.isVisible()]
        def one(name):
            until(lambda:named(name));return named(name)[0]
        def panel():return one("settingsPanel")
        def page(value):
            until(lambda:panel().property("page")==value);QTest.qWait(30)
        def settled(item):
            last=None
            def same():
                nonlocal last
                QTest.qWait(30)
                now=(item.mapToScene(item.boundingRect().center()).toPoint(),item.width(),item.height())
                stable,last=now==last,now
                return stable
            until(same)
        def reveal(item):
            # Прокрутити сторінку, якщо ціль нижче видимої частини.
            view_=one("settingsPageLoader").property("item")
            if view_.property("contentY") is None:return
            if any(x is item for x in items(view_)):
                top=item.mapToItem(view_,QPointF()).y()
                if top<0 or top+item.height()>view_.height():
                    content=view_.property("contentItem")
                    y=item.mapToItem(content,QPointF()).y()
                    view_.setProperty("contentY",max(0,min(y,view_.property("contentHeight")-view_.height())))
        def tap(item,x=None):
            reveal(item);settled(item)
            assert item.isEnabled(),item.objectName()
            assert item.width()>=44 and item.height()>=44,(item.objectName(),item.width(),item.height())
            point=item.mapToScene(QPointF(item.width()/2 if x is None else x,item.height()/2)).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
            QTest.qWait(30)
        def row(ident):return one("settingRow-"+ident)
        def back():root.back();QTest.qWait(40)
        def crumbs():
            found=sorted((x for x in items(one("settingsCrumbs")) if x.objectName().startswith("uiCrumb") and x.isVisible()),
                         key=lambda x:x.objectName())
            return [next(t for t in items(x) if t.property("text") is not None).property("text") for x in found]
        def call(name,*args):
            result=QMetaObject.invokeMethod(panel(),name,Qt.ConnectionType.DirectConnection,
                Q_RETURN_ARG("QVariant"),*(Q_ARG("QVariant",a) for a in args))
            return result.toVariant() if hasattr(result,"toVariant") else result
        def shot(name):
            folder=os.environ.get("SKLO_SHOTS")
            if not folder:return
            for tone in ("night","day"):
                root.setProperty("live",{**live,"tone":tone});QTest.qWait(400)
                view.grabWindow().save(f"{folder}/{name}-{tone}.png")
            root.setProperty("live",live);QTest.qWait(300)
        def query(text):
            one("settingsSearch").setProperty("text",text);QTest.qWait(40)

        root.showSettings();page("root")
        # Без «‹ Назад» і «Закрити», без крихт у корені.
        assert not named("settingsBack") and not named("settingsClose") and not named("settingsCrumbs")
        assert row("wifi").property("spec").toVariant()["value"]=="Під’єднано · 5 ГГц"
        assert row("bluetooth").property("spec").toVariant()["value"]=="Під’єднано пристроїв: 1"
        assert row("power").property("spec").toVariant()["value"]=="84 %"
        assert row("display").property("spec").toVariant()["value"]=="80 % · Авто"
        assert row("status").property("spec").toVariant()["value"]=="4 з 4"
        # Порядок кореня: зв'язок, екран і звук, введення, програми, система.
        order=[i.objectName() for i in sorted((row(n) for n in ("airplane","wifi","bluetooth","display","volume",
            "status","keyboard","gestures","programs","vault","power","datetime")),
            key=lambda i:i.mapToScene(QPointF()).y())]
        assert order==[row(n).objectName() for n in ("airplane","wifi","bluetooth","display","volume",
            "status","keyboard","gestures","programs","vault","power","datetime")],order
        last=row("datetime")
        assert last.mapToScene(QPointF(0,last.height())).y()<=1004   # усе видно без гортання
        shot("root")

        # Кожен розділ відкривається, має крихти й закривається «Назад».
        paths={"wifi":["Wi-Fi"],"bluetooth":["Bluetooth"],"power":["Живлення"],"programs":["Програми"],
               "datetime":["Дата й час"],"keyboard":["Клавіатура"],"display":["Екран і тема"],
               "volume":["Звук"],"status":["Смуга стану"],"gestures":["Жести"]}
        for ident,path in paths.items():
            tap(row(ident),80);page(ident)
            assert crumbs()==["Налаштування"]+path,(ident,crumbs())
            assert one("settingsPageLoader").property("item") is not None
            assert not named("settingsSearchBox")
            shot(ident)
            back();page("root")
        # Вкладені екрани: крок за кроком і крихтами.
        tap(row("power"),80);page("power");tap(row("battery"),80);page("battery");shot("battery")
        tap(row("calibration"),80);page("calibration")
        assert crumbs()==["Налаштування","Живлення","Акумулятор","Калібрування батареї"];shot("calibration")
        back();page("battery");back();page("power")
        tap(row("shutdown"),80);page("shutdown");shot("shutdown")
        tap(row("advanced"),80);page("advanced");shot("advanced")
        tap(one("uiCrumb1"));page("power")
        tap(one("uiCrumb0"));page("root")
        tap(row("wifi"),80);page("wifi");tap(one("settingInfo-current"));page("wifiDetail")
        assert crumbs()==["Налаштування","Wi-Fi","Відомості про мережу"]
        shot("wifi-detail")
        tap(one("settingExtra-networkIP"))
        assert QGuiApplication.clipboard().text()=="192.0.2.10"
        assert one("settingsNotice").property("text")=="Скопійовано: 192.0.2.10"
        back();page("wifi");back();page("root")

        # Пошук: знаходить, відкриває місце; «Назад» спершу очищає.
        query("uefi")
        assert named("settingRow-search-firmware") and not named("settingRow-airplane")
        shot("search")
        back();assert not one("settingsSearch").property("text") and named("settingRow-airplane")
        query("щосьчогонемає");assert named("settingRow-searchEmpty")
        query("яскрав");tap(row("search-brightness"),80);page("display")
        assert not named("settingsSearch")
        back();page("root")
        query("Здоров'я");assert named("settingRow-search-battery")
        query("")
        index=call("searchIndex")
        assert len(index)>35
        for entry in index:
            if entry["target"]=="vault":continue
            call("openResult",entry);page(entry["target"])
            if entry["anchor"]:until(lambda:named(entry["anchor"]))
            call("navigate","root");page("root")
        call("openResult",next(e for e in index if e["key"]=="kernel"));page("advanced")
        item=one("settingRow-currentKernel")
        view_=one("settingsPageLoader").property("item")
        until(lambda:0<=item.mapToItem(view_,QPointF()).y()<=view_.height())
        call("navigate","root");page("root")

        # «Екран і тема».
        tap(row("display"),80);page("display")
        slider=one("settingsBrightness")
        tap(slider,slider.width()-6)
        until(lambda:settings.brightness==100)
        tap(one("toneMode-day"))
        assert settings.data["toneMode"]=="day" and tones==["day"]
        tap(one("toneMode-auto"));assert tones==["day","auto"]
        tap(one("clockStyle-compact"))
        assert settings.data["timePrefs"]["style"]=="compact" and root.property("timePrefs").toVariant()["style"]=="compact"
        assert one("clockStyle-compact").property("label")=="Маленький"
        tap(one("clockStyle-large"))
        assert one("displayIdleText").property("text")=="Екран гасне через 2 хв без дотиків"
        assert not any(x.property("label") in ("5 хв","10 хв","Ніколи") for x in items(panel()))
        back();page("root")
        # З «Дати й часу» є перехід до розміру годинника; сам формат лишився там.
        tap(row("datetime"),80);page("datetime")
        tap(one("clock12"));assert settings.data["timePrefs"]["format24"] is False
        tap(one("clock24"))
        tap(one("timeZoneSearch"));one("zoneQuery")
        back();assert not named("zoneQuery");page("datetime")
        tap(one("timeClockSize"));page("display");back();page("root")

        # Підтвердження: забути пристрій Bluetooth.
        tap(row("bluetooth"),80);page("bluetooth")
        tap(one("settingExtra-/fixture/device1"));one("settingsLocalConfirm");shot("bluetooth-forget")
        back();assert not named("settingsLocalConfirm") and panel().property("page")=="bluetooth"
        tap(one("settingExtra-/fixture/device1"));tap(one("uiDialogReject"));assert not named("settingsLocalConfirm")
        tap(one("settingExtra-/fixture/device1"));call("navigate","volume");page("volume")
        assert not named("settingsLocalConfirm")
        call("navigate","bluetooth");page("bluetooth");assert not named("settingsLocalConfirm")
        call("navigate","root");page("root")
        # Запит моделі теж закривається при будь-якому переході.
        for target in ("root","display","vault"):
            call("navigate","shutdown");page("shutdown")
            tap(row("poweroff"),80)
            assert settings.dialog["source"]=="power" and named("settingsDialog")
            if target=="root":shot("poweroff")
            call("navigate",target)
            assert not settings.dialog and not named("settingsDialog")
            if target=="vault":
                until(lambda:root.property("screenName")=="program")
                root.goHome();until(lambda:root.property("screenName")=="home")
                root.showSettings();page("root")
            else:page(target)
        call("navigate","shutdown");page("shutdown");tap(row("reboot"),80)
        root.longBack();until(lambda:root.property("screenName")=="home" and not settings.dialog)
        root.showSettings();page("root");assert not named("settingsDialog")

        # Пароль Wi-Fi: поле й кнопка видимі над клавіатурою.
        tap(row("wifi"),80);page("wifi")
        tap(row("/fixture/ap2"),90)
        secret=one("settingsSecret");assert not secret.property("passwordRevealed")
        secret.setProperty("text","synthetic-secret-107")
        tap(secret)
        keys=one("shellKeyboard");until(lambda:keys.property("opened"));QTest.qWait(300)
        top=keys.mapToScene(QPointF()).y()
        for item in (secret,one("settingsConfirm"),one("settingsSecretEye")):
            assert item.mapToScene(QPointF(0,item.height())).y()<=top,(item.objectName(),top)
        shot("wifi-password-keyboard")
        back();until(lambda:not keys.property("opened"));assert settings.dialog
        back();assert not settings.dialog and secret.property("text")==""
        back();page("root")
        # Пошук з відкритою клавіатурою: результати видимі.
        tap(one("settingsSearch"))
        until(lambda:one("shellKeyboard").property("opened"))
        query("жести");shot("search-keyboard")
        assert row("search-gestures").mapToScene(QPointF(0,60)).y()<=one("shellKeyboard").mapToScene(QPointF()).y()
        back();back();assert not one("settingsSearch").property("text")
        back();until(lambda:root.property("screenName")=="home")
        assert not warnings,warnings
        print("PASS 107")
    finally:
        manager.stop();programs.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''

SAVE_SCRIPT = r'''
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from backlight import Backlight
from settings_model import SettingsModel,fixture_state
from theme_preference import load_tone,save_tone

app=QCoreApplication([])
def until(predicate):
    end=time.monotonic()+5
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

with TemporaryDirectory() as tmp:
    home=Path(tmp)
    assert load_tone(home,"night")==("night","")
    save_tone(home,"day")
    assert load_tone(home,"auto")==("day","")
    target=home/".config/sklo-shell/theme.json"
    target.write_bytes(b'{"tone":"pink"}');target.chmod(0o600)
    mode,error=load_tone(home,"auto")
    assert mode=="auto" and error

    lights=Backlight(home,setter=Mock())
    assert lights.timeouts()=={"off":120,"sleep":300}
    conf=home/"etc/sklo/power.conf";conf.parent.mkdir(parents=True)
    conf.write_text("# comment\nSCREEN_OFF_AFTER=0 # off\nSLEEP_AFTER=0\nLID_WAKE=1\n")
    assert lights.timeouts()=={"off":0,"sleep":300}
    conf.write_text("SCREEN_OFF_AFTER = 600\nSLEEP_AFTER=60\n")
    assert lights.timeouts()=={"off":600,"sleep":60}

    radio=Mock();radio.snapshot.return_value=fixture_state()["radio"]
    saved=[]
    def save(mode):
        if mode=="night":raise OSError("read only")
        saved.append(mode)
    model=SettingsModel(radio=radio,power=Mock(),bluez=Mock(),nm=Mock(),bus=Mock(),backlight=lights,
                        tone_save=save)
    applied=[];model.toneModeChanged.connect(applied.append)
    try:
        model.setToneMode("day")
        assert not applied and not saved
        model.openPage("display")
        until(lambda:not model.busy and model.data["idle"])
        assert model.data["idle"]=={"off":600,"sleep":60}
        model.setToneMode("day")
        until(lambda:applied==["day"])
        assert saved==["day"] and model.data["toneMode"]=="day"
        until(lambda:not model.busy)
        model.setToneMode("night")
        until(lambda:model.data["toneError"] and not model.busy)
        assert model.data["toneMode"]=="day" and applied==["day"]
        model.setToneMode("pink")
        assert not model.busy
        # Перехід з екрана не губить уже замовлений запис теми.
        model.setToneMode("auto");model.openPage("status")
        until(lambda:applied==["day","auto"])
        assert saved==["day","auto"]
    finally:
        model.stop()
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class SettingsNewLookTests(unittest.TestCase):
    def run_script(self, script, timeout):
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-c", script], cwd=SHELL,
                env={**os.environ, "HOME": home, "QT_QPA_PLATFORM": "offscreen",
                     "QT_QUICK_BACKEND": "software", "QT_SCALE_FACTOR": "1",
                     "QML_DISABLE_DISK_CACHE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True, text=True, timeout=timeout)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("synthetic-secret", result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)

    def test_sections_search_display_and_confirmations(self):
        self.run_script(SCRIPT, 180)

    def test_tone_preference_and_idle_times(self):
        self.run_script(SAVE_SCRIPT, 30)


if __name__ == "__main__":
    unittest.main()
