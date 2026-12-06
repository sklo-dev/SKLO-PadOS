# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual QML pointer interactions and real subprocess to a harmless fixture CLI."""
import os,subprocess,sys,unittest
from pathlib import Path
SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import json,os,sys,tempfile,time
from pathlib import Path
from PySide6.QtCore import QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from desktop_state import DEFAULT_ICONS
from settings_model import SettingsModel,fixture_state
from power_model import PowerModel
app=QGuiApplication([])
class Bus:
    def watch(self,callback):pass
    def unwatch(self):pass
    def stop(self):pass
class Radio:
    def __init__(self):self.state=fixture_state()["radio"];self.calls=[]
    def snapshot(self):return dict(self.state)
    def airplane(self,value):self.state["airplane"]=value;self.calls.append(("airplane",value))
    def set_radio(self,kind,value):
        self.state["wifi" if kind=="wlan" else kind]=value
        self.calls.append((kind,value))
def wait(predicate,seconds=4):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:QTest.qWait(10)
    assert predicate(),"deadline"
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)
    volume=path/"volume";volume.write_text("11")
    calls=path/"calls"
    fail=path/"fail"
    helper=path/"fixture-power"
    helper.write_text("#!"+sys.executable+"\n"
        "import json,sys\nfrom pathlib import Path\n"
        "root=Path(__file__).parent\n"
        "args=sys.argv[1:]\n"
        "with (root/'calls').open('a') as f:f.write(json.dumps(args)+'\\n')\n"
        "if (root/'fail').exists():sys.exit(1)\n"
        "if args[0]=='volume':(root/'volume').write_text(args[1])\n"
        "print('OK')\n")
    helper.chmod(0o700)
    def commands():
        return [json.loads(v) for v in calls.read_text().splitlines()] if calls.exists() else []
    view=QQuickView();view.resize(768,1024)
    radio=Radio()
    controller=SettingsModel(view,radio=radio,bus=Bus(),power=PowerModel(str(helper)),
                             read_volume=lambda:int(volume.read_text()))
    controller.iconsSaved(DEFAULT_ICONS,"")
    def sample(level,seq=None,kind=None):
        controller.desktopSample(dict(volume=level,event=None if seq is None else dict(seq=seq,event=kind)))
    sample(11,10,"open")
    assert not controller.menuOpen
    saves=[]
    def saved(icons):saves.append(dict(icons));controller.iconsSaved(icons,"")
    controller.saveIconsRequested.connect(saved)
    live={"clock":"12:34","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
          "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
    view.setInitialProperties({"settings":load_config(HERE/"config/shell.example.json"),"live":live,
        "screenName":"home","settingsModel":controller,"asyncAssets":False})
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    view.show();QTest.qWait(80)
    def items(parent):
        yield parent
        for child in parent.childItems():yield from items(child)
    def named(name):
        return [v for v in items(root) if v.objectName()==name and v.isVisible()]
    def one(name):
        found=named(name);assert len(found)==1,(name,len(found));return found[0]
    def tap_point(x,y):
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(x),round(y)))
        QTest.qWait(60)
    def tap(name,localx=None,localy=None):
        target=one(name)
        p=target.mapToItem(root,QPointF(target.width()/2 if localx is None else localx,
                                      target.height()/2 if localy is None else localy))
        tap_point(p.x(),p.y())
    def swipe(x,y,x2,y2):
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(x,y))
        QTest.mouseMove(view,QPoint(x2,y2),40)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(x2,y2))
        QTest.qWait(60)
    def back():
        QTest.keyClick(view,Qt.Key.Key_Back);QTest.qWait(60)
    def art(name):
        return any(v.property("artwork")==name and v.isVisible() for v in items(root))
    try:
        assert not named("weatherCard") and not named("homeDate")
        assert not named("statusBellTarget") and not named("statusMailTarget")
        assert art("status-sound") and not art("status-muted")
        assert art("status-bt")
        root.setProperty("live",{**live,"bluetooth":"absent"})
        assert not named("statusBluetoothTarget")
        root.setProperty("live",live)
        sample(0)
        assert art("status-muted") and not art("status-sound")
        wait(lambda:bool(named("volumePopup")))
        assert not one("volumePopup").isEnabled()
        QTest.qWait(1000)
        sample(11)
        QTest.qWait(800)
        assert named("volumePopup"),"last change did not extend popup"
        wait(lambda:not named("volumePopup"),1.0)
        # Both opening gestures and all three closing routes.
        tap_point(700,20)
        assert named("quickShade")
        wait(lambda:controller.data["radio"]["wifi"])
        for name in ("wifi","bluetooth","airplane"):
            item=one("settingToggle-quick-"+name)
            assert item.width()>=44 and item.height()>=44
        tap("settingToggle-quick-wifi")
        wait(lambda:("wlan",False) in radio.calls and not controller.busy)
        assert not controller.data["radio"]["wifi"]
        tap("settingToggle-quick-bluetooth")
        wait(lambda:("bluetooth",False) in radio.calls and not controller.busy)
        tap("settingToggle-quick-airplane")
        wait(lambda:("airplane",True) in radio.calls and not controller.busy)
        slider=one("volumeSlider")
        assert slider.height()>=44
        tap("volumeSlider",slider.width()-5)
        wait(lambda:controller.volume==16 and not controller.busy)
        assert commands()==[["volume","16"]]
        fail.touch()
        tap("volumeSlider",3)
        wait(lambda:not controller.busy and bool(controller.desktopError))
        assert controller.volume==16 and volume.read_text()=="16"
        assert commands()[-1]==["volume","0"]
        fail.unlink()
        swipe(384,740,384,600)
        assert not named("quickShade")
        swipe(700,20,700,160)
        assert named("quickShade")
        tap_point(760,850)
        assert not named("quickShade")
        tap_point(700,20);assert named("quickShade")
        back();assert not named("quickShade")
        # Use the actual Settings navigation.
        root.setProperty("screenName","settings")
        wait(lambda:named("settingRow-volume") and not controller.busy)
        tap("settingRow-volume",80)
        wait(lambda:named("volumeSlider") and not controller.busy)
        tap("volumeSlider",5)
        wait(lambda:controller.volume==0 and not controller.busy)
        assert commands()[-1]==["volume","0"]
        back()
        wait(lambda:named("settingRow-status") and not controller.busy)
        tap("settingRow-status",80)
        wait(lambda:named("settingToggle-volume") and not controller.busy)
        for key in ("volume","bluetooth","wifi","percent"):
            tap("settingToggle-"+key)
        assert len(saves)==4 and saves[-1]==dict.fromkeys(DEFAULT_ICONS,False)
        for name in ("statusSoundTarget","statusBluetoothTarget","statusWifiTarget","batteryLabel"):
            assert not named(name),name
        assert named("batteryFrame") and named("statusClock")
        back();wait(lambda:named("settingRow-status") and not controller.busy)
        tap("settingsClose")
        wait(lambda:root.property("screenName")=="home")
        # Power protocol: default cancel, wrap, duplicate, close, stale.
        before=commands()
        sample(0,10,"open");assert not named("powerMenu")
        sample(0,11,"confirm");assert not named("powerMenu")
        sample(0,12,"open");wait(lambda:bool(named("powerMenu")))
        assert controller.menuSelected==2
        sample(0,13,"up");assert controller.menuSelected==1
        sample(0,13,"up");assert controller.menuSelected==1
        sample(0,14,"down");assert controller.menuSelected==2
        sample(0,15,"close");assert not controller.menuOpen
        assert commands()==before
        sample(0,16,"open");wait(lambda:bool(named("powerMenu")))
        tap("powerMenu-cancel")
        assert not controller.menuOpen and commands()==before
        # The touch reboot executes once; failure makes the menu usable again.
        sample(0,17,"open");fail.touch()
        tap("powerMenu-reboot")
        wait(lambda:not controller.busy and bool(controller.menuError))
        assert commands()==before+[["power","reboot"]]
        assert controller.menuOpen and not controller.menuRunning
        fail.unlink()
        sample(0,18,"close")
        sample(0,19,"open")
        sample(0,20,"down")
        assert controller.menuSelected==0
        sample(0,21,"confirm")
        wait(lambda:controller.menuRunning and not controller.busy)
        assert commands()==before+[["power","reboot"],["power","poweroff"]]
        assert not one("powerMenu-poweroff").isEnabled()
        sample(0,21,"confirm")
        sample(0,22,"confirm")
        QTest.qWait(80)
        assert commands()==before+[["power","reboot"],["power","poweroff"]]
        assert not warnings,warnings
        print("PASS real QML: shade tap/swipe/outside/back, shared radios, volume CLI and failure rollback, status prefs, power event/touch gates")
    finally:
        controller.stop();view.close()
'''

class DesktopQmlTests(unittest.TestCase):
    def test_actual_desktop_interactions(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
          capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
