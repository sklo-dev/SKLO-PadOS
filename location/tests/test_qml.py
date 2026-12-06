# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual software-rendered QML, synthetic location and CLI, no network."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import tempfile,time
from pathlib import Path
from PySide6.QtCore import QUrl,QPoint,QPointF,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import Controller
from backend import Cache
from mercator import accuracy
from unittest.mock import Mock
import sys
sys.path.insert(0,str(Path.cwd()/"tests"))
from test_location import png
app=QGuiApplication([])
app.setDesktopFileName("sklo-location")
from PySide6.QtCore import QObject
from PySide6.QtQuick import QQuickItem
import urllib.error
assert Controller.emit is QObject.emit, "Controller must not override QObject.emit"
fail=[True]
location=[(-12.345678,123.456789,25)]
def locator():
    if fail[0]:
        raise urllib.error.URLError("private -12.345678")
    return location[0]
calls=[]
def service(op,values):
    calls.append((op,values))
    return (False,"ERR location") if op=="show" else (True,"OK")
def network(*args):raise AssertionError("network forbidden")
tile_data=png()
with tempfile.TemporaryDirectory() as tmp:
    c=Controller(Cache(Path(tmp)/"sklo-location/tiles"),offline=False,
                 service=service,locator=locator,
                 fetcher=lambda *args:tile_data)
    view=QQuickView()
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.resize(768,1024)
    view.engine().addImageProvider("tiles",c.images)
    view.setInitialProperties({"controller":c})
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(Path.cwd()/"qml/Main.qml")))
    assert view.status()==QQuickView.Ready,view.errors()
    view.show()
    def until(pred):
        deadline=time.monotonic()+6
        while not pred() and time.monotonic()<deadline:QTest.qWait(10)
        assert pred(),"deadline"
    def click(label):
        buttons=[i for i in view.rootObject().findChildren(QQuickItem) if i.property("label")==label and i.isVisible()]
        assert len(buttons)==1,(label,len(buttons))
        button=buttons[0]
        point=button.mapToScene(QPointF(button.width()/2,button.height()/2)).toPoint()
        QTest.mouseClick(view,Qt.LeftButton,Qt.NoModifier,point)
    try:
        until(lambda:not c.busy and view.isExposed())
        assert c.z==5 and not c.selected
        c.save()
        assert len(calls)==1
        # Network failure: message, no crash, nothing selected or saved.
        click("Визначити")
        until(lambda:not c.busy)
        assert not c.selected and not c.saved and "Не вдалося" in c.status
        assert "12.34" not in c.status and "URLError" not in c.status
        assert c.z==5 and len(calls)==1
        fail[0]=False
        click("Визначити")
        until(lambda:not c.busy and c.selected)
        assert c.z==13 and c.lat==-12.345678 and len(calls)==1
        until(lambda:bool(c.sources) and not c.loading)
        until(lambda:not c.timer.isActive())
        old=(c.lat,c.lon)
        # Panel background captures drags, away from buttons.
        QTest.mousePress(view,Qt.LeftButton,Qt.NoModifier,QPoint(300,805))
        QTest.mouseMove(view,QPoint(400,820),30)
        QTest.mouseRelease(view,Qt.LeftButton,Qt.NoModifier,QPoint(400,820))
        assert (c.lat,c.lon)==old
        statuses=[i for i in view.rootObject().findChildren(QQuickItem) if i.property("maximumLineCount")==2]
        assert len(statuses)==1 and statuses[0].property("clip")
        c.status="Довгий стан "*100
        c.notify_changed()
        QTest.qWait(20)
        assert statuses[0].property("truncated")
        resets=[]
        c.model.modelReset.connect(lambda:resets.append(1))
        decodes=c.images.decodes
        for _ in range(20):c.pan(.01,.01)
        assert not resets and c.images.decodes==decodes
        assert len(c.images.images)<=c.model.rowCount()
        assert not c.timer.isActive()
        # A pan crosses the tile boundary and leaves a new strip without images.
        # Determine cancels that pending reload. Both GeoJS outcomes must restore it.
        c.cache.load_tile=Mock(wraps=c.cache.load_tile)
        for geo_failed in (True,False):
            old_keys=set(c.visible)
            c.pan(256,0)
            new_keys=set(c.visible)
            missing=new_keys-old_keys
            assert missing and old_keys & new_keys and c.debounce.isActive()
            assert new_keys-set(c.sources)==missing
            fail[0]=geo_failed
            location[0]=(c.lat,c.lon,25)
            if not geo_failed:
                c.cache.retry_after=time.monotonic()+60
                c.cache.failures=3
            c.cache.load_tile.reset_mock()
            c.tile_error=True
            click("Визначити")
            assert c.busy and not c.debounce.isActive()
            until(lambda:not c.busy and set(c.sources)==new_keys and not c.loading)
            assert set(c.visible)==new_keys
            assert not c.tile_error
            assert {call.args[0] for call in c.cache.load_tile.call_args_list}==missing
            assert ("Не вдалося" in c.status)==geo_failed
            if not geo_failed:
                assert c.cache.retry_after==0 and c.cache.failures==0
        old=(c.lat,c.lon)
        # Actual pointer drag via Qt, not only direct backend invocation.
        QTest.mousePress(view,Qt.LeftButton,Qt.NoModifier,QPoint(300,300))
        QTest.mouseMove(view,QPoint(350,350),30)
        QTest.mouseMove(view,QPoint(400,370),30)
        QTest.mouseRelease(view,Qt.LeftButton,Qt.NoModifier,QPoint(400,370))
        until(lambda:(c.lat,c.lon)!=old)
        click("+")
        assert c.z==14
        click("−")
        assert c.z==13
        for _ in range(10):click("−")
        assert c.z==10
        for _ in range(10):click("+")
        assert c.z==18
        click("Зберегти")
        until(lambda:not c.busy and c.saved)
        assert calls[-1]==("set",(c.lat,c.lon,accuracy(c.lat,c.z)))
        assert "Місце збережено" in c.status
        click("Забути місце")
        assert c.confirm
        click("Скасувати")
        assert not c.confirm and c.saved and len(calls)==2
        click("Забути місце")
        click("Забути")
        until(lambda:not c.busy and not c.saved)
        assert calls[-1]==("clear",())
        assert c.z==5 and not c.selected
        assert not warnings,warnings
        assert "© OpenStreetMap contributors" in (Path.cwd()/"qml/Main.qml").read_text()
        root=view.rootObject()
        labels=[i for i in root.findChildren(QQuickItem)
                if i.property("text")=="© OpenStreetMap contributors"]
        assert len(labels)==1,labels
        label=labels[0]
        top_left=label.mapToItem(root,0,0)
        assert label.isVisible() and label.opacity()>0
        assert 0<=top_left.x() and top_left.x()+label.width()<=root.width()
        assert 0<=top_left.y() and top_left.y()+label.height()<=root.height()
        assert app.desktopFileName()=="sklo-location"
    finally:
        c.close()
        view.close()
    # Restore a saved approximate location and display an expired tile offline.
    cache=Cache(Path(tmp)/"restore/tiles")
    from mercator import tiles
    key=tiles(50.45,30.52,13,768,1024)[0]["key"]
    path=cache.put(key,png())
    import os
    os.utime(path,(1,1))
    restores=[]
    def restored(op,values):
        restores.append((op,values))
        return (True,(50.45,30.52)) if op=="show" else (False,"ERR peer")
    c=Controller(cache,offline=True,service=restored,fetcher=network)
    view=QQuickView()
    view.resize(768,1024)
    view.engine().addImageProvider("tiles",c.images)
    view.setInitialProperties({"controller":c})
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(Path.cwd()/"qml/Main.qml")))
    view.show()
    try:
        until(lambda:not c.busy and bool(c.sources))
        assert c.saved and c.selected and c.z==13
        assert c.lat==50.45 and c.lon==30.52
        assert c.sources[key].startswith("image://tiles/")
        from PySide6.QtQuick import QQuickItem
        def visual_items(item):
            yield item
            for child in item.childItems():
                yield from visual_items(child)
        from PySide6.QtQml import QQmlExpression
        until(lambda:any(i.property("source")==QUrl(c.sources[key])
                         and QQmlExpression(view.engine().rootContext(),i,"status === 1").evaluate()[0]
                         for i in visual_items(view.rootObject())))
        c.determine()
        assert c.status=="Мережу вимкнено" and not c.busy
        c.save()
        until(lambda:not c.busy)
        assert c.status=="ERR peer" and c.saved
        c.clearChoice(True)  # No confirmation outstanding: never clear.
        assert [op for op,_ in restores]==["show","set"]
        c.askClear()
        c.clearChoice(True)
        until(lambda:not c.busy)
        assert c.saved and c.status=="ERR peer"
        assert not warnings,warnings
    finally:
        c.close()
        view.close()
print("PASS QML interaction and no warnings")
'''
class QmlTests(unittest.TestCase):
    def test_real_qml_and_controller(self):
        r=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=ROOT,
                         env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                              "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
                         capture_output=True,text=True,timeout=40)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        # Coordinates must never reach stdout/stderr (no logging of the place).
        output=r.stdout+r.stderr
        for secret in ("12.3456","123.4567","-12.34"):
            self.assertNotIn(secret,output)
        self.assertIn("PASS",r.stdout)

LIFECYCLE=r'''
import sys,tempfile,threading,time
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QPointF,Qt,QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickItem
from PySide6.QtTest import QTest
from shiboken6 import isValid
import main
from backend import Cache,GEO

mode=sys.argv.pop()
closing=main.Controller.close
started=set()
lock=threading.Lock()
stall=threading.Event()
calls=[]
destroyed=[]
observed={}
class Opener:
    def open(self,request,*,timeout):
        assert mode in ("geo","tiles"),"network forbidden"
        with lock:
            started.add(request.full_url)
        stall.wait()
def service(op,values,*,cancel):
    calls.append(op)
    return True,(50.45,30.52)
def make_app(*args):
    app=QGuiApplication(*args)
    timer=observed["timer"]=QTimer(app)
    timer.setInterval(10)
    timer.timeout.connect(step)
    timer.start()
    return app
def make_controller(*args,**kwargs):
    controller=Controller(*args,**kwargs)
    observed["controller"]=controller
    observed["model"]=controller.model
    controller.destroyed.connect(lambda:record_destruction("controller"))
    controller.model.destroyed.connect(lambda:record_destruction("model"))
    return controller
def record_destruction(name):
    destroyed.append((name,QGuiApplication.instance() is not None))
def check_close(controller):
    windows=QGuiApplication.topLevelWindows()
    assert windows and not any(view.isVisible() for view in windows)
    before=time.monotonic()
    closing(controller)
    assert time.monotonic()-before<=2
    assert controller.closed and not controller.timer.isActive() and not controller.debounce.isActive()
    assert not controller.queue.pending and all(f.done() for f in controller.queue.active)
    assert not controller.images.decodes
def step():
    c=observed["controller"]
    view,=QGuiApplication.topLevelWindows()
    if not view.isExposed() or not c.saved:
        return
    if mode=="offline" and not prune_started.is_set():
        return
    if mode=="geo" and not c.busy:
        c.determine()
    with lock:
        if mode=="geo" and GEO not in started or mode=="tiles" and len(started)<2:
            return
    observed["view"]=view
    view.destroyed.connect(lambda:record_destruction("view"))
    if mode=="offline":
        assert calls==["show"] and c.lat==50.45
        prune_allowed.set()
        QGuiApplication.quit()
        observed["timer"].stop()
        return
    if mode=="tiles":
        assert c.queue.pending
        c.determine()
        assert c.busy and [key for _,key,_ in c.queue.pending]==["geo"]
    buttons=[i for i in view.rootObject().findChildren(QQuickItem) if i.property("label")=="Закрити"]
    button,=buttons
    assert button.isEnabled()
    point=button.mapToScene(QPointF(button.width()/2,button.height()/2)).toPoint()
    QTest.mouseClick(view,Qt.LeftButton,Qt.NoModifier,point)
    observed["timer"].stop()
    assert not view.isVisible()

Controller=main.Controller
prune_started=threading.Event()
prune_allowed=threading.Event()
with tempfile.TemporaryDirectory() as tmp:
    cache=Cache(Path(tmp)/"sklo-location/tiles")
    prune=cache.prune
    if mode=="offline":
        sys.argv.append("--offline")
        def held_prune():
            assert calls==["show"]
            prune_started.set()
            assert prune_allowed.wait(3)
            return prune()
        cache.prune=held_prune
    with patch.object(main,"Cache",return_value=cache), patch.object(main,"cli",service), \
            patch.object(main,"QGuiApplication",make_app), patch.object(main,"Controller",make_controller), \
            patch.object(Controller,"close",check_close), \
            patch("backend.urllib.request.build_opener",return_value=Opener()):
        assert main.main()==0
    assert not list(cache.root.rglob("*.png"))
    assert all(not isValid(observed[name]) for name in ("view","controller","model"))
    assert destroyed==[("view",True),("controller",True),("model",True)],destroyed
print("PASS",mode)
'''

WRITE_TILES=r'''
import sys,tempfile,threading,time
from pathlib import Path
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from backend import Cache
from main import Controller
sys.path.insert(0,str(Path.cwd()/"tests"))
from test_location import png

op,ok=sys.argv[1:]
ok=ok=="True"
release=threading.Event()
tile_data=png()

def service(operation,values):
    if operation=="show":
        return True,(50.45,30.52)
    assert operation==op
    assert release.wait(5)
    return ok,"OK" if ok else "ERR peer"

def until(predicate):
    deadline=time.monotonic()+3
    while not predicate() and time.monotonic()<deadline:
        QTest.qWait(10)
    assert predicate()

app=QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    cache=Cache(Path(tmp)/"sklo-location/tiles")
    cache.load_tile=lambda *args:tile_data
    c=Controller(cache,offline=True,service=service)
    try:
        until(lambda:c.saved and c.visible.keys()==c.sources.keys() and not c.loading)
        c.pan(256,0)
        assert c.visible.keys()-c.sources.keys() and c.debounce.isActive()
        if op=="set":
            c.save()
        else:
            c.askClear()
            c.clearChoice(True)
        assert c.busy
        until(lambda:not c.debounce.isActive())
        assert c.busy and c.visible.keys()-c.sources.keys()
        assert not c.queue.pending and not c.queue.active
        release.set()
        until(lambda:not c.busy and c.visible.keys()==c.sources.keys() and not c.loading)
        assert c.saved==(op=="set" or not ok)
        assert ("ERR peer" in c.status)==(not ok)
    finally:
        release.set()
        c.close()
'''


class LifecycleTests(unittest.TestCase):
    def run_offscreen(self,script,*args):
        return subprocess.run([sys.executable,"-B","-c",script,*args],cwd=ROOT,
                              env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                                   "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
                              capture_output=True,text=True,timeout=8)

    def test_real_main_offline_timer_and_destruction_order(self):
        r=self.run_offscreen(LIFECYCLE,"offline")
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(r.stdout.strip(),"PASS offline")
        self.assertEqual(r.stderr,"")

    def test_close_click_during_blocked_fetch(self):
        for mode in ("geo","tiles"):
            with self.subTest(mode=mode):
                r=self.run_offscreen(LIFECYCLE,mode)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertEqual(r.stdout.strip(),f"PASS {mode}")
                self.assertEqual(r.stderr,"")

    def test_tiles_resume_after_set_and_clear(self):
        for op in ("set","clear"):
            for ok in (True,False):
                with self.subTest(op=op,ok=ok):
                    r=self.run_offscreen(WRITE_TILES,op,str(ok))
                    self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                    self.assertEqual(r.stderr,"")

    def test_main_reports_qml_load_errors(self):
        r=self.run_offscreen("""
import sys,tempfile
from pathlib import Path
from unittest.mock import patch
import main
from backend import Cache
with tempfile.TemporaryDirectory() as tmp:
    main.HERE=Path(tmp)
    with patch.object(main,"Cache",return_value=Cache(main.HERE/"sklo-location/tiles")), \
            patch.object(main,"cli",return_value=(False,"ERR location")):
        sys.exit(main.main())
""","--offline")
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        self.assertIn("Main.qml",r.stderr)
        self.assertIn("No such file",r.stderr)
