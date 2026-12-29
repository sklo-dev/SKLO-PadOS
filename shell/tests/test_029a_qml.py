# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual Main.qml, local Qt key events, no system service or external OSK."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
import tempfile
from pathlib import Path
from PySide6.QtCore import QPointF,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView,QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import delete
from keyboard_bridge import attach_keyboard
from main import HERE,load_config
from settings_model import SettingsModel

app=QGuiApplication([])
view=QQuickView()
prefs_home=tempfile.TemporaryDirectory()
bridge=attach_keyboard(view,home=Path(prefs_home.name))
settings=SettingsModel(view,fixture=True)
live={"clock":"12:34","date":"Четвер","tone":"day","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
view.resize(768,1024)
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,
    screenName="apps",settingsModel=settings,asyncAssets=False))
warnings=[]
view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
def until(pred,seconds=4):
    end=time.monotonic()+seconds
    while not pred():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(20)
try:
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject();view.show();until(view.isExposed)
    def items(i):
        yield i
        for child in i.childItems():yield from items(child)
    def named(name):
        return [i for i in items(root) if i.objectName()==name and i.isVisible()]
    def find(name):
        return next(i for i in items(root) if i.objectName()==name)
    def tap(i):
        p=i.mapToScene(i.boundingRect().center()).toPoint()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        QTest.qWait(20)
    def key(label):
        i=next(i for i in named("shellKey") if i.property("label")==label)
        assert i.width()>=44 and i.height()>=44,(label,i.width(),i.height())
        tap(i)
    def opened():return keyboard.property("opened")
    def touch_field():
        p=search.mapToScene(QPointF(search.width()/2,search.height()/2)).toPoint()
        device=QTest.createTouchDevice()
        QTest.touchEvent(view,device).press(0,p,view).commit()
        QTest.touchEvent(view,device).release(0,p,view).commit()
        until(opened);QTest.qWait(150)
    keyboard=find("shellKeyboard")
    search=find("appsSearch")
    requests=[]
    root.showKeyboardRequested.connect(lambda:requests.append(True))
    assert not opened()
    search.forceActiveFocus()
    QTest.qWait(100)
    assert not opened()
    assert not (search.flags()&QQuickItem.Flag.ItemAcceptsInputMethod)
    touch_field()
    area=find("shellKeyArea")
    rows={}
    for k in named("shellKey"):
        pos=k.mapToItem(keyboard,QPointF(0,0))
        rows.setdefault(pos.y(),[]).append((pos.x(),pos.x()+k.width(),pos.y()+k.height()))
    assert len(rows)>=4
    for keys in rows.values():
        assert abs(min(k[0] for k in keys))<=4
        assert abs(keyboard.width()-max(k[1] for k in keys))<=4
    assert abs(keyboard.property("reservedHeight")-max(k[2] for k in rows[max(rows)]))<=4
    assert keyboard.property("purpose")=="search" and keyboard.property("enterLabel")=="Шукати"
    assert not requests
    search.setProperty("text","абв")
    search.setProperty("cursorPosition",1)
    key("ї")
    assert search.property("text")=="аїбв" and search.property("cursorPosition")==2
    search.select(1,3)
    key("ґ")
    assert search.property("text")=="аґв"
    key("⌫")
    assert search.property("text")=="ав"
    assert [i.property("text") for i in named("shellSpaceLanguage")]==["УК"]
    key("🌐")
    assert keyboard.property("language")=="en"
    assert [i.property("text") for i in named("shellSpaceLanguage")]==["EN"]
    search.setProperty("text","")
    key("⇧");key("A")
    assert search.property("text")=="A" and not keyboard.property("shift")
    key("⇧");key("⇧")
    assert keyboard.property("caps")
    key("B");key("C")
    assert search.property("text")=="ABC"
    key("⇪");key("d")
    assert search.property("text")=="ABCd"
    key("123");key("1");key("#+=");key("~")
    assert search.property("text")=="ABCd1~"
    key("ABC")
    search.setProperty("text","abcdefghijkl")
    search.setProperty("cursorPosition",12)
    backspace=next(i for i in named("shellKey") if i.property("actionKey")=="backspace")
    point=backspace.mapToScene(backspace.boundingRect().center()).toPoint()
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    QTest.qWait(850)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    left=len(search.property("text"))
    assert left<=8 and left>=0,left
    QTest.qWait(200)
    assert len(search.property("text"))==left
    # Change purpose on a fixture field to exercise layouts not yet used
    # by any local app. Direct request here is a test of panel routing only.
    keyboard.request(search,"number","Готово",None)
    assert keyboard.property("purpose")=="number"
    # Geometry is immediately usable, even before a Row/Column polish.
    coords=[(i.x(),i.y(),i.parentItem().y()) for i in named("shellKey")]
    assert len(coords)==len(set(coords)),coords
    assert len(coords)==16,coords
    assert not any(i.property("actionKey")=="language" for i in named("shellKey"))
    search.setProperty("text","")
    expected=""
    for v in ("-","1",",","2"):
        key(v);expected+=v
        assert search.property("text")==expected,(v,expected,search.property("text"),opened(),search.hasActiveFocus())
    assert search.property("text")=="-1,2"
    keyboard.request(search,"pin","Готово",None)
    search.setProperty("text","")
    key("7");key("АБВ");key("a");key("PIN");key("8")
    assert search.property("text")=="7a8"
    keyboard.request(search,"url","Перейти",None)
    search.setProperty("text","example")
    search.setProperty("cursorPosition",7)
    key(".ua")
    assert search.property("text")=="example.ua"
    search.setProperty("text","example");search.setProperty("cursorPosition",7)
    domain=next(i for i in named("shellKey") if i.property("actionKey")=="domain")
    p=domain.mapToScene(domain.boundingRect().center()).toPoint()
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
    until(lambda:keyboard.property("domainOpen"))
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
    assert len(named("shellDomain"))==4
    tap(named("shellDomain")[1])
    assert search.property("text")=="example.de"
    root.back();until(lambda:not opened())
    assert root.property("screenName")=="apps"
    root.showSettings()
    until(lambda:named("settingsPanel"))
    tap(find("settingRow-keyboard"))
    until(lambda:find("settingsPanel").property("page")=="keyboard")
    for name in ("external-sklo","external-squeekboard"):
        row=find("settingRow-"+name)
        assert row.width()>=48 and row.height()>=48
    assert settings.data["externalKeyboard"]=="squeekboard"
    tap(find("settingRow-external-sklo"))
    until(lambda:settings.data["externalKeyboard"]=="sklo")
    assert settings.data["externalKeyboardActive"]=="squeekboard"
    tap(find("settingRow-external-squeekboard"))
    until(lambda:settings.data["externalKeyboard"]=="squeekboard")
    assert not opened()
    assert bridge.enabledLanguages==["uk","en"]
    tap(find("settingToggle-de"));tap(find("settingToggle-ru"))
    assert bridge.enabledLanguages==["uk","en","de","ru"]
    from keyboard_preferences import KeyboardPrefs
    assert KeyboardPrefs(Path(prefs_home.name),["uk","en"]).load()==["uk","en","de","ru"]
    tap(find("settingToggle-uk"));tap(find("settingToggle-ru"))
    assert bridge.enabledLanguages==["en","de"]
    tap(find("settingToggle-en"))
    assert bridge.enabledLanguages==["de"] and not find("settingToggle-de").isEnabled()
    tap(find("settingToggle-uk"));tap(find("settingToggle-en"));tap(find("settingToggle-ru"))
    assert bridge.enabledLanguages==["uk","en","de","ru"]
    root.back();root.back()
    until(lambda:root.property("screenName")=="apps")
    search=find("appsSearch")
    touch_field()
    assert keyboard.property("language")=="en"
    for language,label in (("de","DE"),("ru","РУ"),("uk","УК"),("en","EN")):
        key("🌐")
        assert keyboard.property("language")==language
        assert [i.property("text") for i in named("shellSpaceLanguage")]==[label]
    key("🌐")
    assert keyboard.property("language")=="de"
    keyboard.request(search,"password","Готово",None)
    assert keyboard.property("language")=="en"
    assert not any(i.property("actionKey")=="language" for i in named("shellKey"))
    search.setProperty("text","")
    key("a");key("123");key("1");key("#+=");key("~")
    assert search.property("text")=="a1~"
    keyboard.request(search,"search","Шукати",None)
    assert keyboard.property("language")=="de"
    for code in ("uk","en","ru"):assert bridge.setLanguage(code,False)
    assert not any(i.property("actionKey")=="language" for i in named("shellKey"))
    assert keyboard.property("language")=="de"
    assert not bridge.setLanguage("de",False)
    assert bridge.setLanguage("en",True)
    key("🌐")
    assert keyboard.property("language")=="en"
    search.setProperty("text","")
    key(",");key(".")
    assert search.property("text")==",."
    search.setProperty("text","abcdef")
    search.setProperty("cursorPosition",3)
    space=next(i for i in named("shellKey") if i.property("label")=="" and i.property("actionKey")=="text")
    point=space.mapToScene(space.boundingRect().center()).toPoint()
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    until(lambda:keyboard.property("trackpadActive"))
    assert find("shellKeyArea").opacity()==0 and find("shellTrackpad").isVisible()
    QTest.mouseMove(view,point+QPointF(36,-100).toPoint())
    until(lambda:search.property("cursorPosition")==5)
    QTest.mouseMove(view,point+QPointF(18,-100).toPoint())
    until(lambda:search.property("cursorPosition")==4)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point+QPointF(18,-100).toPoint())
    assert find("shellKeyArea").opacity()==1 and not named("shellTrackpad")
    assert search.property("text")=="abcdef" and search.property("cursorPosition")==4
    assert not keyboard.property("trackpadActive") and not keyboard.property("domainOpen") and not named("shellDomain")
    tap(space)
    assert search.property("text")=="abcd ef"
    root.back();until(lambda:not opened())
    touch_field()
    root.setProperty("shadeOpen",True)
    until(lambda:not opened())
    root.setProperty("shadeOpen",False)
    QTest.qWait(150)
    assert not opened()
    touch_field()
    key("⌄");until(lambda:not opened())
    touch_field()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                     root.mapToScene(QPointF(2,150)).toPoint())
    until(lambda:not opened())
    assert not requests and find("shellKeyboard") is keyboard
    assert not warnings,warnings
finally:
    settings.stop()
    view.close();view.setSource(QUrl());app.processEvents();delete(view)
    prefs_home.cleanup()
assert not warnings,warnings
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class KeyboardQmlTests(unittest.TestCase):
    def test_local_keyboard(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
          capture_output=True,text=True,timeout=90)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
