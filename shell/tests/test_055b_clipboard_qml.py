# SPDX-License-Identifier: GPL-2.0-or-later
"""055b-3: warning remains visible after leaving Vault, offscreen Qt only."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete,isValid
from main import load_config,external_settings,HERE
from builtin_programs import TILES
from files_model import PreviewProvider
from programs_model import ProgramsModel
from settings_model import SettingsModel
from keyboard_bridge import attach_keyboard
from vault_model import VaultModel,CLIP_WARNING
from vault_fixture import VaultFixture
from layer_surfaces import LayerSurfaces

app=QGuiApplication([])
clock=[0.]
def until(predicate):
    end=time.monotonic()+5
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

with TemporaryDirectory() as tmp:
    home=Path(tmp)
    config=external_settings(load_config(HERE/"tests/legacy-shell.json"))
    view=QQuickView()
    provider=PreviewProvider()
    view.engine().addImageProvider("sklo-files",provider)
    programs=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    settings=SettingsModel(view,fixture=True)
    keyboard=attach_keyboard(view)
    store=VaultFixture()
    vault=VaultModel(programs,store=store,clock=lambda:clock[0],monotonic=lambda:clock[0])
    programs._vault=vault
    clip=app.clipboard()
    class NoOp:
        calls=0
        dataChanged=clip.dataChanged
        def mimeData(self):return clip.mimeData()
        def clear(self):self.calls+=1
    no=NoOp()
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="home",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,keyboardBridge=keyboard))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show();until(view.isExposed)
        root=view.rootObject()
        def items(item):
            yield item
            for child in item.childItems():
                if isValid(child):yield from items(child)
        def named(name):
            return [x for x in items(root) if x.objectName()==name and x.isVisible()]
        def tap(item):
            point=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
        def open_section():
            root.showSettings()
            until(lambda:named("settingRow-vault"))
            tap(named("settingRow-vault")[0])
            until(lambda:named("vaultProgram") and programs.vault_active())
        def advance(n):
            clock[0]+=n;vault.check();app.processEvents()
        open_section()
        until(lambda:vault.canUnlock)
        vault.unlock("Synthetic vault master 048","Synthetic vault master 048")
        until(lambda:vault.unlocked and not vault.busy)
        vault.newEntry("password")
        vault.saveEntry(dict(title="Synthetic account",secret="synthetic clipboard"))
        until(lambda:not vault.busy and len(vault.rows)==1)
        vault.copy("password",vault.rows[0]["id"],"secret")
        until(lambda:not vault.busy and clip.text()=="synthetic clipboard")
        vault._clipboard=no
        # The user's approved manual exit retains the original 30s window.
        root.goHome()
        until(lambda:root.property("screenName")=="home" and not programs.vault_active())
        assert not named("shellClipboardWarning")
        advance(29)
        assert not named("shellClipboardWarning") and no.calls==0
        advance(1)
        for _ in range(3):advance(3)
        until(lambda:named("shellClipboardWarning"))
        banner=named("shellClipboardWarning")[0]
        assert no.calls==4 and banner.property("warningText")==CLIP_WARNING
        assert "synthetic clipboard" not in banner.property("warningText")
        # No overlap with navigation: the whole banner is in the existing
        # 30 logical-pixel status strip.
        assert banner.y()>=0 and banner.y()+banner.height()<=30
        layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml")
        def status_warning():
            return [x for x in items(layers.windows["status"].contentItem())
                    if x.objectName()=="statusClipboardWarning" and x.isVisible()]
        try:
            root.setProperty("homeWorkspace",False)
            until(lambda:layers.windows["status"].isVisible() and status_warning())
            ext=status_warning()[0]
            assert ext.property("warningText")==CLIP_WARNING
            assert ext.y()>=0 and ext.y()+ext.height()<=30
            assert not named("shellClipboardWarning")
            vault._clipboard=clip
            clip.setText("unrelated fixture")
            until(lambda:not vault.clipboardWarning and not status_warning())
            # Re-establish the fixture warning for the remaining original
            # assertions about entering and leaving Vault.
            vault._clipboard=clip
            vault._write_clip("synthetic clipboard")
            vault._clipboard=no
            advance(30)
            for _ in range(3):advance(3)
            until(status_warning)
            root.setProperty("homeWorkspace",True)
            until(lambda:named("shellClipboardWarning"))
        finally:layers.close()
        assert not vault.unlocked and not vault.rows
        advance(60);assert no.calls==8
        # Warning stays visible in Vault alongside unrelated error and notice.
        open_section()
        until(lambda:named("vaultClipboardWarning"))
        vault.unlock("","")
        until(lambda:vault.error)
        assert named("vaultClipboardWarning")[0].property("text")==CLIP_WARNING
        assert not named("shellClipboardWarning")
        root.goHome()
        until(lambda:named("shellClipboardWarning"))
        vault._clipboard=clip
        clip.setText("unrelated fixture")
        until(lambda:not vault.clipboardWarning and not named("shellClipboardWarning"))
        assert clip.text()=="unrelated fixture"
        assert not warnings,warnings
    finally:
        vault._clipboard=clip
        programs.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''
@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class ClipboardWarningQmlTests(unittest.TestCase):
    def test_warning_on_home_after_vault_exit(self):
        result=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                 "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1",
                 "PYTHONPATH":str(SHELL/"tests")+os.pathsep+str(SHELL)},
            capture_output=True,text=True,timeout=35)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
