# SPDX-License-Identifier: GPL-2.0-or-later
"""045: actual Main.qml and the shared layer surface, without real sway."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import tempfile,time
from pathlib import Path
from PySide6.QtCore import QUrl,Qt,QPoint,QCoreApplication,QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete,isValid
from main import load_config,external_settings,HERE
from builtin_programs import TILES
from dock_model import decorated_dock,app_menus
from files_model import PreviewProvider
from programs_model import ProgramsModel
from settings_model import SettingsModel
from keyboard_bridge import attach_keyboard
from layer_surfaces import LayerSurfaces

app=QGuiApplication([])
def until(predicate):
    deadline=time.monotonic()+5
    while not predicate():
        assert time.monotonic()<deadline,"deadline"
        QTest.qWait(10)

with tempfile.TemporaryDirectory() as tmp:
    config=external_settings(load_config(HERE/"config/shell.example.json"))
    external=config["dock"]["apps"][0]["app_id"]
    # Built-in pin alongside a real external pin; one unpinned external window.
    calculator=next(t for t in TILES if t["app_id"]=="sklo-calculator")
    config["dock"]["apps"].append(calculator)
    extra=dict(config["apps"][0],name="Додаткова",app_id="test-extra")
    config["apps"].append(extra)
    running=["test-extra",external]
    view=QQuickView()
    provider=PreviewProvider()
    view.engine().addImageProvider("sklo-files",provider)
    programs=ProgramsModel(view,home=Path(tmp),sound=False,files_provider=provider)
    settings=SettingsModel(view,fixture=True)
    keyboard=attach_keyboard(view)
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="home",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,
        dockModel=decorated_dock(config,running,builtin_tiles=TILES,include_open=True),
        appMenus=app_menus(config,running,builtin_tiles=TILES),keyboardBridge=keyboard))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    layers=None
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show(); until(view.isExposed)
        root=view.rootObject()
        launches=[]; focuses=[]; homes=[]
        root.launchRequested.connect(launches.append)
        root.focusRequested.connect(focuses.append)
        root.dockHomeRequested.connect(homes.append)
        def items(item):
            yield item
            for child in item.childItems():
                if isValid(child): yield from items(child)
        def named(parent,name):
            return [x for x in items(parent) if x.objectName()==name and x.isVisible()]
        def tap(window,item):
            p=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        def tile(parent,ident):
            for item in named(parent,"dockAppTile"):
                value=item.property("tileData")
                if hasattr(value,"toVariant"): value=value.toVariant()
                if value["app_id"]==ident:return item
            raise AssertionError(ident)
        def local_open():
            root.showDockOverlay()
            until(lambda:named(root,"dockOverlay"))
            assert root.property("oskBlocked")
        def closed():
            until(lambda:not root.property("dockOverlayOpen"))
            assert not root.property("oskBlocked")
        root.showDockOverlay()
        assert not root.property("dockOverlayOpen")
        root.showSettings()
        local_open()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(384,500))
        closed(); assert root.property("screenName")=="settings"
        local_open()
        QTest.keyClick(view,Qt.Key.Key_Back)
        closed(); assert root.property("screenName")=="settings"
        local_open()
        root.setProperty("shadeOpen",True)
        until(lambda:not root.property("dockOverlayOpen") and named(root,"quickShade"))
        root.setProperty("shadeOpen",False)
        local_open()
        settings.desktopSample(dict(volume=11,event=None))
        settings.desktopSample(dict(volume=11,event=dict(seq=1,event="open")))
        until(lambda:not root.property("dockOverlayOpen") and named(root,"powerMenu"))
        settings.desktopSample(dict(volume=11,event=dict(seq=2,event="close")))
        local_open()
        root.homeArrived(False)
        closed(); assert root.property("screenName")=="home"
        root.showSettings()
        local_open()
        tap(view,tile(named(root,"dockOverlay")[0],"sklo-calculator"))
        closed(); until(lambda:root.property("programId")=="sklo-calculator")
        local_open()
        tap(view,tile(named(root,"dockOverlay")[0],external))
        closed(); until(lambda:launches==[external])
        assert root.property("screenName")=="home"

        layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml")
        assert layers.enabled
        root.setProperty("homeWorkspace",False)
        def foreign_open():
            root.showDockOverlay()
            until(lambda:"modal" in layers.windows and named(layers.windows["modal"].contentItem(),"dockOverlay"))
            window=layers.windows["modal"]
            # The offscreen screen may be landscape; exercise the tablet geometry.
            unit=window.property("unit")
            window.resize(round(768*unit),round(1024*unit))
            QTest.qWait(20)
            return window
        def foreign_closed():
            until(lambda:"modal" not in layers.windows)
            assert not root.property("dockOverlayOpen")
        window=foreign_open()
        assert window.property("reservedHeight")==-1
        assert not window.flags() & Qt.WindowType.WindowDoesNotAcceptFocus
        QTest.mouseClick(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                         QPoint(window.width()//2,window.height()//2))
        foreign_closed()
        window=foreign_open()
        QTest.keyClick(window,Qt.Key.Key_Back)
        foreign_closed()
        window=foreign_open()
        tap(window,tile(window.contentItem(),"test-extra"))
        foreign_closed(); until(lambda:focuses==["test-extra"])
        window=foreign_open()
        tap(window,tile(window.contentItem(),"sklo-calculator"))
        foreign_closed()
        until(lambda:len(homes)==1 and root.property("dockWaitingHome"))
        root.dockHomeReady(homes[0],True)
        until(lambda:root.property("programId")=="sklo-calculator")
        assert root.property("homeWorkspace")
        assert not root.property("pendingDockAction")
        assert not warnings,warnings
    finally:
        if layers is not None: layers.close()
        programs.stop(); settings.stop()
        view.close(); view.setSource(QUrl()); app.processEvents()
        delete(view)
    assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class DockOverlayQmlTest(unittest.TestCase):
    def test_overlay_and_foreign_workspace(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
                              env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                                   "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
                              capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
