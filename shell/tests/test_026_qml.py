# SPDX-License-Identifier: GPL-2.0-or-later
"""026 QML navigation, actual context menu and confirmation on an isolated home."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from pathlib import Path
import tempfile,time
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from app_manager import AppManager
from builtin_programs import TILES,Notes
from dock_model import decorated_dock,app_menus
from main import load_config,external_settings,HERE
from programs_model import ProgramsModel
from settings_model import SettingsModel
from user_dock import UserDock

app=QGuiApplication([])
def until(pred,seconds=5):
    deadline=time.monotonic()+seconds
    while not pred():
        assert time.monotonic()<deadline,"deadline"
        QTest.qWait(20)
def variant(v):return v.toVariant() if hasattr(v,"toVariant") else v

with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    notes=Notes(home)
    note=notes.create()
    notes.save(note,"Private note")
    config=external_settings(load_config(HERE/"config/shell.example.json"))
    pins=UserDock(config,home/".config/sklo-shell/user.json",builtin_tiles=TILES)
    view=QQuickView()
    programs=ProgramsModel(view,home=home,sound=False)
    settings=SettingsModel(view,fixture=True)
    manager=AppManager(view,config=config,tiles=TILES,home=home,programs=programs)
    manager.syncDock(pins.effective())
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="apps",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,appManager=manager,
        dockModel=decorated_dock(pins.effective(),[],builtin_tiles=TILES,include_open=True),
        appMenus=app_menus(pins.effective(),[],builtin_tiles=TILES)))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show()
        until(view.isExposed)
        root=view.rootObject()
        def items(item):
            yield item
            for child in item.childItems():
                yield from items(child)
        def named(name):
            return [i for i in items(root) if i.objectName()==name and i.isVisible()]
        def tap(i):
            p=i.mapToScene(i.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
            QTest.qWait(30)
        def pin(ident):
            assert pins.toggle(ident)
            cfg=pins.effective()
            manager.syncDock(cfg)
            root.setProperty("dockModel",decorated_dock(cfg,[],builtin_tiles=TILES,include_open=True))
            root.setProperty("appMenus",app_menus(cfg,[],builtin_tiles=TILES))
        root.pinRequested.connect(manager.requestPin)
        manager.pinRequested.connect(pin)
        tile=next(i for i in named("appTile") if variant(i.property("tileData"))["app_id"]=="sklo-notes")
        p=tile.mapToScene(tile.boundingRect().center()).toPoint()
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        until(lambda:named("dockContextMenu"))
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        row=next(i for i in named("dockMenuRow") if i.property("actionKey")=="manageDelete")
        tap(row)
        until(lambda:named("appsSettings") and manager.selected.get("app_id")=="sklo-notes" and not manager.busy)
        assert notes.load(note)=="Private note"
        manager.prepare("data")
        until(lambda:named("managedConfirmOverlay") and not manager.busy)
        tap(named("managedCancel")[0])
        assert notes.load(note)=="Private note"
        manager.prepare("data")
        until(lambda:named("managedConfirmOverlay") and not manager.busy)
        tap(named("managedConfirm")[0])
        until(lambda:not manager.busy)
        assert not notes.list()
        assert len(list((home/".local/share/Trash/files").iterdir()))==1
        manager.select("qterminal")
        old=list(pins.pins)
        manager.toggleHidden()
        until(lambda:not manager.busy and "qterminal" in manager.hidden)
        assert "qterminal" not in [r["app_id"] for r in variant(root.property("visibleAppsSettings"))["apps"]]
        assert pins.pins==old
        manager.togglePin()
        until(lambda:not manager.busy)
        assert "qterminal" not in pins.pins
        root.setProperty("live",dict(live,tone="day"))
        root.back()
        until(lambda:named("managedAppsList"))
        root.back()
        until(lambda:named("settingsPanel")[0].property("page")=="root")
        root.back()
        until(lambda:root.property("screenName")=="apps")
        assert not warnings,warnings
    finally:
        manager.stop();programs.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''

class AppSettingsQmlTests(unittest.TestCase):
    def test_management_actual_menu_and_trash(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
          capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
