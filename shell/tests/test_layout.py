# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the actual QML delegate layout, touch targets and texture lifecycle."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import copy
import time
import math
import xml.etree.ElementTree as ET
from PySide6.QtCore import QPointF,QPoint,QUrl,QObject,Qt
from PySide6.QtGui import QGuiApplication,QFontMetricsF
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config

app=QGuiApplication([])
view=QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
full=load_config(HERE/"tests/full-tiles.json")
example=load_config(HERE/"config/shell.example.json")
live={"clock":"12:34","date":"Субота, 5 грудня","today":{"day":"5","month":"Грудень","weekday":"Субота"},"tone":"night",
      "battery":{"state":"battery","percent":84,"severity":"normal"},
      "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
view.setInitialProperties({"settings":full,"live":live,"screenName":"home","asyncAssets":False})
warnings=[]
view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
root=view.rootObject()
view.show()
QTest.qWait(100)

def items(parent):
    yield parent
    for child in parent.childItems():
        yield from items(child)

def named(name):
    return [i for i in items(root) if i.objectName()==name]

def points(*values):
    return tuple(round(v*1.6,6) for v in values)

def position(item):
    pt=item.mapToItem(root,QPointF(0,0))
    return round(pt.x(),6),round(pt.y(),6)

def geom(item):
    return (*position(item),round(item.width(),6),round(item.property("corner"),6))

def set_config(config):
    from dock_model import dock_entries
    assert root.setProperty("settings",config)
    assert root.setProperty("dockModel",dock_entries(config,[]))
    wait_ready()

def screen(name):
    assert root.setProperty("screenName",name)
    for label in items(root):
        if label.metaObject().indexOfProperty("shown") >= 0:
            assert label.property("opacity")==int(label.property("shown"))
    wait_ready()

def wait_until(predicate):
    deadline=time.monotonic()+8
    while not predicate() and time.monotonic()<deadline:
        QTest.qWait(10)
    assert predicate(), "deadline expired"

def wait_ready():
    QTest.qWait(1)
    wait_until(lambda: all(o.property("ready") for o in named("svgAsset")))

# All new geometry is in points. Preserve the full-set, compact, and
# unpinned ordering checks at the same actual QML layer.
def rectangle(item):
    return (*position(item),round(item.width(),6),round(item.height(),6))
def near(a,b):
    return math.isclose(a,b,abs_tol=1e-6)

assert root.width()==768 and root.height()==1024
for name,expected in {
    "weatherCard":(66,240,306,141),
    "calendarCard":(396,240,306,141),
    "homeCard":(66,405,635,141),
    "projectsCard":(66,570,635,306)
}.items():
    card=named(name)[0]
    assert rectangle(card)==expected,(name,rectangle(card))
    assert card.property("radius")==26
assert sorted(rectangle(o) for o in named("projectCard"))==sorted([
    (82,622,289.5,107),(395.5,622,289.5,107),(82,753,289.5,107),(395.5,753,289.5,107)])
assert named("homeClock")[0].property("logicalSize")==120
assert named("homeDate")[0].property("logicalSize")==22
for name in ("statusBellTarget","statusMailTarget","statusSoundTarget","statusBluetoothTarget","statusWifiTarget","statusBatteryTarget","settingsGear"):
    target=named(name)[0]
    assert target.width()>=44 and target.height()>=44,(name,rectangle(target))
assert named("settingsGear")[0].parentItem().height()==24

for n in (0,1,2,5):
    config=copy.deepcopy(full)
    config["dock"]["apps"]=config["dock"]["apps"][:n]
    set_config(config)
    menu=named("dockMenuTile")
    tiles=named("dockAppTile")
    assert len(menu)==1 and len(tiles)==n,(n,len(menu),len(tiles))
    width=105.6+89.6*n
    left=(768-width)/2
    expected=[(round(left+16+89.6*i,6),914.4,73.6,16.4864) for i in range(n+1)]
    actual=[geom(menu[0]),*sorted((geom(t) for t in tiles))]
    assert actual==expected,(n,actual,expected)
    panel=named("compactDockPanel")[0]
    assert panel.isVisible()
    assert rectangle(panel)==(round(left,6),898.4,round(width,6),105.6)
    assert near(panel.property("radius"),16.4864+16)
    assert near(panel.y()+panel.height(),1004)
    toggle=named("dockToggle")[0]
    assert toggle.width()>=44 and toggle.height()>=44
    assert near(toggle.y()+toggle.height(),996)
    divider=next(o for o in named("svgAsset") if o.property("artwork")=="dock-divider")
    assert not divider.isVisible()
    assert not any(o.isVisible() for o in named("runningDot"))

# Four pinned and one unpinned: preserve divider and single running dot.
set_config(full)
original=full["dock"]["apps"]
from dock_model import dock_entries
config=copy.deepcopy(full)
config["dock"]["apps"]=original[:4]
assert root.setProperty("settings",config)
assert root.setProperty("dockModel",dock_entries(config,[original[-1]["app_id"]]))
wait_ready()
assert [geom(named("dockMenuTile")[0]),*sorted(geom(t) for t in named("dockAppTile"))]==[
    (x,914.4,73.6,16.4864) for x in (120,209.6,299.2,388.8,478.4,574.4)]
divider=next(o for o in named("svgAsset") if o.property("artwork")=="dock-divider")
assert divider.isVisible() and position(divider)==(558.4,922.4)
assert named("compactDockPanel")[0].isVisible()
assert sum(o.isVisible() for o in named("runningDot"))==1
print("PASS Dock layout 0/1/2/5, full geometry with 4 pinned + 1 extra, concentric radius and lower 20pt inset")

screen("apps")
for config,n in ((example,2),(full,11)):
    set_config(config)
    tiles=sorted(named("appTile"),key=lambda t:(position(t)[1],position(t)[0]))
    labels=sorted(named("appLabel"),key=lambda t:(position(t.parentItem())[1],position(t.parentItem())[0]))
    assert len(tiles)==len(labels)==n,(len(tiles),len(labels),n)
    assert rectangle(named("searchField")[0])==(24,56,720,36)
    for i,(tile,label) in enumerate(zip(tiles,labels)):
        x=58+(i%5)*144
        y=120+(i//5)*130
        assert geom(tile)==(x,y,76,17.024),(i,geom(tile))
        p=label.parentItem().mapToItem(root,QPointF(label.property("anchorX"),label.property("baselineY")))
        assert (round(p.x(),6),round(p.y(),6))==(x+38,y+100)
        assert label.property("logicalSize")==12 and label.property("weight")==400
        assert label.property("rowHeight")==16
        assert label.property("tracking")==0 and label.property("centered")
        assert label.property("text")==config["apps"][i]["name"]
        assert label.property("color").name().upper()=="#F2F6F5"
        assert label.property("typeface")=="Liberation Sans"
print("PASS five-column Apps grid 2/11, caption metrics, search 36pt, side margins 24pt")

# No stretched original artwork or sub-11pt labels anywhere in the
# actual item tree. Check aspect ratio even for hidden delegates.
for asset in named("svgAsset"):
    box=ET.parse(HERE/"icons"/(asset.property("artwork")+".svg")).getroot().get("viewBox").split()
    assert math.isclose(asset.width()/asset.height(),float(box[2])/float(box[3]),rel_tol=1e-6),asset.property("artwork")
for item in items(root):
    if item.metaObject().indexOfProperty("logicalSize")>=0:
        assert item.property("logicalSize")>=11
        assert item.property("font").family()=="Liberation Sans"
        assert item.property("font").pixelSize()==round(item.property("logicalSize"))
        assert abs(item.property("font").letterSpacing()-item.property("tracking"))<=1/64
        assert near(item.property("lineHeight"),item.property("rowHeight"))

# Mouse taps exercise the same TapHandlers as touch. No program launcher
# or D-Bus service is connected: only the emitted app IDs are recorded.
set_config(example)
screen("home")
requests=[]
root.launchRequested.connect(requests.append)
def tap(x,y,*,native=False):
    if not native: x,y=points(x,y)
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(x),round(y)),10)
    QTest.qWait(80)

# No artificial separator: centers are 184, 240 and 296.
tap(238,593)
tap(298,593)
assert requests==["qterminal","pcmanfm-qt"],requests
tap(182,593)
assert root.property("screenName")=="apps"
tap(96,158,native=True)
tap(240,158,native=True)
assert requests==["qterminal","pcmanfm-qt","qterminal","pcmanfm-qt"],requests
tap(451,23)
assert root.property("screenName")=="settings"
tap(240,345)
assert root.property("screenName")=="apps"
tap(451,23)
assert root.property("screenName")=="settings"
QTest.keyClick(view,Qt.Key.Key_Escape)
assert root.property("screenName")=="apps"
tap(182,593)
assert root.property("screenName")=="home"
tap(451,23)
assert root.property("screenName")=="settings"
tap(240,345)
assert root.property("screenName")=="home"
assert len(requests)==4
print("PASS Dock/menu launch signals, gear and close restore previous screen")

# Three running apps: both pinned get dots, one extra gets focus-only.
extra=dict(full["apps"][0],name="Тестова",app_id="test-app")
config=copy.deepcopy(example)
config["apps"].append(extra)
assert root.setProperty("settings",config)
assert root.setProperty("dockModel",dock_entries(config,["qterminal","test-app","pcmanfm-qt"]))
wait_ready()
dots=[o for o in named("runningDot") if o.isVisible()]
assert len(dots)==3
assert len(named("dockAppTile"))==3
focus=[]
root.focusRequested.connect(focus.append)
tile=max(named("dockAppTile"),key=lambda t:position(t)[0])
x,y=position(tile)
tap(x+36.8,y+36.8,native=True)
assert focus==["test-app"] and len(requests)==4
set_config(example)
print("PASS running dots, separator, extra focus-only")

def check_rasters(tone):
    count=0
    for asset in named("svgAsset"):
        if not asset.property("themed"):
            continue
        night=asset.findChild(QObject,"nightRaster")
        day=asset.findChild(QObject,"dayRaster")
        assert not night.property("cache") and not day.property("cache")
        if not asset.isVisible():
            assert night.property("source").isEmpty() and day.property("source").isEmpty()
            continue
        active,inactive=(day,night) if tone=="day" else (night,day)
        assert not active.property("source").isEmpty(),asset.property("artwork")
        assert inactive.property("source").isEmpty(),asset.property("artwork")
        assert asset.property("ready"),asset.property("artwork")
        count+=1
    assert count>10,count

check_rasters("night")
assert len(named("backgroundLayer"))==1
# Screenshots decode synchronously; live preparation uses asynchronous decoding.
assert all(not o.property("asynchronous") for asset in named("svgAsset")
           for o in asset.findChildren(QObject) if o.objectName() in ("nightRaster","dayRaster"))
# Render a two-digit calendar date and verify it ends before the month.
root.setProperty("live",{**live,"today":{"day":"31","month":"Грудень","weekday":"Четвер"}})
wait_ready()
labels=[o for o in items(root) if o.property("text")=="31"]
assert len(labels)==1 and labels[0].property("logicalSize")==34
label=labels[0]
bounds=QFontMetricsF(label.property("font")).tightBoundingRect("31")
right=label.property("x")+bounds.right()*label.property("scale")
month=next(o for o in items(root) if o.property("text")=="Грудень")
assert right<month.property("x"),(right,month.property("x"))
image=view.grabWindow()
assert not image.isNull()
# Calendar ink must actually be rendered in the two-digit day region.
assert any(image.pixelColor(x,y).lightnessF()>.6 for x in range(412,478) for y in range(300,330))
root.setProperty("live",live)
assert not any(o.property("artwork")=="background" for o in named("svgAsset"))
assert len(named("nativeBackground"))==1
assert all(o.property("source").isEmpty() for item in named("appTile")
           for o in item.findChildren(QObject) if o.objectName() in ("nightRaster","dayRaster"))
outlines=[o for o in named("svgAsset") if o.property("artwork") in ("app-outline","dock-outline")]
assert outlines and all(o.findChild(QObject,"nightRaster").property("cache") for o in outlines)
root.setProperty("asyncAssets",True)
assert all(o.property("asynchronous") for asset in named("svgAsset") if asset.property("themed")
           for o in asset.findChildren(QObject) if o.objectName() in ("nightRaster","dayRaster"))
root.setProperty("live",{**live,"tone":"day"})
theme=next(o for o in root.findChildren(QObject) if o.metaObject().indexOfProperty("nightPalette")>=0)
def wait_blend(predicate):
    deadline=time.monotonic()+12
    while not predicate(theme.property("blend")) and time.monotonic()<deadline:
        QTest.qWait(10)
    assert predicate(theme.property("blend")),theme.property("blend")
assert theme.property("blend")==0 and theme.property("preparing")
assert len(named("backgroundLayer"))==2
changes=[]
readiness=[]
def switched():
    changes.append(theme.property("blend"))
    readiness.append(all(asset.property("ready") for asset in named("svgAsset") if asset.isVisible()))
theme.blendChanged.connect(switched)
wait_blend(lambda b: b==1)
wait_ready()
wait_until(lambda: not theme.property("preparing"))
assert theme.property("blend")==1
assert changes==[1],changes
assert len(named("backgroundLayer"))==1
check_rasters("day")
screen("apps")
check_rasters("day")
root.setProperty("live",live)
wait_blend(lambda b: b==0)
wait_ready()
assert theme.property("blend")==0
assert changes==[1,0],changes
assert readiness==[True,True],readiness
assert len(named("backgroundLayer"))==1
check_rasters("night")
screen("home")
check_rasters("night")
assert not warnings,warnings
view.close()
print("PASS only current-tone visible SVGs loaded at rest, both only during transition; no QML warnings")
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6") is not None,"Потрібний PySide6")
class LayoutTests(unittest.TestCase):
    def test_actual_layout_interaction_and_memory_model(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
                              env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                                   "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
                              capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=="__main__":
    unittest.main()
