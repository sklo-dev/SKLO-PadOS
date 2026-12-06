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
from PySide6.QtCore import QUrl,QPoint,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import Controller
from backend import Cache
from mercator import accuracy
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
def locator():
    if fail[0]:
        raise urllib.error.URLError("private -12.345678")
    return (-12.345678,123.456789,25)
calls=[]
def service(op,values):
    calls.append((op,values))
    return (False,"ERR location") if op=="show" else (True,"OK")
def network(*args):raise AssertionError("network forbidden")
with tempfile.TemporaryDirectory() as tmp:
    c=Controller(Cache(Path(tmp)/"sklo-location/tiles"),offline=True,
                 service=service,locator=locator,
                 fetcher=network,fixture=True)
    view=QQuickView()
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.resize(768,1024)
    view.setInitialProperties({"controller":c})
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(Path.cwd()/"qml/Main.qml")))
    assert view.status()==QQuickView.Ready,view.errors()
    view.show()
    def until(pred):
        deadline=time.monotonic()+3
        while not pred() and time.monotonic()<deadline:QTest.qWait(10)
        assert pred(),"deadline"
    try:
        until(lambda:not c.busy and view.isExposed())
        assert c.z==5 and not c.selected
        c.save()
        assert len(calls)==1
        # Network failure: message, no crash, nothing selected or saved.
        c.determine()
        until(lambda:not c.busy)
        assert not c.selected and not c.saved and "Не вдалося" in c.status
        assert "12.34" not in c.status and "URLError" not in c.status
        assert c.z==5 and len(calls)==1
        fail[0]=False
        c.determine()
        until(lambda:not c.busy and c.selected)
        assert c.z==13 and c.lat==-12.345678 and len(calls)==1
        old=(c.lat,c.lon)
        # Actual pointer drag via Qt, not only direct backend invocation.
        QTest.mousePress(view,Qt.LeftButton,Qt.NoModifier,QPoint(300,300))
        QTest.mouseMove(view,QPoint(350,350),30)
        QTest.mouseMove(view,QPoint(400,370),30)
        QTest.mouseRelease(view,Qt.LeftButton,Qt.NoModifier,QPoint(400,370))
        until(lambda:(c.lat,c.lon)!=old)
        c.zoomBy(1)
        assert c.z==14
        for _ in range(10):c.zoomBy(-1)
        assert c.z==10
        for _ in range(10):c.zoomBy(1)
        assert c.z==18
        c.save()
        until(lambda:not c.busy and c.saved)
        assert calls[-1]==("set",(c.lat,c.lon,accuracy(c.lat,c.z)))
        assert "Місце збережено" in c.status
        c.askClear()
        assert c.confirm
        c.clearChoice(False)
        assert not c.confirm and c.saved and len(calls)==2
        c.askClear()
        c.clearChoice(True)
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
    view.setInitialProperties({"controller":c})
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(Path.cwd()/"qml/Main.qml")))
    view.show()
    try:
        until(lambda:not c.busy and bool(c.sources))
        assert c.saved and c.selected and c.z==13
        assert c.lat==50.45 and c.lon==30.52
        assert c.sources[key]==QUrl.fromLocalFile(str(path)).toString()
        from PySide6.QtQuick import QQuickItem
        def visual_items(item):
            yield item
            for child in item.childItems():
                yield from visual_items(child)
        from PySide6.QtQml import QQmlExpression
        until(lambda:any(i.property("source")==QUrl.fromLocalFile(str(path))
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
                         capture_output=True,text=True,timeout=20)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        # Coordinates must never reach stdout/stderr (no logging of the place).
        output=r.stdout+r.stderr
        for secret in ("12.3456","123.4567","-12.34"):
            self.assertNotIn(secret,output)
        self.assertIn("PASS",r.stdout)
