# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 3б: «Паролі й ключі» окремою програмою. Лише вигадані секрети."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SHELL = Path(__file__).resolve().parents[1]
MASTER = "Synthetic vault master 048"
SECRET = "Synthetic-card-secret-106"

SCRIPT = r'''
import os,time
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QObject,QPointF,QUrl,Qt,Property,Signal,Slot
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

MASTER="Synthetic vault master 048"
SECRET="Synthetic-card-secret-106"
app=QGuiApplication([])
def until(predicate,seconds=6):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(10)

class Switcher(QObject):
    changed=Signal()
    openedChanged=Signal()
    def __init__(self,parent=None):super().__init__(parent);self._opened=False
    @Property(bool,notify=openedChanged)
    def opened(self):return self._opened
    @Property(bool,notify=changed)
    def busy(self):return False
    @Property("QVariantList",notify=changed)
    def rows(self):return []
    @Property(str,notify=changed)
    def error(self):return ""
    def set(self,value):self._opened=value;self.openedChanged.emit()
    @Slot()
    def toggle(self):self.set(not self._opened)
    @Slot()
    def close(self):self.set(False)
    @Slot()
    def refresh(self):pass

clock=[1000.]
asleep=[0.]
screen=[True]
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
    vault=VaultModel(programs,store=store,screen_on=lambda:screen[0],
                     clock=lambda:clock[0]+asleep[0],monotonic=lambda:clock[0])
    programs._vault=vault
    switcher=Switcher(view)
    live={"clock":"12:34","date":"Середа","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName="apps",asyncAssets=False,
        programModel=programs,programTiles=list(TILES),settingsModel=settings,
        keyboardBridge=keyboard,switcherModel=switcher))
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
            until(lambda:named(name));return named(name)[0]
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
            assert item.isEnabled()
            assert item.width()>=44 and item.height()>=44,(item.objectName(),item.width(),item.height())
            point=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
            QTest.qWait(20)
        def button(container,label):
            return next(x for x in items(container) if x.isVisible() and x.property("label")==label)
        def idle():until(lambda:not vault.busy)
        def back():root.back();QTest.qWait(40);idle()
        def shot(name):
            folder=os.environ.get("SKLO_SHOTS")
            if not folder:return
            for tone in ("night","day"):
                root.setProperty("live",{**live,"tone":tone});QTest.qWait(500)
                view.grabWindow().save(f"{folder}/{name}-{tone}.png")
            root.setProperty("live",live);QTest.qWait(300)
        def open_vault():
            root.setProperty("screenName","apps")
            root.showProgram("sklo-vault")
            one("vaultProgram")
        def unlock():
            if root.property("screenName")!="program":open_vault()
            until(lambda:vault.canUnlock and not vault.busy)
            vault.unlock(MASTER,MASTER)
            until(lambda:vault.unlocked and not vault.busy);QTest.qWait(60)
        def assert_locked():
            until(lambda:not vault.unlocked)
            assert not vault.rows and not vault.card and not vault.draft and not vault.codes and store is not None
            idle()

        # Окрема програма на весь простір під смугою стану, без «‹ Назад».
        open_vault()
        program=one("vaultProgram")
        origin=program.mapToScene(QPointF())
        assert (origin.x(),origin.y(),program.width())==(0,30,768),(origin,program.width())
        assert not any(x.property("label")=="‹ Назад" for x in items(root) if x.isVisible())
        assert programs.vault_active() and root.property("vaultSectionOpen")
        # Інша програма й очищення даних не відкриваються поверх сховища.
        assert not programs.open("sklo-notes") and not programs.begin_storage("sklo-notes")
        shot("vault-create")
        # Клавіатура: і поле, і кнопка підтвердження видимі.
        master=one("vaultMaster");again=one("vaultConfirm")
        master.setProperty("text",MASTER);again.setProperty("text",MASTER)
        settled(again);tap(again)
        until(lambda:named("shellKeyboard"));QTest.qWait(300)
        panel=one("shellKeyboard")
        top=panel.mapToScene(QPointF()).y()
        for item in (again,one("vaultUnlock")):
            assert item.mapToScene(QPointF(0,item.height())).y()<=top,(item.objectName(),top)
        shot("vault-create-keyboard")
        back();until(lambda:not named("shellKeyboard"))
        # Назад на замкненому екрані: спершу сховати показаний пароль.
        tap(one("vaultMasterEye"));assert master.property("passwordRevealed")
        back();assert not master.property("passwordRevealed") and root.property("screenName")=="program"
        master.setProperty("text","");again.setProperty("text","")
        unlock()
        shot("vault-empty")

        # Новий запис, генератор.
        tap(one("vaultNew"));one("vaultEditor")
        tap(one("vaultType-key"));assert vault.draft["kind"]=="key"
        tap(one("vaultType-password"));assert vault.draft["kind"]=="password"
        one("vaultTitle").setProperty("text","Synthetic account 106")
        one("vaultLogin").setProperty("text","synthetic@example.invalid")
        tap(one("vaultGeneratorToggle"))
        preview=one("vaultGeneratorPreview")
        until(lambda:len(preview.property("text"))==24)
        tap(one("vaultLength-18"));assert len(preview.property("text"))==18
        first=preview.property("text");tap(one("vaultGeneratorRefresh"));assert preview.property("text")!=first
        shot("vault-generator")
        value=preview.property("text")
        # Назад спершу закриває генератор, не форму.
        back();assert named("vaultEditor") and not named("vaultGeneratorPreview")
        tap(one("vaultGeneratorToggle"));tap(one("vaultGeneratorApply"))
        password=one("vaultPassword")
        assert len(password.property("text"))==18 and not password.property("passwordRevealed")
        assert named("vaultPasswordStrength")
        password.setProperty("text",SECRET)
        tap(one("vaultPasswordEye"));back()
        assert not password.property("passwordRevealed") and named("vaultEditor")
        # Незбережене — лише з підтвердженням.
        back();one("vaultDiscardDialog");assert vault.draft
        shot("vault-discard")
        back();assert not named("vaultDiscardDialog") and vault.draft
        one("vaultUrl").setProperty("text","https://example.invalid")
        # Клавіатура в редакторі: активне поле і «Зберегти» лишаються видимими.
        for name in ("vaultUrl","vaultNote"):
            field=one(name)
            field.forceActiveFocus();QTest.qWait(60)
            if not named("shellKeyboard"):tap(field)
            until(lambda:named("shellKeyboard"));QTest.qWait(400)
            top=one("shellKeyboard").mapToScene(QPointF()).y()
            focus=view.activeFocusItem()
            assert focus.objectName()==name,focus.objectName()
            for item in (focus,one("vaultSave")):
                assert item.mapToScene(QPointF(0,item.height())).y()<=top,(name,item.objectName(),top)
            back();until(lambda:not named("shellKeyboard"));assert named("vaultEditor")
        tap(one("vaultSave"));idle();until(lambda:len(vault.rows)==1 and named("vaultEntry"))
        shot("vault-list")

        # Картка: секрет не в моделі, доки не натиснуто «Показати».
        tap(one("vaultEntry"));idle();one("vaultCard")
        assert "secret" not in vault.card and SECRET not in repr(dict(vault.card))
        assert SECRET not in [x.property("text") for x in items(root)]
        shot("vault-card")
        tap(one("vaultCardReveal"));idle();until(lambda:one("vaultCardSecret").property("text")==SECRET)
        shot("vault-card-revealed")
        back();assert "secret" not in vault.card and named("vaultCard")
        assert one("vaultCardSecret").property("text")!=SECRET
        # Копіювання: банер, відлік, «Очистити зараз».
        assert not named("vaultClipboardBanner")
        tap(one("vaultCardCopy"));idle()
        until(lambda:app.clipboard().text()==SECRET and named("vaultClipboardBanner"))
        assert vault.clipboardLabel=="Пароль" and vault.clipboardSeconds==30
        assert SECRET not in one("vaultClipboardText").property("text")
        clock[0]+=2;vault.check();assert vault.clipboardSeconds==28
        shot("vault-banner")
        tap(one("vaultClipboardClear"))
        until(lambda:not named("vaultClipboardBanner"))
        assert app.clipboard().text()!=SECRET
        tap(one("vaultCardCopyLogin"));idle()
        until(lambda:app.clipboard().text()=="synthetic@example.invalid")
        assert vault.clipboardLabel=="Логін"
        # Чуже значення в буфері кнопка не стирає.
        app.clipboard().setText("unrelated fixture")
        vault.clearClipboardNow();assert app.clipboard().text()=="unrelated fixture"
        # Редагування з картки і повернення на неї.
        tap(one("vaultCardEdit"));idle();one("vaultEditor")
        assert "secret" not in vault.card
        back();one("vaultCard")
        tap(one("vaultCardEdit"));idle();one("vaultTitle").setProperty("text","Synthetic renamed")
        tap(one("vaultSave"));idle();until(lambda:named("vaultCard") and vault.card.get("title")=="Synthetic renamed")
        back();until(lambda:named("vaultList"))

        # Швидке копіювання з рядка не відкриває картку.
        tap(one("vaultQuickCopy"));idle();assert app.clipboard().text()==SECRET and not vault.card
        tap(one("vaultClipboardClear"))
        # Час блокування.
        tap(one("vaultIdle"));one("vaultIdleMenu");back();assert not named("vaultIdleMenu")
        tap(one("vaultIdle"));tap(one("vaultIdle-15"));idle();assert vault.idleMinutes==15
        clock[0]+=5;vault.check();assert vault.lockSeconds==15*60-5

        # Кошик: з картки, відновлення, остаточне видалення з підтвердженням.
        tap(one("vaultEntry"));idle();tap(one("vaultCardTrash"));idle()
        until(lambda:named("vaultList") and not vault.rows and not vault.card)
        tap(one("vaultTab-trash"));idle();one("vaultEntry")
        shot("vault-trash")
        tap(one("vaultRestore"));idle();until(lambda:not vault.rows)
        tap(one("vaultTab-password"));idle();tap(one("vaultEntry"));idle();tap(one("vaultCardTrash"));idle()
        tap(one("vaultTab-trash"));idle()
        tap(one("vaultPurge"));one("vaultDeleteDialog");assert store.items
        back();assert not named("vaultDeleteDialog") and store.items
        tap(one("vaultPurge"));tap(button(one("vaultDeleteDialog"),"Видалити"));idle()
        until(lambda:not store.items and not vault.rows)
        store.save_entry("password",dict(title="Old one",secret="x"))
        store.save_entry("key",dict(title="Old two",secret="y"))
        for ident in list(store.items):store.trash("",ident)
        vault.selectTab("password");idle();vault.selectTab("trash");idle();assert len(vault.rows)==2
        tap(one("vaultEmptyTrash"));one("vaultEmptyDialog");shot("vault-empty-trash")
        back();assert len(store.items)==2
        tap(one("vaultEmptyTrash"));tap(button(one("vaultEmptyDialog"),"Очистити"));idle()
        until(lambda:not store.items and not vault.rows)
        # Назад: кошик → вкладка паролів → вихід із блокуванням.
        back();assert vault.tab=="password" and root.property("screenName")=="program"
        back();until(lambda:root.property("screenName")=="apps")
        assert not programs.vault_active();assert_locked();assert store.db is None

        # Захисти всередині програми.
        store.save_entry("password",dict(title="Synthetic account 106",secret=SECRET))
        def card_open():
            unlock();tap(one("vaultEntry"));idle();tap(one("vaultCardReveal"));idle()
            until(lambda:vault.card.get("secret")==SECRET)
        card_open();screen[0]=False;vault.check();assert_locked();screen[0]=True;vault.check()
        card_open();asleep[0]+=10;vault.check();assert_locked()
        card_open();clock[0]+=vault.idleMinutes*60;vault.check();assert_locked()
        card_open();root.setProperty("homeWorkspace",False);assert_locked()
        root.setProperty("homeWorkspace",True)
        def concealed(name):
            backdrop=one(name)
            assert backdrop.property("color").alphaF()==1,name
        audio=dict(volume=settings.volume,muted=settings.muted,outputs=settings.audioOutputs,
                   active=settings.audioActive,error="")
        settings.desktopSample(dict(volume=10,event=None,audio=audio))
        card_open();settings.desktopSample(dict(volume=10,event=dict(seq=2,event="open"),audio=audio))
        until(lambda:settings.menuOpen)
        assert_locked();concealed("powerBackdrop");settings.closeMenu()
        card_open();switcher.set(True);assert_locked();concealed("switcherBackdrop");switcher.set(False)
        card_open();root.setProperty("shadeOpen",True);assert_locked()
        assert not named("shadeScreenshot");root.setProperty("shadeOpen",False)
        card_open();root.showDockOverlay();assert_locked();root.closeDockOverlay()
        # Дзвінок будильника поверх сховища замикає базу.
        card_open()
        programs._ring.add([dict(id="fixture",occurrence="fixture-106",title="Synthetic alarm",
                                 label="",time="07:00",hour=7,minute=0)])
        programs.ringingChanged.emit();until(lambda:programs.ringing)
        assert_locked()
        programs._ring.queue.clear();programs.ringingChanged.emit();QTest.qWait(60)
        # Додому й довге «Назад»: вихід, блокування, без запитань.
        card_open();root.goHome();until(lambda:root.property("screenName")=="home")
        assert not programs.vault_active();assert_locked()
        assert SECRET not in [x.property("text") for x in items(root)]
        assert "Synthetic account 106" not in [x.property("text") for x in items(root) if x.isVisible()]
        unlock();tap(one("vaultNew"));one("vaultTitle").setProperty("text","unsaved")
        root.longBack();until(lambda:root.property("screenName")=="home")
        assert_locked();assert not programs.vault_active()
        # Рядок у Налаштуваннях — перехід до програми.
        root.showSettings();tap(one("settingRow-vault"));one("vaultProgram")
        assert root.property("programId")=="sklo-vault" and programs.vault_active()
        # Невдалі спроби: обмеження переживає повторне відкриття програми.
        for attempt in range(8):
            if vault.cooldown:break
            until(lambda:vault.canUnlock and not vault.busy)
            vault.unlock("Synthetic wrong 106","");idle()
            assert "Synthetic wrong 106" not in vault.error
        assert vault.cooldown>0 and not vault.canUnlock
        root.goHome();open_vault();assert vault.cooldown>0 and not vault.canUnlock
        clock[0]+=3600;vault.check()
        card_open();programs.stop();assert not vault.unlocked and not vault.card and store.db is None
        assert not warnings,warnings
    finally:
        programs.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''


def qml_env():
    return {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
            "QT_SCALE_FACTOR": "1", "QML_DISABLE_DISK_CACHE": "1",
            "PYTHONPATH": str(SHELL/"tests")+os.pathsep+str(SHELL)}


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class VaultProgramQmlTests(unittest.TestCase):
    def test_program_card_generator_trash_banner_and_protections(self):
        result = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-c", SCRIPT], cwd=SHELL,
                                env=qml_env(), capture_output=True, text=True, timeout=200)
        output = result.stdout+result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertNotIn(".qml:", result.stderr)
        for secret in (MASTER, SECRET, "Synthetic account 106"):
            self.assertNotIn(secret, output)


class VaultSourceTests(unittest.TestCase):
    def test_new_look_uses_theme_tokens_and_no_effects(self):
        for path in (SHELL/"qml").glob("Vault*.qml"):
            text = path.read_text()
            with self.subTest(path=path.name):
                for banned in ("colorFor(", "legacyRoles", "‹ Назад", "Blur", "ShaderEffect", "Math.random", "console."):
                    self.assertNotIn(banned, text)

    def test_generator_takes_randomness_from_secrets(self):
        import secrets
        import vault_store
        calls = []
        real = secrets.choice
        def choice(alphabet):
            calls.append(alphabet)
            return real(alphabet)
        with patch.object(vault_store.secrets, "choice", choice):
            self.assertEqual(len(vault_store.generate_password(24)), 24)
        self.assertGreaterEqual(len(calls), 24)


@unittest.skipUnless(importlib.util.find_spec("pykeepass") and importlib.util.find_spec("pyotp"),
                     "Потрібні pykeepass і pyotp")
class VaultStoreCardTests(unittest.TestCase):
    def test_card_has_no_secret_and_trash_is_emptied_in_real_kdbx(self):
        from vault_store import VaultStore, VaultError
        with tempfile.TemporaryDirectory() as tmp:
            store = VaultStore(tmp)
            try:
                store.create(MASTER)
                store.save_entry("password", dict(title="A", login="synthetic", secret=SECRET,
                                                  url="https://example.invalid", note="n"))
                store.save_entry("password", dict(title="B", secret=SECRET))
                first, second = store.rows("password")
                card = store.card(first["id"], "password")
                self.assertNotIn(SECRET, repr(card))
                self.assertTrue(card["hasSecret"])
                self.assertEqual(store.copy_value("password", first["id"], "url"), "https://example.invalid")
                with self.assertRaises(VaultError):
                    store.card(first["id"], "totp")
                store.trash("password", first["id"])
                store.empty_trash()
                self.assertEqual(store.rows("trash"), [])
                self.assertEqual([r["id"] for r in store.rows("password")], [second["id"]])
                store.lock()
                store.unlock(MASTER)
                self.assertEqual(store.rows("trash"), [])
                self.assertEqual(len(store.rows("password")), 1)
            finally:
                store.lock()


if __name__ == "__main__":
    unittest.main()
