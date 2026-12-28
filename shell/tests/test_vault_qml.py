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
from threading import Event
from pathlib import Path
from PySide6.QtCore import QUrl,Qt,QPoint
from PySide6.QtGui import QGuiApplication,QImage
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
from layer_surfaces import LayerSurfaces

app=QGuiApplication([])
def until(predicate,seconds=4):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp)
    config=external_settings(load_config(HERE/"tests/legacy-shell.json"))
    view=QQuickView()
    provider=PreviewProvider()
    view.engine().addImageProvider("sklo-files",provider)
    programs=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    settings=SettingsModel(view,fixture=True)
    keyboard=attach_keyboard(view)
    store=VaultFixture()
    screen=[True]
    vault=VaultModel(programs,store=store,screen_on=lambda:screen[0])
    programs._vault=vault
    calls=[]
    capture=home/"fixture.png"
    image=QImage(16,16,QImage.Format.Format_RGB32);image.fill(0xff224466)
    assert image.save(str(capture))
    capture_started=Event()
    capture_release=Event()
    capture_release.set()
    def take(h):
        calls.append(h)
        capture_started.set()
        if not capture_release.wait(5):
            raise RuntimeError("fixture capture deadline")
        return capture
    shot=ScreenshotModel(view,home=home,take=take,event=lambda:None,
                         allowed=lambda:not programs.vault_active())
    programs._vault_can_open=lambda:not shot.busy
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
        def settled(item):
            last=None
            def same():
                nonlocal last
                QTest.qWait(30)
                now=(item.mapToScene(item.boundingRect().center()).toPoint(),item.width(),item.height())
                stable,last=now==last,now
                return stable
            until(same)
        def tap(item):
            settled(item)
            p=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        def hold(item):
            settled(item)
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
        def tile_ids():
            result=[]
            for t in named("appTile"):
                d=t.property("tileData")
                if hasattr(d,"toVariant"):d=d.toVariant()
                result.append(d["app_id"])
            return result
        assert "sklo-vault" in tile_ids()
        one("appsSearch").setProperty("text","Паролі")
        until(lambda:tile_ids()==["sklo-vault"])
        one("appsSearch").setProperty("text","")
        opened=[];programs.opened.connect(opened.append)
        root.showSettings()
        for row_id in ("airplane","wifi","bluetooth","power","programs","datetime","keyboard","volume","status","gestures"):
            one("settingsIcon-"+row_id)
        one("settingsLockIcon")
        def open_section():
            row=one("settingRow-vault")
            assert row.height()>=48 and named("settingsLockIcon")
            opened.clear()
            tap(row)
            one("vaultProgram")
            assert root.property("screenName")=="program"
            assert not named("settingsPanel")
            assert root.property("vaultSectionOpen") and programs.vault_active()
            assert root.property("programId")=="sklo-vault" and opened==["sklo-vault"]
        capture_release.clear()
        shot.request()
        assert shot.busy and shot.delay.isActive()
        tap(one("settingRow-vault"))
        assert not programs.vault_active()
        assert root.property("screenName")=="settings"
        until(lambda:shot.job is not None and capture_started.is_set())
        assert shot.busy and not shot.delay.isActive()
        tap(one("settingRow-vault"))
        assert not programs.vault_active()
        assert one("settingsPanel").property("page")=="root" and not named("vaultProgram")
        capture_release.set()
        until(lambda:not shot.busy and calls)
        shot.dismiss();calls.clear()
        open_section()
        master=one("vaultMaster")
        assert master.property("keyboardPurpose")=="password"
        assert named("vaultCreationDescription") and not named("vaultStrength")
        advice=one("vaultMasterAdvice")
        assert "Радимо щонайменше 12 символів" in advice.property("text")
        assert not advice.property("shortPassword")
        assert not one("vaultUnlock").isEnabled()
        master.setProperty("text","1")
        one("vaultConfirm").setProperty("text","2")
        assert not one("vaultUnlock").isEnabled()
        one("vaultConfirm").setProperty("text","1")
        until(lambda:one("vaultUnlock").isEnabled())
        assert advice.isVisible() and advice.property("shortPassword")
        assert "Короткий пароль" in advice.property("text")
        # Twelve Unicode code points, even when represented by surrogate pairs.
        master.setProperty("text","🙂"*11)
        assert advice.property("shortPassword")
        master.setProperty("text","🙂"*12)
        assert not advice.property("shortPassword")
        master.setProperty("text","x"*257)
        one("vaultConfirm").setProperty("text","x"*257)
        assert master.property("text")=="x"*257
        assert named("vaultStrength") and not one("vaultUnlock").isEnabled()
        master.setProperty("text","")
        one("vaultConfirm").setProperty("text","")
        assert not named("vaultStrength")
        assert not one("vaultUnlock").isEnabled()
        assert not advice.property("shortPassword")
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
        password=one("vaultPassword")
        password.setProperty("text","x"*65537)
        assert password.property("text")=="x"*65537
        assert not one("vaultSave").isEnabled()
        password.setProperty("text","synthetic value")
        assert one("vaultSave").isEnabled()
        tap(one("vaultSave"))
        until(lambda:not vault.busy and len(vault.rows)==1 and named("vaultEntry"))
        hold(one("vaultEntry"));menu("secret")
        assert app.clipboard().text()=="synthetic value"
        # Дотик відкриває картку, редактор — лише з «Редагувати».
        tap(one("vaultEntry"))
        until(lambda:not vault.busy and named("vaultCard"))
        assert not named("vaultEditor") and "secret" not in vault.card
        tap(one("vaultCardEdit"))
        until(lambda:not vault.busy and named("vaultPassword"))
        assert not one("vaultPassword").property("passwordRevealed")
        tap(one("vaultPasswordEye"))
        assert one("vaultPassword").property("passwordRevealed")
        old_field=one("vaultPassword")
        tap(old_field)
        until(lambda:named("shellKeyboard") and one("shellKeyboard").property("field")==old_field)
        cleared=[]
        # Observe reset synchronously before Loader disposes of the field.
        def observe_reset():
            if isValid(old_field):
                cleared.append((old_field.property("text"),old_field.property("passwordRevealed")))
        vault.resetRequested.connect(observe_reset)
        vault.lock()
        vault.resetRequested.disconnect(observe_reset)
        assert cleared==[("",False)],cleared
        until(lambda:not named("shellKeyboard"))
        assert not one("programPanel").property("keyboardController").property("field")
        until(lambda:not vault.unlocked and named("vaultMaster"))
        assert not named("vaultPassword") and not vault.draft and not vault.card
        unlock()
        vault.newEntry("key")
        key=one("vaultKeyEye")
        tap(key)
        field=one("vaultKey")
        field.setProperty("text","x"*65537)
        assert field.property("text")=="x"*65537
        assert not one("vaultSave").isEnabled()
        field.setProperty("text","synthetic key")
        assert one("vaultSave").isEnabled()
        vault.cancelEditor()
        until(lambda:not named("vaultEditor"))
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
        dialog=one("vaultDeleteDialog")
        tap(next(x for x in items(dialog) if x.property("label")=="Видалити" and x.isVisible()))
        until(lambda:not vault.busy and not vault.rows)
        tap(one("vaultTab-totp"))
        # Коди оновлюються щосекунди; на час завдання кнопка вимкнена, тож дотик повторюємо.
        def new_code():
            if not vault.draft and not vault.busy:tap(one("vaultNew"))
            return bool(vault.draft)
        until(new_code)
        one("vaultTitle").setProperty("text","Synthetic TOTP")
        one("vaultOtpSecret").setProperty("text","GEZDGNBVGY3TQOJQ")
        tap(one("vaultSave"))
        until(lambda:not vault.busy and named("vaultEntry"))
        until(lambda:named("vaultCode") and one("vaultCode").property("text")=="123 456")
        # Verify the explicit URI mode survives the real QML/Python boundary.
        # The fake store records the exact submitted fields.
        ident=vault.rows[0]["id"]
        vault.editEntry("totp",ident)
        until(lambda:named("vaultEditor") and not vault.busy)
        editor=one("vaultEditor")
        editor.setProperty("uriMode",True)
        editor.save()
        until(lambda:not vault.busy and not vault.draft)
        fields=store.items[ident][1]
        assert fields["uriMode"] is True and fields["uri"]==""
        # The production store rejects that combination; this fixture only
        # validates the GUI payload, not the real storage implementation.
        tap(one("vaultEntry"));until(lambda:not vault.busy)
        assert app.clipboard().text()=="123456"
        root.setProperty("shadeOpen",True)
        until(lambda:not vault.unlocked)
        assert not vault.rows and not vault.codes
        assert not named("shadeScreenshot")
        root.screenshotFromShade();shot.request()
        QTest.qWait(200);assert not calls and not shot.busy
        root.setProperty("shadeOpen",False)
        layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml")
        try:
            root.setProperty("shadeOpen",True)
            until(lambda:"modal" in layers.windows)
            modal=layers.windows["modal"]
            assert not any(x.objectName()=="shadeScreenshot" and x.isVisible()
                           for x in items(modal.contentItem()))
            assert programs.vault_active()
            root.setProperty("shadeOpen",False)
            until(lambda:"modal" not in layers.windows)
        finally:
            layers.close()
        unlock()
        root.showDockOverlay()
        until(lambda:not vault.unlocked)
        root.closeDockOverlay()
        unlock()
        screen[0]=False;vault.check()
        until(lambda:not vault.unlocked)
        assert not vault.rows and not vault.codes and not vault.draft
        screen[0]=True;vault.check();unlock()
        root.setProperty("homeWorkspace",False)
        until(lambda:not vault.unlocked)
        root.setProperty("homeWorkspace",True)
        unlock()
        # Назад: з вкладки «Коди» спершу нічого не відкрите — програма закривається.
        root.back()
        until(lambda:root.property("screenName")=="apps")
        assert not programs.vault_active() and not vault.unlocked and not vault.rows
        assert not root.property("vaultSectionOpen")
        root.showSettings()
        root.setProperty("shadeOpen",True)
        one("shadeScreenshot")
        root.setProperty("shadeOpen",False)
        layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml")
        try:
            root.setProperty("shadeOpen",True)
            until(lambda:"modal" in layers.windows)
            modal=layers.windows["modal"]
            assert any(x.objectName()=="shadeScreenshot" and x.isVisible()
                       for x in items(modal.contentItem()))
            root.setProperty("shadeOpen",False)
            until(lambda:"modal" not in layers.windows)
        finally:
            layers.close()
        shot.request();until(lambda:not shot.busy and len(calls)==1)
        shot.dismiss()
        open_section();unlock()
        root.back()
        until(lambda:root.property("screenName")=="apps")
        assert not programs.vault_active() and not vault.unlocked and not vault.draft
        root.showSettings();open_section();unlock()
        root.goHome()
        until(lambda:root.property("screenName")=="home")
        assert not programs.vault_active() and not vault.unlocked and not vault.draft
        assert not warnings,warnings
        # Missing dependency path also renders without importing KDBX/OTP.
        missing=VaultModel(programs,home=home)
        missing._available=False
        vault.stop()
        programs._vault=missing
        root.showSettings()
        open_section()
        until(lambda:named("vaultProgram"))
        assert not named("vaultMaster")
        assert any("python3-pykeepass" in (x.property("text") or "") for x in items(root) if x.isVisible() and isinstance(x.property("text"),str))
        root.goHome()
        assert not warnings,warnings
    finally:
        capture_release.set()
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
            capture_output=True,text=True,timeout=90)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
