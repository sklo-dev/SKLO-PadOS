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
from PySide6.QtCore import QPointF,QPoint,QRectF,QUrl,QObject,Qt
from PySide6.QtGui import QGuiApplication,QFontMetricsF,QImage,QPainter,QTextLayout
from PySide6.QtQuick import QQuickView
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtTest import QTest
from main import HERE,load_config

app=QGuiApplication([])
view=QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
full=load_config(HERE/"tests/full-tiles.json")
example=load_config(HERE/"tests/legacy-shell.json")
live={"clock":"12:34","date":"Субота, 5 грудня","today":{"day":"5","month":"Грудень","weekday":"Субота"},"tone":"night",
      "battery":{"state":"battery","percent":84,"severity":"normal"},
      "wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":11}
view.setInitialProperties({"settings":full,"live":live,"screenName":"home","asyncAssets":False})
warnings=[]
view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
root=view.rootObject()
assert root.findChild(QObject,"backgroundLayer") is None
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
    wait_until(lambda: named("appsPanel")[0].property("searchOpacity")==(1 if name=="apps" else 0)
               and named("homeClock")[0].isVisible()==(name=="home")
               and named("statusClock")[0].isVisible()==(name!="home"))
    wait_ready()

def wait_until(predicate,seconds=8):
    deadline=time.monotonic()+seconds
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
for name in ("weatherCard","calendarCard","homeCard","projectsCard","projectCard",
             "statusBellTarget","statusMailTarget"):
    assert not named(name),name
assert named("homeClock")[0].property("logicalSize")==76
date=named("homeDate")[0]
for prop,expected in (("text",live["date"]),("anchorX",384),("baselineY",152),
                      ("logicalSize",17),("rowHeight",22),("centered",True)):
    assert date.property(prop)==expected,prop
target=named("statusGestureTarget")[0]
assert target.width()==768 and target.height()==30
assert not named("settingsGear")
def check_status_row():
    row=named("statusSymbols")[0]
    groups=[named(n)[0] for n in ("statusSoundTarget","statusBluetoothTarget","statusWifiTarget","statusBatteryTarget")
            if named(n)[0].isVisible()]
    assert groups and abs(position(groups[-1])[0]+groups[-1].width()-744)<.01
    for a,b in zip(groups,groups[1:]):
        assert abs(position(b)[0]-position(a)[0]-a.width()-8)<.01
    assert row.width() <= 240
    assert position(row)[0]>=480
    for item in groups:
        assert near(position(item)[1]+item.height()/2,15)
check_status_row()
frame=named("batteryFrame")[0]
assert near(frame.y()+frame.height()/2,15) and frame.width()==30
small,large=named("statusClock")[0],named("homeClock")[0]
assert not small.isVisible() and large.isVisible()
assert near(small.property("anchorX"),384) and near(large.property("anchorX"),384)
clocks=(small,large)
def baseline(item):
    return item.mapToItem(root,QPointF(0,item.property("baselineOffset"))).y()

reference_baselines=[baseline(item) for item in clocks]
tops={}
for value in ("11:11","00:00","12:34","20:08",""):
    assert root.setProperty("live",{**live,"clock":value})
    for item,expected_baseline in zip(clocks,reference_baselines):
        assert item.property("text")==value
        assert abs(baseline(item)-expected_baseline)<0.0001,(value,item.objectName(),baseline(item))
    if not value:
        continue
    tops[value]=[]
    for item in clocks:
        assert near(position(item)[0]+item.width()/2,384)
        assert not item.property("truncated")
        ink=QFontMetricsF(item.property("font")).tightBoundingRect(item.property("text"))
        ink.translate(0,item.property("baselineOffset"))
        placed_ink=item.mapRectToItem(root,ink)
        tops[value].append(placed_ink.top())
        assert placed_ink.bottom()<125,(value,placed_ink.bottom())  # date line starts at 135
# 101: the small clock stays in the strip, the large one hangs below it.
assert abs(tops["00:00"][1]-62)<=1 and tops["00:00"][0]<16,tops
# Other times: baselines are fixed (checked above); only natural glyph
# overshoot differs, never more than 1.5 pt, so the clock does not jump.
for column in zip(*tops.values()):
    assert max(column)-min(column)<=1.5,tops
print("PASS fixed clock baselines",reference_baselines,"and ink tops",tops)

# Shape every HH:MM with the label font. Glyph positions include tracking
# and kerning, and individual bounds include ink past the final advance.
font=large.property("font")
clock_spans={}
for hour in range(24):
    for minute in range(60):
        value=f"{hour:02d}:{minute:02d}"
        assert root.setProperty("live",{**live,"clock":value})
        layout=QTextLayout(large.property("text"),font)
        layout.beginLayout()
        line=layout.createLine()
        layout.endLayout()
        text_left=position(large)[0]+(large.width()-line.naturalTextWidth())/2
        glyph_bounds=[]
        for run in line.glyphRuns():
            raw_font=run.rawFont()
            for glyph,point in zip(run.glyphIndexes(),run.positions()):
                glyph_bounds.append(raw_font.boundingRect(glyph).translated(text_left+point.x(),0))
        left=min(rect.left() for rect in glyph_bounds)
        right=max(rect.right() for rect in glyph_bounds)
        assert 112<=left<=right<=656,(value,left,right)
        clock_spans[value]=(left,right)
widest=max(clock_spans,key=lambda value:clock_spans[value][1]-clock_spans[value][0])
print("PASS large clock stays inside the screen for all 1440 times; widest",widest,clock_spans[widest],
      "extreme edges",min(left for left,right in clock_spans.values()),
      max(right for left,right in clock_spans.values()))
assert root.setProperty("live",live)
apps=named("appsPanel")[0]
clock_transform=named("clockTransform")[0]
assert root.setProperty("screenName","apps")
wait_until(lambda:0<apps.property("searchOpacity")<1 and 0<clock_transform.scale()<1,1)
assert apps.opacity()==1 and apps.scale()==1
assert all(tile.isVisible() for tile in named("appTile"))
assert large.isVisible() and not small.isVisible()
screen("apps")
assert small.isVisible() and not large.isVisible()
small_scale=clock_transform.scale()
assert root.setProperty("screenName","home")
wait_until(lambda:0<apps.property("searchOpacity")<1 and small_scale<clock_transform.scale()<1,1)
assert all(not tile.isVisible() for tile in named("appTile"))
assert not apps.isEnabled() and large.isVisible() and not small.isVisible()
screen("home")
screen("apps")
screen("settings")
assert small.isVisible() and not large.isVisible()
assert apps.property("searchOpacity")==0
screen("home")
assert not small.isVisible() and large.isVisible()

# Measure alpha against each SVG's actual placement, including transparent
# viewBox padding and strokes. Allow the canvas to extend above the screen.
def svg_ink_y(asset, suffix):
    width,height=asset.width(),asset.height()
    y=asset.mapToItem(status_bar,QPointF()).y()
    samples=8
    image=QImage(math.ceil(width*samples),40*samples,QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    renderer=QSvgRenderer(str(HERE/"icons"/(asset.property("artwork")+suffix+".svg")))
    assert renderer.isValid(),asset.property("artwork")
    painter=QPainter(image)
    renderer.render(painter,QRectF(0,(y+8)*samples,width*samples,height*samples))
    painter.end()
    rows=[row for row in range(image.height())
          if any(image.pixelColor(col,row).alpha() for col in range(image.width()))]
    return rows[0]/samples-8,(rows[-1]+1)/samples-8

status_bar=named("statusGestureTarget")[0].parentItem()
def check_status_ink(only=None):
    assets={}
    for asset in items(status_bar):
        artwork=asset.property("artwork")
        if (isinstance(artwork,str) and artwork.startswith("status-") and asset.property("rasterSize")
                and (only is None or artwork == only)):
            assets[artwork]=asset
    for name,asset in assets.items():
        for suffix in ("","-day"):
            top,bottom=svg_ink_y(asset,suffix)
            assert 3<=top<bottom<=27,(name,suffix,top,bottom)
    return assets.keys()

assert {"status-muted","status-sound","status-sound-low","status-sound-medium","status-bt","status-bt-off",
        "status-wifi-dot","status-wifi-1","status-wifi-2","status-wifi-3","status-wifi-off",
        "status-bolt"}<=check_status_ink()
for kind in ("earbuds","headset","headphones","neckband","speaker","keyboard","mouse","phone","other"):
    root.setProperty("live",{**live,"bluetoothDevices":[dict(kind=kind,percent=100)]})
    assert check_status_ink("status-device-"+kind)
root.setProperty("live",{**live,"battery":dict(state="plug",percent=100,severity="normal")})
assert check_status_ink("status-plug")
root.setProperty("live",live)
print("PASS status SVG ink in day/night within y=3–27 pt")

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

# The full Dock includes the catalog plus eight app tiles, with no overflow.
config=copy.deepcopy(full)
pins={a["app_id"] for a in config["dock"]["apps"]}
extra=[a["app_id"] for a in config["apps"] if a["app_id"] not in pins][:3]
assert len(extra)==3
assert root.setProperty("settings",config)
assert root.setProperty("dockModel",dock_entries(config,extra))
wait_ready()
tiles=named("dockAppTile")
assert len(tiles)==8
panel=named("compactDockPanel")[0]
assert panel.x()>=16-.001 and panel.x()+panel.width()<=752+.001
assert all(t.width()>=44 for t in tiles)
assert sum(o.isVisible() for o in named("runningDot"))==3
assert next(o for o in named("svgAsset") if o.property("artwork")=="dock-divider").isVisible()
print("PASS Dock 5+3")

screen("apps")
empty_apps=copy.deepcopy(full)
empty_apps["apps"]=[]
twelve_apps=copy.deepcopy(full)
twelve_apps["apps"]=twelve_apps["apps"][:-1]
twelve_apps["apps"].extend(dict(full["apps"][0],name=f"Програма {i}",app_id=f"extra-{i}") for i in range(2))
legacy_middle=copy.deepcopy(twelve_apps)
legacy_middle["apps"].insert(5,dict(full["apps"][-1],name=" налаштування ",app_id="legacy-settings"))
for config,external_apps in ((example,example["apps"]),(full,full["apps"][:-1]),
                             (empty_apps,[]),(twelve_apps,twelve_apps["apps"]),
                             (legacy_middle,twelve_apps["apps"])):
    expected_names=[app["name"] for app in external_apps]+["Налаштування"]
    n=len(expected_names)
    set_config(config)
    tiles=sorted(named("appTile"),key=lambda t:(position(t)[1],position(t)[0]))
    labels=sorted(named("appLabel"),key=lambda t:(position(t.parentItem())[1],position(t.parentItem())[0]))
    assert len(tiles)==len(labels)==n,(len(tiles),len(labels),n)
    assert rectangle(named("searchField")[0])==(24,52,720,48)
    for i,(tile,label) in enumerate(zip(tiles,labels)):
        x=75+(i%4)*184
        y=136+(i//4)*138
        assert geom(tile)==(x,y,66,16.5),(i,geom(tile))
        p=label.parentItem().mapToItem(root,QPointF(label.property("anchorX"),label.property("baselineY")))
        assert (round(p.x(),6),round(p.y(),6))==(x+33,y+89)
        assert label.property("logicalSize")==14 and label.property("weight")==500
        assert label.property("rowHeight")==18
        assert label.property("tracking")==0 and label.property("centered")
        assert label.property("text")==expected_names[i],(i,label.property("text"))
        assert not label.property("truncated")
        assert label.property("color").name().upper()=="#EAF4F2"
        assert label.property("typeface")==named("statusClock")[0].property("typeface")
print("PASS four-column Apps grid 1/3/11/13, normalized legacy tile in the middle, settings last")

long_config=copy.deepcopy(full)
long_text="Перевірка довгого українського підпису для віджета й програми " * 2
expected_labels={}

def long_label(data,key,prefix,left,right):
    text=prefix+" "+long_text.strip()
    data[key]=text
    expected_labels[text]=(left,right)

long_label(long_config["apps"][0],"name","Програма",26,190)
long_label(long_config,"search","Пошук",62,699)
set_config(long_config)
checked=set()
for page in ("apps","home"):
    screen(page)
    for label in items(root):
        label_text=label.property("text")
        if not label.isVisible() or label_text not in expected_labels:
            continue
        left,right=expected_labels[label_text]
        x,_=position(label)
        assert label.property("truncated"),(label_text,label.width(),label.property("implicitWidth"))
        assert near(x,left) and near(x+label.width(),right),(label_text,x,label.width(),left,right)
        assert 0<label.property("contentWidth")<=label.width(),label_text
        checked.add(label_text)
assert checked==expected_labels.keys(),expected_labels.keys()-checked
clock=named("homeClock")[0]
assert not clock.property("truncated") and near(clock.width(),clock.property("implicitWidth"))
print(f"PASS {len(checked)} long Ukrainian labels elide within grid/search bounds; uncapped clock keeps natural width")

# No stretched original artwork or sub-11pt labels anywhere in the
# actual item tree. Check aspect ratio even for hidden delegates.
for asset in named("svgAsset"):
    box=ET.parse(HERE/"icons"/(asset.property("artwork")+".svg")).getroot().get("viewBox").split()
    assert math.isclose(asset.width()/asset.height(),float(box[2])/float(box[3]),rel_tol=1e-6),asset.property("artwork")
for item in items(root):
    if item.metaObject().indexOfProperty("logicalSize")>=0:
        assert item.property("logicalSize")>=11
        assert item.property("font").family() in ("Liberation Sans",named("statusClock")[0].property("typeface"))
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
tap(108,169,native=True)
tap(292,169,native=True)
assert requests==["qterminal","pcmanfm-qt","qterminal","pcmanfm-qt"],requests
tap(451,10)
assert root.property("screenName")=="apps" and root.property("shadeOpen")
root.setProperty("shadeOpen",False)
tap(476,169,native=True)
assert root.property("screenName")=="settings"
close=named("settingsClose")[0]
cx,cy=position(close)
assert close.width()>=44 and close.height()>=44
tap(cx+close.width()/2,cy+close.height()/2,native=True)
assert root.property("screenName")=="apps"
tap(476,169,native=True)
assert root.property("screenName")=="settings"
QTest.keyClick(view,Qt.Key.Key_Escape)
assert root.property("screenName")=="apps"
# The legacy settings entry is replaced and remains last, not an external launch.
set_config(full)
tap(476,445,native=True)
assert root.property("screenName")=="settings"
close=named("settingsClose")[0]
cx,cy=position(close)
assert close.width()>=44 and close.height()>=44
tap(cx+close.width()/2,cy+close.height()/2,native=True)
assert root.property("screenName")=="apps"
set_config(example)
tap(182,593)
assert root.property("screenName")=="home"
tap(451,10)
assert root.property("screenName")=="home" and root.property("shadeOpen")
root.setProperty("shadeOpen",False)
assert len(requests)==4
print("PASS Dock/menu launch signals, built-in settings, no old gear target, close restores apps")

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
    active_names=[]
    for asset in items(root):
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
        active_names.append(asset.property("artwork"))
    # 101: the battery capsule is native QML, no themed artwork of its own.
    expected={"status-sound","status-bt","status-wifi-dot","status-wifi-1","status-wifi-2","status-wifi-3"}
    actual=set(active_names)
    assert expected<=actual,(expected-actual,actual)

check_rasters("night")
background=next(o for o in named("svgAsset") if o.property("artwork")=="background")
assert not named("backgroundLayer")
assert all(not named(name)[0].property("active") for name in ("nightBackgroundLoader","dayBackgroundLoader"))
assert (background.property("rasterSize").width(),background.property("rasterSize").height())==(768,1024)
# Screenshots decode synchronously; live preparation uses asynchronous decoding.
assert all(not o.property("asynchronous") for asset in named("svgAsset")
           for o in asset.findChildren(QObject) if o.objectName() in ("nightRaster","dayRaster"))
# Empty desktop is not a hidden set of former widget delegates.
assert not any(named(n) for n in ("weatherCard","calendarCard","homeCard","projectsCard","projectCard"))
image=view.grabWindow()
assert not image.isNull()
assert background.property("ready")
assert len(named("nativeBackground"))==1
assert all(o.property("source").isEmpty() for item in named("appTile")
           for o in item.findChildren(QObject) if o.objectName() in ("nightRaster","dayRaster"))
outlines=[o for o in named("svgAsset") if o.property("artwork") in ("app-outline","dock-outline")]
assert outlines and all(o.findChild(QObject,"nightRaster").property("cache") for o in outlines)
glyphs=[o for o in named("svgAsset") if o.property("cacheSmall")]
assert glyphs and all(o.findChild(QObject,"nightRaster").property("cache") for o in glyphs)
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
assert all(not child.property("source").isEmpty() for child in background.childItems())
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
assert background.childItems()[0].property("source").isEmpty()
check_rasters("day")
screen("apps")
check_rasters("day")
root.setProperty("live",live)
wait_blend(lambda b: b==0)
wait_ready()
assert theme.property("blend")==0
assert changes==[1,0],changes
assert readiness==[True,True],readiness
assert background.childItems()[1].property("source").isEmpty()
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
