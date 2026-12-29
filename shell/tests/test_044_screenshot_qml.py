# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual Main.qml, local temporary image, no real grim or session requests."""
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
from PySide6.QtCore import QUrl,Qt,QPoint
from PySide6.QtGui import QGuiApplication,QImage
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete,isValid
from main import load_config,external_settings,HERE
from builtin_programs import TILES
from dock_model import decorated_dock
from files_model import PreviewProvider
from programs_model import ProgramsModel
from settings_model import SettingsModel
from keyboard_bridge import attach_keyboard
from screenshot_backend import FOLDER
from screenshot_model import ScreenshotModel
from layer_surfaces import LayerSurfaces

app=QGuiApplication([])
def until(predicate):
    deadline=time.monotonic()+5
    while not predicate():
        assert time.monotonic()<deadline,"deadline"
        QTest.qWait(5)

with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    folder=home/"Pictures"/FOLDER
    folder.parent.mkdir(mode=0o700)
    folder.mkdir(mode=0o700)
    path=folder/"Знімок екрана 2026-12-11 о 13.08.42.png"
    image=QImage(120,160,QImage.Format.Format_RGB32)
    image.fill(0xff224466)
    assert image.save(str(path))
    path.chmod(0o600)
    config=external_settings(load_config(HERE/"tests/legacy-shell.json"))
    view=QQuickView()
    provider=PreviewProvider()
    view.engine().addImageProvider("sklo-files",provider)
    programs=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    settings=SettingsModel(view,fixture=True)
    keyboard=attach_keyboard(view)
    calls=[]
    shot=ScreenshotModel(view,home=home,take=lambda h:(calls.append(h),path)[1],event=lambda:None)
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="home",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,
        dockModel=decorated_dock(config,[]),keyboardBridge=keyboard,screenshotModel=shot))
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
                if isValid(child): yield from items(child)
        def named(name):
            return next((x for x in items(root) if x.objectName()==name and x.isVisible()),None)
        def tap(item):
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,item.mapToScene(item.boundingRect().center()).toPoint())
        root.setProperty("shadeOpen",True)
        until(lambda:named("shadeScreenshot"))
        QTest.qWait(100)  # ряд плиток розкладається з першим кадром
        tap(named("shadeScreenshot"))
        assert not root.property("shadeOpen")
        assert not calls
        until(lambda:shot.flash)
        assert named("screenshotFlash")
        assert shot.flash_timer.interval()==150
        until(lambda:shot.thumbnailVisible and named("screenshotThumbnail"))
        thumb=named("screenshotThumbnail")
        center=thumb.mapToScene(thumb.boundingRect().center()).toPoint()
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center)
        QTest.mouseMove(view,center+QPoint(60,0))
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center+QPoint(60,0))
        until(lambda:not shot.thumbnailVisible)
        assert root.property("screenName")=="home"
        QTest.qWait(1100)
        # Ordinary test windows exercise the shared layer-surface content,
        # without requiring the KDE Wayland module in an offscreen session.
        layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml")
        try:
            root.setProperty("homeWorkspace",False)
            shot.request()
            until(lambda:shot.flash and "flash" in layers.windows)
            assert layers.windows["flash"].flags() & Qt.WindowType.WindowTransparentForInput
            until(lambda:shot.thumbnailVisible and "screenshot" in layers.windows)
            assert "flash" not in layers.windows
            assert layers.windows["screenshot"].width()<view.screen().size().width()
            shot.dismiss()
            until(lambda:"screenshot" not in layers.windows)
        finally:
            layers.close()
            root.setProperty("homeWorkspace",True)
        QTest.qWait(1100)
        shot.request()
        shot.request()
        until(lambda:shot.thumbnailVisible and named("screenshotThumbnail"))
        assert len(calls)==3,calls
        tap(named("screenshotThumbnail"))
        until(lambda:programs.files is not None and programs.files.preview=="image" and not programs.files.busy)
        # Етап 5б: знімок відкривається в окремому «Перегляді»; «Назад» — туди, звідки прийшли.
        assert root.property("programId")=="sklo-viewer"
        assert programs.files.previewName==path.name
        programs.files.share()
        assert app.clipboard().text()==str(path)
        root.back()
        until(lambda:root.property("screenName")=="home")
        assert not programs.files.preview and not programs.files.active
        root.setProperty("screenName","apps")
        root.showProgram("sklo-files")
        until(lambda:programs.files.active and not programs.files.busy)
        programs.files.navigate(str(folder))
        until(lambda:not programs.files.busy and programs.files.path==str(folder))
        programs.files.select(path.name)
        programs.files.trash()
        until(lambda:not programs.files.busy)
        assert not path.exists()
        assert list((home/".local/share/Trash/files").iterdir())
        assert not warnings,warnings
    finally:
        shot.stop(); programs.stop(); settings.stop()
        view.close(); view.setSource(QUrl()); app.processEvents(); delete(view)
    assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class ScreenshotQmlTest(unittest.TestCase):
    def test_shade_flash_swipe_and_open(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
                              env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software"},
                              capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
