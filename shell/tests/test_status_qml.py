# SPDX-License-Identifier: GPL-2.0-or-later
"""035: actual offscreen layout and clock state transitions."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from itertools import product
import time
from PySide6.QtCore import QObject,Property,QPointF,QUrl,Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from settings_model import SettingsModel

app=QGuiApplication([])
view=QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
live=dict(clock="12:34",date="Середа, 9 грудня",tone="night",
    battery=dict(state="battery",percent=97,severity="normal"),
    wifi=dict(state="up",arcs=3),bluetooth="on",volume=16,
    bluetoothDevices=[dict(kind="earbuds",percent=100),dict(kind="keyboard",percent=0)],
    bluetoothExtra=3,wifiBand="2,4")
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,asyncAssets=False))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
root=view.rootObject()
view.show()
QTest.qWait(250)

def items(parent):
    yield parent
    for child in parent.childItems():yield from items(child)

def named(name):
    return [x for x in items(root) if x.objectName()==name]

def one(name):
    return named(name)[0]

def wait(predicate,seconds=3):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:QTest.qWait(10)
    assert predicate(), "deadline"

def update(**kw):
    live.update(kw)
    root.setProperty("live",dict(live))
    QTest.qWait(30)

bar=one("statusGestureTarget").parentItem()
row=one("statusSymbols")
group_names=("statusSoundTarget","statusBluetoothTarget","statusWifiTarget","statusBatteryTarget")

def positioned_groups(flags):
    targets=[one(n) for n in group_names]
    groups=[target for target in targets if target.isVisible()]
    # 101: 8 pt between groups, 24 pt right margin.
    return (tuple(target.isVisible() for target in targets)==flags[:3]+(True,)
            and all(abs(a.x()+a.width()+8-b.x())<.05 for a,b in zip(groups,groups[1:]))
            and abs(row.x()+row.width()-744)<.05)

for width,height in ((768,1024),(576,768),(1536,2048)):
    view.resize(width,height)
    wait(lambda:root.width()==width and root.height()==height)
    for flags in product((False,True),repeat=4):
        bar.setProperty("icons",dict(zip(("volume","bluetooth","wifi","percent"),flags)))
        wait(lambda:positioned_groups(flags))
        # Only the small clock shares the strip now (it ends before x=420).
        assert row.x()>=480,row.x()
        assert one("batteryLabel").isVisible()==flags[3]
view.resize(768,1024)
bar.setProperty("icons",dict(volume=True,bluetooth=True,wifi=True,percent=True))
QTest.qWait(50)
devices=named("statusBluetoothDevice")
assert len(devices)==2 and all(device.isVisible() for device in devices)
update(clock="12:35")
assert named("statusBluetoothDevice")==devices
assert one("statusBluetoothExtra").property("text")=="+3"
assert one("statusWifiBand").property("text")=="2,4"
for kind in ("headphones","headset","earbuds","neckband","speaker","keyboard","mouse","phone","other"):
    update(bluetoothDevices=[dict(kind=kind,percent=-1)],bluetoothExtra=0)
    device=one("statusBluetoothDevice")
    assert named("statusBluetoothDevice")==devices and not devices[1].isVisible()
    assert any(o.property("artwork")=="status-device-"+kind for o in items(device))
    assert not one("statusBluetoothPercent").isVisible()
    assert not one("statusBluetoothExtra").isVisible()
update(bluetoothDevices=[dict(kind="mouse",percent=5)],wifiBand="5")
assert one("statusBluetoothPercent").width() >= one("statusBluetoothPercent").implicitWidth()
assert one("statusWifiBand").width() >= one("statusWifiBand").implicitWidth()
update(bluetoothDevices=[],bluetoothExtra=0,wifiBand="")
assert not any(item.isVisible() for item in devices)
assert not one("statusWifiBand").isVisible()
for level,art in ((0,"status-muted"),(1,"status-sound-low"),(5,"status-sound-low"),(6,"status-sound-medium"),
                  (10,"status-sound-medium"),(11,"status-sound"),(16,"status-sound")):
    bar.setProperty("volume",level)
    assert one("statusSoundTarget").property("currentArtwork")==art
bar.setProperty("muted",True)
assert one("statusSoundTarget").property("currentArtwork")=="status-muted"
bar.setProperty("muted",False)
def check_power_ink(tone, symbol, minimum_delta):
    theme=bar.property("theme")
    wait(lambda:theme.property("blend")==int(tone=="day") and not theme.property("preparing"))
    glyph=one(symbol)
    QTest.qWait(30)
    image=view.grabWindow()
    assert not image.isNull()
    pos=glyph.mapToItem(root,QPointF())
    ratio=image.devicePixelRatio()
    pixels=[image.pixelColor(x,y).lightness()
            for x in range(round(pos.x()*ratio),int((pos.x()+glyph.width())*ratio))
            for y in range(round(pos.y()*ratio),round((pos.y()+glyph.height())*ratio))]
    # 101: the glyph sits beside the capsule, on the screen background.
    background=image.pixelColor(round((pos.x()-2)*ratio),round(pos.y()*ratio)).lightness()
    delta=background-min(pixels) if tone=="day" else max(pixels)-background
    assert delta>=minimum_delta,(tone,symbol,delta)

for tone in ("day","night"):
    for n in (0,10,20,50,90,97,100):
        update(tone=tone,battery=dict(state="charging",percent=n,severity="critical" if n<=10 else "low" if n<=20 else "normal"))
        assert one("batteryLabel").property("text")==str(n)
        assert one("batteryBolt").isVisible()
        fill=one("batteryFill")
        battery=one("statusBatteryTarget")
        assert abs(fill.width()-battery.property("interiorWidth")*n/100)<.1
        if n>=90:
            check_power_ink(tone,"batteryBolt",115)
    update(battery=dict(state="plug",percent=100,severity="normal"))
    assert one("batteryPlug").isVisible() and one("batteryFill").property("visible")
    assert one("statusBatteryTarget").property("fillRole")=="plug"
    check_power_ink(tone,"batteryPlug",60)
    update(battery=dict(state="unknown",percent=0,severity="normal"))
    assert one("batteryLabel").property("text")=="?"
    assert not one("batteryFill").isVisible() and not one("batteryBolt").isVisible()

transform=one("clockTransform")
small=one("statusClock")
large=one("homeClock")
motion=[]
bar.clockAnimatingChanged.connect(lambda:motion.append(bar.property("clockAnimating")))
def endpoint(compact):
    wait(lambda:root.property("clockCompact")==compact and small.isVisible()==compact
         and large.isVisible()!=compact and not bar.property("clockAnimating"))
def animate(change,compact):
    motion.clear()
    change()
    wait(lambda:bar.property("clockAnimating") and transform.property("compactScale")<transform.scale()<1)
    assert large.isVisible() and not small.isVisible()
    endpoint(compact)
    assert motion==[True,False],motion

endpoint(False)
animate(lambda:root.setProperty("screenName","apps"),True)
animate(root.goHome,False)
controller=SettingsModel(root,fixture=True,audio_enabled=False)
root.setProperty("settingsModel",controller)
controller.desktopSample(dict(volume=11,event=None))
animate(root.showSettings,True)
animate(root.goHome,False)
animate(lambda:root.setProperty("shadeOpen",True),True)
animate(lambda:root.setProperty("shadeOpen",False),False)

class Switcher(QObject):
    openedChanged=Signal()
    @Property(bool,notify=openedChanged)
    def opened(self):return self._opened
    @Property("QVariantList",constant=True)
    def rows(self):return []
    @Property(bool,constant=True)
    def busy(self):return False
    @Property(str,constant=True)
    def error(self):return ""
    def set_open(self,opened):
        self._opened=opened
        self.openedChanged.emit()

switcher=Switcher(root)
switcher.set_open(False)
root.setProperty("switcherModel",switcher)
animate(lambda:switcher.set_open(True),True)
animate(lambda:switcher.set_open(False),False)
animate(lambda:controller.desktopSample(dict(volume=11,event=dict(seq=1,event="open"))),True)
animate(controller.closeMenu,False)

def leave_workspace():
    motion.clear()
    root.setProperty("homeWorkspace",False)
    assert root.property("clockCompact") and transform.scale()==transform.property("compactScale")
    assert not bar.property("clockAnimating")

leave_workspace()
QTest.qWait(50)
assert motion==[]
animate(lambda:root.setProperty("homeWorkspace",True),False)

# Workspace visibility and home_arrived can be delivered in either order.
for workspace_first in (True,False):
    leave_workspace()
    root.setProperty("screenName","apps")
    arrive=lambda:root.setProperty("homeWorkspace",True)
    first,second=(arrive,root.goHome) if workspace_first else (root.goHome,arrive)
    first()
    QTest.qWait(50)
    assert motion==[] and root.property("clockCompact")
    animate(second,False)
    root.goHome()
    arrive()
    QTest.qWait(50)
    assert motion==[True,False]

# Leaving while a modal transition is running cancels the off-screen frames.
root.setProperty("shadeOpen",True)
wait(lambda:bar.property("clockAnimating"))
leave_workspace()
assert motion==[False]
root.setProperty("shadeOpen",False)
animate(lambda:root.setProperty("homeWorkspace",True),False)
QTest.qWait(250)
assert abs(transform.scale()-1)<.001 and not small.isVisible()
assert not warnings,warnings
view.close()
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class StatusQmlTests(unittest.TestCase):
    def test_layout_and_clock(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                 "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
            capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)

if __name__=="__main__":unittest.main()
