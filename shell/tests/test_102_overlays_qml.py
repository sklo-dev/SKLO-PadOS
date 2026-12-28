# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 1б нового вигляду: Док, перемикач, шторка, живлення, клавіатура, яскравість."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))
from backlight import Backlight, BacklightError  # noqa: E402

REDESIGNED = ("Dock", "DockOverlay", "DockContextMenu", "AppSwitcher", "QuickShade", "PowerMenu",
              "NotificationCard", "VolumePopup", "ScreenshotThumbnail", "KeyboardPanel", "UiGlyph")


def fake_backlight(folder, raw=128, maximum=255):
    device = Path(folder) / "sys/class/backlight/lcd-backlight"
    device.mkdir(parents=True)
    (device / "brightness").write_text(f"{raw}\n")
    (device / "max_brightness").write_text(f"{maximum}\n")


class BacklightTests(unittest.TestCase):
    def test_read_write_and_limits(self):
        with tempfile.TemporaryDirectory() as root:
            written = []
            self.assertEqual(Backlight(root, written.append).read(), -1)
            self.assertRaises(BacklightError, Backlight(root, written.append).write, 50)
            fake_backlight(root)
            light = Backlight(root, written.append)
            self.assertEqual(light.read(), 50)
            for percent in (100, 50, 0, 900):
                light.write(percent)
            self.assertEqual(written, [255, 128, 13, 255])
            (Path(root) / "sys/class/backlight/lcd-backlight/brightness").write_text("0\n")
            self.assertEqual(light.read(), -1, "screen off: no slider")

    def test_autobrightness_is_reported_only_while_fresh(self):
        with tempfile.TemporaryDirectory() as root:
            light = Backlight(root, None)
            self.assertFalse(light.auto())
            state = Path(root) / "run/sklo-autobright/state"
            state.parent.mkdir(parents=True)
            state.write_text("lux=1 want=2 cur=3\n")
            self.assertTrue(light.auto())
            old = time.time() - 60
            os.utime(state, (old, old))
            self.assertFalse(light.auto())


class SourceTests(unittest.TestCase):
    def test_redesigned_files_use_the_new_palette_only(self):
        for name in REDESIGNED:
            self.assertNotIn("colorFor", (SHELL / "qml" / f"{name}.qml").read_text(), name)


SCRIPT = r'''
import os
import time
from pathlib import Path
from PySide6.QtCore import QObject,QPointF,QPoint,QUrl,Qt,Property,Signal,Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from backlight import Backlight,BacklightError
from settings_model import SettingsModel
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])

# Real (non-fixture) model: writes are asynchronous, the last value wins, errors are shown.
root_dir=Path(os.environ["HOME"])/"root"
written=[]
fail=[False]
def setter(raw):
    time.sleep(.05)
    if fail[0]:raise BacklightError("Не вдалося змінити яскравість")
    written.append(raw)
    (root_dir/"sys/class/backlight/lcd-backlight/brightness").write_text(str(raw))
class Quiet:
    def __getattr__(self,name):return lambda *a,**k:None
def wait(predicate,seconds=6):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:QTest.qWait(10)
    assert predicate(),"deadline"
class Radio:
    def snapshot(self):return dict(airplane=False,airplaneAvailable=True,wifi=True,wifiAvailable=True,
        wifiHard=False,bluetooth=True,bluetoothAvailable=True,bluetoothHard=False)
real=SettingsModel(radio=Radio(),bus=Quiet(),power=Quiet(),bluez=Quiet(),nm=Quiet(),
                   audio_enabled=False,backlight=Backlight(root_dir,setter))
assert real.brightness==-1
real.setBrightness(50)
assert not written
real.quickOpen(True)
assert real.brightness==50 and not real.brightnessAuto
for value in (60,70,80,90):real.setBrightness(value)
wait(lambda:written and written[-1]==230)
assert len(written)<=2,written
fail[0]=True
real.setBrightness(20)
wait(lambda:real.brightnessError)
assert real.brightness==90
real.stop()

view=QQuickView()
view.resize(768,1024)
model=SettingsModel(view,fixture=True,audio_enabled=True)
bridge=attach_keyboard(view)
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
live=dict(clock="09:41",date="Четвер, 17 грудня",tone="night",volume=11,bluetooth="on",
          wifi=dict(state="up",arcs=3),battery=dict(state="battery",percent=78,severity="normal"))
config=load_config(HERE/"tests/legacy-shell.json")
apps=config["dock"]["apps"][:2]
dock=dict(items=[dict(apps[0],menu=[dict(action="open",label="Відкрити",enabled=True,conId="")]),
                 dict(apps[1],running=True,menu=[dict(action="close",label="Завершити",enabled=True,conId="")])],
          pinnedCount=2,hasExtra=False)
view.setInitialProperties(dict(settings=config,settingsModel=model,live=live,asyncAssets=False,
                               keyboardBridge=bridge,dockModel=dock))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
view.show()
root=view.rootObject()

def items(parent=None):
    parent=parent or root
    yield parent
    for child in parent.childItems():yield from items(child)
def named(name,parent=None):
    return [i for i in items(parent) if i.objectName()==name and i.isVisible()]
def one(name,parent=None):
    wait(lambda:named(name,parent))
    return named(name,parent)[0]
def rect(item):
    point=item.mapToItem(root,QPointF())
    return (point.x(),point.y(),item.width(),item.height())
def overlap(a,b):
    return a[0]<b[0]+b[2] and b[0]<a[0]+a[2] and a[1]<b[1]+b[3] and b[1]<a[1]+a[3]
def click(x,y):
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(x),round(y)))
    QTest.qWait(80)
def tap(item):
    x,y,w,h=rect(item);click(x+w/2,y+h/2)

# Dock: compact panel, page dots switch Home and the catalog.
panel=rect(one("compactDockPanel"))
assert panel[1]+panel[3]==1004 and panel[3]==86,panel
for tile in named("dockAppTile"):assert tile.width()==56
for name in ("dockPage-home","dockPage-apps"):
    x,y,w,h=rect(one(name))
    assert w>=44 and h>=44
tap(one("dockPage-apps"))
assert root.property("screenName")=="apps" and one("dockMenuOutline")
tap(one("dockPage-home"))
assert root.property("screenName")=="home"
assert not named("dockCloseBadge")

# Switching overlay: close buttons for closable apps only, never over an icon.
root.showSettings()
closed=[]
root.quitRequested.connect(closed.append)
root.showDockOverlay()
overlay=one("dockOverlay")
badges=named("dockCloseBadge",overlay)
assert len(badges)==1
assert badges[0].width()>=44 and badges[0].height()>=44
for tile in named("dockAppTile",overlay)+named("dockMenuTile",overlay):
    assert not overlap(rect(badges[0]),rect(tile)),(rect(badges[0]),rect(tile))
tap(badges[0])
assert closed==[apps[1]["app_id"]] and not root.property("dockOverlayOpen")

# Full-height shade: no volume slider, real toggles, brightness.
root.setProperty("screenName","home")
root.setProperty("shadeOpen",True)
shade=one("quickShade")
QTest.qWait(100)
assert rect(one("shadeSurface"))==(0,0,768,1024)
assert not named("volumeSlider",shade) and not named("shadeVolume")
assert not named("shadeSwitcher"),"no switcher model, no tile"
for name in ("shadeTile-wifi","shadeTile-bluetooth","shadeTile-airplane","shadeTile-mute",
             "shadeSettings","shadeClose","shadeBrightnessSlider","shadeSwipeTarget"):
    item=one(name)
    assert item.width()>=44 and item.height()>=44,name
tap(one("shadeTile-airplane"))
assert model.data["radio"]["airplane"] and one("shadeStatus").property("text")=="Авіарежим увімкнено"
tap(one("shadeTile-mute"))
assert model.muted
x,y,w,h=rect(one("shadeBrightnessSlider"))
click(x+w-2,y+h/2)
assert model.brightness==100
click(x+2,y+h/2)
assert model.brightness==5 and one("shadeBrightnessValue").property("text")=="5 %"
tap(one("shadeSwipeTarget"))
assert not root.property("shadeOpen")
root.setProperty("shadeOpen",True)
QTest.qWait(100)
tap(one("shadeSettings"))
wait(lambda:root.property("screenName")=="settings")
assert not root.property("shadeOpen")

class Switcher(QObject):
    openedChanged=Signal()
    def __init__(self):super().__init__();self.calls=0
    @Property(bool,notify=openedChanged)
    def opened(self):return False
    @Slot()
    def toggle(self):self.calls+=1
switcher=Switcher()
root.setProperty("switcherModel",switcher)
root.setProperty("shadeOpen",True)
QTest.qWait(100)
tap(one("shadeSwitcher"))
assert switcher.calls==1
root.setProperty("shadeOpen",False)

# Power menu: card inside a scrim; gaps are swallowed, a tap outside closes it.
root.setProperty("screenName","home")
def power():
    model.desktopSample(dict(volume=11,event=dict(seq=power.seq,event="open"),
                             audio=dict(volume=model.volume,muted=model.muted,outputs=model.audioOutputs,
                                        active=model.audioActive,error="")))
    power.seq+=1
    return one("powerMenu")
power.seq=1
# Перша вибірка лише ініціалізує лічильник подій апаратної кнопки.
model.desktopSample(dict(event=None,audio=dict(volume=model.volume,muted=model.muted,
    outputs=model.audioOutputs,active=model.audioActive,error="")))
power()
card=rect(one("powerCard"))
click(card[0]+8,card[1]+8)
assert model.menuOpen
model._menu_running=True;model._menu_changed(True)
click(20,500)
assert model.menuOpen
model._menu_running=False;model._menu_changed(True)
click(20,500)
assert not model.menuOpen and root.property("screenName")=="home"
power()
for name in ("powerMenu-poweroff","powerMenu-reboot","powerMenu-cancel"):
    item=one(name)
    assert item.width()>=44 and item.height()>=44
assert one("powerSelection-cancel")
# Over an open vault the backdrop is opaque.
menu=one("powerMenu"); backdrop=one("powerBackdrop")
assert backdrop.property("color").alphaF()<1
menu.setProperty("concealed",True)
assert backdrop.property("color").alphaF()==1
menu.setProperty("concealed",False)
tap(one("powerMenu-cancel"))
assert not model.menuOpen

# Keyboard: same height, keys painted from the palette.
def token(theme,name):return theme[name].lower()
night=dict(keyBg="#1a2e38",keyAlt="#11212a",accent="#7fe2cc")
day=dict(keyBg="#ffffff",keyAlt="#d4e3e1",accent="#0f766e")
root.showSettings()
keyboard=one("settingsPanel")
panel=[i for i in items() if i.objectName()=="shellKeyboard"][0]
field=root.findChild(QObject,"uiSearchInput")
root.setProperty("screenName","apps")
field=one("appsSearch")
QTest.qWait(150)
from PySide6.QtCore import QMetaObject,Q_ARG
assert QMetaObject.invokeMethod(panel,"request",Q_ARG("QVariant",field),Q_ARG("QVariant","search"),
                                Q_ARG("QVariant",""),Q_ARG("QVariant",None))
wait(lambda:panel.property("opened"))
QTest.qWait(250)
assert panel.height()==223,panel.height()
for tone,colors in (("night",night),("day",day)):
    root.setProperty("live",{**live,"tone":tone})
    QTest.qWait(150)
    keys={}
    for key in named("shellKey"):keys.setdefault(key.property("actionKey"),key)
    assert keys["text"].property("color").name()==colors["keyBg"]
    assert keys["shift"].property("color").name()==colors["keyAlt"]
    assert keys["enter"].property("color").name()==colors["accent"]
    assert keys["text"].property("radius")==12

assert not warnings,warnings
model.stop()
view.close()
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class OverlayQmlTests(unittest.TestCase):
    def test_new_overlays(self):
        with tempfile.TemporaryDirectory() as home:
            fake_backlight(Path(home) / "root")
            result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=SHELL,
                env={**os.environ, "HOME": home, "QT_QPA_PLATFORM": "offscreen",
                     "QT_QUICK_BACKEND": "software", "QT_SCALE_FACTOR": "1",
                     "QML_DISABLE_DISK_CACHE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)


if __name__ == "__main__":
    unittest.main()
