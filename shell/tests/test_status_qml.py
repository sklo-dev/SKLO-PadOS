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
from PySide6.QtCore import QPointF,QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config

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
view.setInitialProperties(dict(settings=load_config(HERE/"config/shell.example.json"),live=live,asyncAssets=False))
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
for width,height in ((768,1024),(576,768),(1536,2048)):
    view.resize(width,height)
    QTest.qWait(40)
    for flags in product((False,True),repeat=4):
        bar.setProperty("icons",dict(zip(("volume","bluetooth","wifi","percent"),flags)))
        QTest.qWait(15)
        groups=[one(n) for n in group_names if one(n).isVisible()]
        assert groups[-1].objectName()=="statusBatteryTarget"
        assert len(groups)==1+sum(flags[:3])
        for a,b in zip(groups,groups[1:]):
            assert abs(a.x()+a.width()+4-b.x())<.05
        assert abs(row.x()+row.width()-756)<.05
        assert row.x()>=516
        assert one("batteryLabel").isVisible()==flags[3]
view.resize(768,1024)
bar.setProperty("icons",dict(volume=True,bluetooth=True,wifi=True,percent=True))
QTest.qWait(50)
assert len(named("statusBluetoothDevice"))==2
assert one("statusBluetoothExtra").property("text")=="+3"
assert one("statusWifiBand").property("text")=="2,4"
for kind in ("headphones","headset","earbuds","neckband","speaker","keyboard","mouse","phone","other"):
    update(bluetoothDevices=[dict(kind=kind,percent=-1)],bluetoothExtra=0)
    device=one("statusBluetoothDevice")
    assert any(o.property("artwork")=="status-device-"+kind for o in items(device))
    assert not one("statusBluetoothExtra").isVisible()
update(bluetoothDevices=[],bluetoothExtra=0,wifiBand="")
assert not named("statusBluetoothDevice")
assert not one("statusWifiBand").isVisible()
for level,art in ((0,"status-muted"),(1,"status-sound-low"),(5,"status-sound-low"),(6,"status-sound-medium"),
                  (10,"status-sound-medium"),(11,"status-sound"),(16,"status-sound")):
    bar.setProperty("volume",level)
    assert one("statusSoundTarget").property("currentArtwork")==art
bar.setProperty("muted",True)
assert one("statusSoundTarget").property("currentArtwork")=="status-muted"
bar.setProperty("muted",False)
for tone in ("day","night"):
    for n in (0,10,20,50,97,100):
        update(tone=tone,battery=dict(state="charging",percent=n,severity="critical" if n<=10 else "low" if n<=20 else "normal"))
        assert one("batteryLabel").property("text")==str(n)
        assert one("batteryBolt").isVisible()
        fill=one("batteryFill")
        battery=one("statusBatteryTarget")
        assert abs(fill.width()-battery.property("interiorWidth")*n/100)<.1
    assert not view.grabWindow().isNull()

transform=one("clockTransform")
small=one("statusClock")
large=one("homeClock")
def endpoint(compact):
    wait(lambda:root.property("clockCompact")==compact and small.isVisible()==compact
         and large.isVisible()!=compact)
def change(name,value,compact):
    root.setProperty(name,value)
    endpoint(compact)
endpoint(False)
for screen in ("apps","settings","program"):
    # Program state is simulated here; real program open/close in test_programs_qml.
    change("screenName",screen,True)
    change("screenName","home",False)
change("shadeOpen",True,True)
change("shadeOpen",False,False)
change("homeWorkspace",False,True)
change("homeWorkspace",True,False)
# Duplicate workspace/home events must not restart settled scale.
root.goHome()
root.setProperty("homeWorkspace",True)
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
