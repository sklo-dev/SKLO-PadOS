# SPDX-License-Identifier: GPL-2.0-or-later
"""045b: actual Dock QML, real ProgramsModel, synthetic running windows."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import tempfile,time,threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete,isValid
from main import load_config,external_settings,HERE
from builtin_programs import TILES
from dock_model import decorated_dock,app_menus
from recent_apps import RecentApps
from window_observer import RecentWriter
from programs_model import ProgramsModel
from settings_model import SettingsModel
from files_model import PreviewProvider
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])
def until(predicate):
    end=time.monotonic()+4
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    config=external_settings(load_config(HERE/"config/shell.example.json"))
    config.update(files_in_dock=False,terminal_in_dock=False)
    extra=dict(config["apps"][0],name="Додаткова",app_id="test-recent")
    config["apps"].append(extra)
    running=["test-recent"]
    recent=RecentApps([a["app_id"] for a in config["apps"]]+[a["app_id"] for a in TILES],
                      home/".config/sklo-shell/recent.json")
    recent.note_many(["test-recent","sklo-calculator","sklo-notes","sklo-timer"])
    recent_ids=list(recent.ids)
    view=QQuickView()
    provider=PreviewProvider()
    view.engine().addImageProvider("sklo-files",provider)
    programs=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    settings=SettingsModel(view,fixture=True)
    keyboard=attach_keyboard(view)
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    executor=ThreadPoolExecutor(max_workers=1)
    writer=RecentWriter(recent,executor,view)
    gui=threading.get_ident()
    def model():
        return decorated_dock(config,running,builtin_tiles=TILES,include_open=True,recent_ids=recent_ids)
    view.setInitialProperties(dict(settings=config,live=live,screenName="home",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),keyboardBridge=keyboard,settingsModel=settings,
        dockModel=model(),appMenus=app_menus(config,running,builtin_tiles=TILES)))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show();until(view.isExposed)
        root=view.rootObject()
        launches=[];focuses=[];forgot=[]
        root.launchRequested.connect(launches.append)
        root.focusRequested.connect(focuses.append)
        def refresh(ids=None):
            assert threading.get_ident()==gui
            if ids is not None: recent_ids[:]=ids
            root.setProperty("dockModel",model())
            root.setProperty("appMenus",app_menus(config,running,builtin_tiles=TILES))
        writer.result.connect(refresh)
        programs.opened.connect(writer.note)
        def forget(ident):
            forgot.append(ident);writer.remove(ident)
        root.forgetRecentRequested.connect(forget)
        def walk(item):
            yield item
            for child in item.childItems():
                if isValid(child):yield from walk(child)
        def named(name):
            return [x for x in walk(root) if x.objectName()==name and x.isVisible()]
        def data(item):
            v=item.property("tileData")
            return v.toVariant() if hasattr(v,"toVariant") else v
        def tile(ident):
            return next(x for x in named("dockAppTile") if data(x)["app_id"]==ident)
        def dot(ident):
            return any(x.objectName()=="runningDot" and x.isVisible() for x in walk(tile(ident)))
        def tap(item):
            p=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        def hold(item):
            p=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
            until(lambda:named("dockContextMenu"))
            QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        def extras():
            d=root.property("displayDockModel")
            if hasattr(d,"toVariant"):d=d.toVariant()
            return [x["app_id"] for x in d["items"][d["pinnedCount"]:]]
        assert extras()==["test-recent","sklo-calculator","sklo-notes"],extras()
        assert dot("test-recent") and not dot("sklo-calculator") and not dot("sklo-notes")
        tap(tile("test-recent"));until(lambda:focuses==["test-recent"])
        # A closed external recent opens instead of requesting stale focus.
        running.clear();refresh();until(lambda:not dot("test-recent"))
        tap(tile("test-recent"));until(lambda:launches==["test-recent"])
        # Built-in opens from the right and is truly running in the overlay.
        tap(tile("sklo-calculator"))
        until(lambda:root.property("programId")=="sklo-calculator")
        until(lambda:extras()==["sklo-calculator","test-recent","sklo-notes"])
        root.showDockOverlay();until(lambda:named("dockOverlay"))
        assert dot("sklo-calculator")
        root.closeDockOverlay()
        root.homeArrived(False)
        until(lambda:root.property("screenName")=="home")
        assert "sklo-calculator" in extras() and not dot("sklo-calculator")
        hold(tile("sklo-calculator"))
        rows={x.property("actionKey"):x for x in named("dockMenuRow")}
        assert "pin" in rows and "forgetRecent" in rows and "close" not in rows
        tap(rows["forgetRecent"])
        until(lambda:forgot==["sklo-calculator"])
        until(lambda:extras()==["test-recent","sklo-notes","sklo-timer"])
        assert "sklo-calculator" not in RecentApps(recent.allowed,recent.path).ids
        # The same action also works from the overlay.
        root.showSettings();root.showDockOverlay()
        until(lambda:named("dockOverlay"))
        hold(tile("test-recent"))
        tap(next(x for x in named("dockMenuRow") if x.property("actionKey")=="forgetRecent"))
        until(lambda:forgot==["sklo-calculator","test-recent"])
        until(lambda:extras()==["sklo-notes","sklo-timer"])
        root.closeDockOverlay()
        assert not warnings,warnings
    finally:
        writer.flush();executor.shutdown(wait=True)
        try: writer.result.disconnect()
        except RuntimeError: pass
        programs.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class RecentQmlTests(unittest.TestCase):
    def test_recent_tiles_and_menu(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                 "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
