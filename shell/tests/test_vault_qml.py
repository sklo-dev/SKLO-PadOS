# SPDX-License-Identifier: GPL-2.0-or-later
"""048: real shell QML with fake vault worker, no actual credentials."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import tempfile,time
from pathlib import Path
from PySide6.QtCore import QUrl,Qt,QPoint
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
from vault_model import VaultModel
from vault_fixture import VaultFixture
from screenshot_model import ScreenshotModel

app=QGuiApplication([])
def until(predicate,seconds=4):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    config=external_settings(load_config(HERE/"config/shell.example.json"))
    view=QQuickView()
    provider=PreviewProvider()
    view.engine().addImageProvider("sklo-files",provider)
    programs=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    settings=SettingsModel(view,fixture=True)
    keyboard=attach_keyboard(view)
    store=VaultFixture()
    vault=VaultModel(programs,store=store)
    programs._vault=vault
    calls=[]
    shot=ScreenshotModel(view,home=home,take=lambda h:calls.append(h),event=lambda:None,
                         allowed=lambda:not programs.vault_active())
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="apps",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,
        keyboardBridge=keyboard,screenshotModel=shot))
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
        def one(name):
            until(lambda:named(name))
            return named(name)[0]
        def tap(item):
            p=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        def hold(item):
            p=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
            QTest.qWait(650)
            QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        def menu(action):
            until(lambda:named("vaultEntryMenu"))
            until(lambda:any(x.property("actionKey")==action for x in named("dockMenuRow")))
            tap(next(x for x in named("dockMenuRow") if x.property("actionKey")==action))
            until(lambda:not vault.busy)
        def unlock():
            one("vaultMaster").setProperty("text","Synthetic vault master 048")
            if not vault.exists:one("vaultConfirm").setProperty("text","Synthetic vault master 048")
            # The create form can scroll under the keyboard; direct model
            # activation here keeps the smoke test independent of viewport.
            root.back() if named("shellKeyboard") else None
            button=one("vaultUnlock")
            tap(button)
            until(lambda:vault.unlocked and not vault.busy)
        # Actual catalog tile opens the built-in; no fake launcher command.
        tile=None
        for t in named("appTile"):
            d=t.property("tileData")
            if hasattr(d,"toVariant"):d=d.toVariant()
            if d["app_id"]=="sklo-vault":tile=t;break
        assert tile is not None
        tap(tile)
        one("vaultProgram")
        assert root.property("programId")=="sklo-vault"
        master=one("vaultMaster")
        assert master.property("keyboardPurpose")=="password"
        assert not master.property("passwordRevealed")
        tap(one("vaultMasterEye"))
        assert master.property("passwordRevealed")
        tap(one("vaultMasterEye"))
        assert not master.property("passwordRevealed")
        tap(master)
        until(lambda:named("shellKeyboard"))
        root.back()
        until(lambda:not named("shellKeyboard"))
        shot.request();QTest.qWait(200);assert not calls and not shot.busy
        unlock()
        tap(one("vaultNew"))
        one("vaultTitle").setProperty("text","Synthetic account")
        one("vaultLogin").setProperty("text","synthetic")
        one("vaultPassword").setProperty("text","synthetic value")
        tap(one("vaultSave"))
        until(lambda:not vault.busy and len(vault.rows)==1 and named("vaultEntry"))
        hold(one("vaultEntry"));menu("secret")
        assert app.clipboard().text()=="synthetic value"
        tap(one("vaultEntry"))
        until(lambda:not vault.busy and named("vaultPassword"))
        assert not one("vaultPassword").property("passwordRevealed")
        tap(one("vaultPasswordEye"))
        assert one("vaultPassword").property("passwordRevealed")
        tap(one("vaultLock"))
        until(lambda:not vault.unlocked and named("vaultMaster"))
        assert not named("vaultPassword") and not vault.draft
        unlock()
        hold(one("vaultEntry"));menu("trash")
        until(lambda:not vault.rows)
        tap(one("vaultTab-trash"))
        until(lambda:not vault.busy and named("vaultEntry"))
        hold(one("vaultEntry"));menu("restore")
        tap(one("vaultTab-password"))
        until(lambda:not vault.busy and named("vaultEntry"))
        hold(one("vaultEntry"));menu("trash")
        tap(one("vaultTab-trash"))
        until(lambda:not vault.busy and named("vaultEntry"))
        hold(one("vaultEntry"));menu("delete")
        tap(one("vaultDeleteForever"))
        until(lambda:not vault.busy and not vault.rows)
        tap(one("vaultTab-totp"))
        until(lambda:not vault.busy)
        tap(one("vaultNew"))
        one("vaultTitle").setProperty("text","Synthetic TOTP")
        one("vaultOtpSecret").setProperty("text","GEZDGNBVGY3TQOJQ")
        tap(one("vaultSave"))
        until(lambda:not vault.busy and named("vaultEntry"))
        until(lambda:named("vaultCode") and one("vaultCode").property("text")=="123456")
        tap(one("vaultEntry"));until(lambda:not vault.busy)
        assert app.clipboard().text()=="123456"
        root.setProperty("shadeOpen",True)
        until(lambda:not vault.unlocked)
        assert not vault.rows and not vault.codes
        root.setProperty("shadeOpen",False)
        unlock()
        root.showDockOverlay()
        until(lambda:not vault.unlocked)
        root.closeDockOverlay()
        root.goHome()
        until(lambda:root.property("screenName")=="home")
        assert not vault.unlocked and not vault.draft
        assert not warnings,warnings
        # Missing dependency path also renders without importing KDBX/OTP.
        missing=VaultModel(programs,home=home)
        missing._available=False
        vault.stop()
        programs._vault=missing
        root.setProperty("screenName","apps")
        root.showProgram("sklo-vault")
        until(lambda:named("vaultProgram"))
        assert not named("vaultMaster")
        assert any("python3-pykeepass" in (x.property("text") or "") for x in items(root) if x.isVisible() and isinstance(x.property("text"),str))
        root.goHome()
        assert not warnings,warnings
    finally:
        shot.stop();programs.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''
@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class VaultQmlTests(unittest.TestCase):
    def test_vault_shell_and_missing_dependencies(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                 "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1",
                 "PYTHONPATH":str(SHELL/"tests")+os.pathsep+str(SHELL)},
            capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
