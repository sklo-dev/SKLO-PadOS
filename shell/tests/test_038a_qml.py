# SPDX-License-Identifier: GPL-2.0-or-later
"""038a: offscreen pointer gestures and actual Qt clipboard in an isolated home."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from pathlib import Path
import tempfile
import time
from PySide6.QtCore import QPointF, QUrl, Qt
from PySide6.QtGui import QFontMetricsF, QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES, Notes
from converter import RateService
from dock_model import decorated_dock, app_menus
from files_model import PreviewProvider
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from user_dock import UserDock

app = QGuiApplication([])

def until(predicate, seconds=4):
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, "deadline"
        QTest.qWait(10)

def variant(value):
    return value.toVariant() if hasattr(value, "toVariant") else value

with tempfile.TemporaryDirectory() as temp:
    home = Path(temp)
    notes = Notes(home)
    first, second = notes.create(), notes.create()
    notes.save(first, "First note")
    notes.save(second, "Second note")
    (home / "one.txt").write_text("one")
    (home / "two.txt").write_text("two")
    for i in range(24):
        (home / f"z{i:02}.txt").touch()
    config = external_settings(load_config(HERE / "tests/legacy-shell.json"))
    config.update(files_in_dock=False, terminal_in_dock=False)
    for tile in config["apps"]+config["dock"]["apps"]:
        tile["name"] += " (зовнішня тестова)"
    path = home / ".config/sklo-shell/user.json"
    pins = UserDock(config, path, builtin_tiles=TILES)
    view = QQuickView()
    provider = PreviewProvider()
    view.engine().addImageProvider("sklo-files", provider)
    model = ProgramsModel(view, home=home, sound=False, files_provider=provider,
                          rate_service=RateService(home, fetch=lambda source, day: b"[]"))
    live = {"clock":"12:34", "date":"Середа", "tone":"night",
            "battery":{"state":"battery","percent":84,"severity":"normal"},
            "wifi":{"state":"up","arcs":3}, "bluetooth":"on", "volume":10}
    view.resize(768, 1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    from keyboard_bridge import attach_keyboard
    keyboard_bridge=attach_keyboard(view)
    view.setInitialProperties(dict(settings=config, live=live, screenName="apps",
        asyncAssets=False, programModel=model, programTiles=list(TILES),
        dockModel=decorated_dock(pins.effective(), [], builtin_tiles=TILES, include_open=True),
        appMenus=app_menus(pins.effective(), [], builtin_tiles=TILES)))
    warnings = []
    view.engine().warnings.connect(lambda es: warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE / "qml/Main.qml")))
        assert view.status() == QQuickView.Status.Ready, view.errors()
        view.show()
        until(view.isExposed)
        root = view.rootObject()
        launches, quits, changes, running = [], [], [], []
        keyboard_requests = []
        root.launchRequested.connect(launches.append)
        root.quitRequested.connect(quits.append)
        root.showKeyboardRequested.connect(lambda: keyboard_requests.append("show"))
        root.hideKeyboardRequested.connect(lambda _: keyboard_requests.append("hide"))

        def refresh():
            cfg = pins.effective()
            root.setProperty("appMenus", app_menus(cfg, running, builtin_tiles=TILES))
            root.setProperty("dockModel", decorated_dock(cfg, running, builtin_tiles=TILES, include_open=True))

        def pin(ident):
            changes.append((ident, pins.toggle(ident)))
            refresh()

        root.pinRequested.connect(pin)

        def items(item):
            yield item
            for child in item.childItems():
                yield from items(child)

        def named(name):
            return [i for i in items(root) if i.objectName() == name and i.isVisible()]

        def find(name):
            return named(name)[0]

        def center(item, x=None, y=None):
            return item.mapToScene(QPointF(item.width()/2 if x is None else x,
                                           item.height()/2 if y is None else y)).toPoint()

        def tap(item, x=None, y=None):
            QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             center(item, x, y))
            QTest.qWait(45)

        touch = QTest.createTouchDevice()

        def tap_touch(p):
            QTest.touchEvent(view, touch).press(0, p, view).commit()
            QTest.touchEvent(view, touch).release(0, p, view).commit()
            QTest.qWait(45)

        def hold(item, menu, x=None, y=None, *, touchscreen=False):
            p = center(item, x, y)
            if touchscreen:
                QTest.touchEvent(view, touch).press(0, p, view).commit()
            else:
                QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
            until(lambda: named(menu))
            if touchscreen:
                QTest.touchEvent(view, touch).release(0, p, view).commit()
            else:
                QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
            QTest.qWait(45)
            assert named(menu), menu

        def tile(name, ident):
            return next(i for i in named(name) if variant(i.property("tileData"))["app_id"] == ident)

        def row(key):
            return next(i for i in named("dockMenuRow") if i.property("actionKey") == key)

        def choose(key):
            item = row(key)
            assert item.property("actionEnabled"), key
            tap_touch(center(item))

        def click(label):
            item = next(i for i in items(root) if i.isVisible() and i.isEnabled() and i.property("label") == label)
            tap(item)

        def close_program(target="apps"):
            if named("shellKeyboard") and find("shellKeyboard").property("opened"):root.back()
            root.back()
            until(lambda: root.property("screenName") == target)

        external = config["apps"][0]["app_id"]
        assert external in pins.pins
        hold(tile("appTile", external), "dockContextMenu")
        assert root.property("dockMenuApp") == external and not launches
        choose("pin")
        assert external not in pins.pins and changes[-1] == (external, True)
        hold(tile("appTile", external), "dockContextMenu")
        choose("pin")
        assert external in pins.pins and not launches
        hold(tile("appTile", "sklo-notes"), "dockContextMenu")
        choose("pin")
        assert "sklo-notes" in pins.pins
        assert UserDock(config, path, builtin_tiles=TILES).pins == pins.pins
        search = find("appsSearch")
        tap_touch(center(search))
        assert search.property("activeFocus") and find("shellKeyboard").property("opened") and "show" not in keyboard_requests
        search.setProperty("text", "Нотатки")
        keyboard_requests.clear()
        # The keyboard owns the bottom area; dismiss via its dedicated key.
        tap_touch(center(next(i for i in named("shellKey") if i.property("actionKey")=="hide")))
        until(lambda:not named("shellKeyboard"))
        tap_touch(center(tile("dockAppTile", "sklo-notes")))
        until(lambda: named("notesProgram") and not model.noteBusy)
        assert "show" not in keyboard_requests
        close_program()
        assert find("appsSearch").property("text") == ""

        root.setProperty("screenName", "home")
        tap(tile("dockAppTile", "sklo-notes"))
        until(lambda: named("notesProgram") and not model.noteBusy)
        assert not launches
        close_program("home")
        hold(tile("dockAppTile", "sklo-notes"), "dockContextMenu")
        choose("pin")
        assert "sklo-notes" not in pins.pins
        for t in TILES:
            if len(pins.pins) == 5:
                break
            if t["app_id"] not in pins.pins:
                assert pins.toggle(t["app_id"])
        refresh()
        root.setProperty("screenName", "apps")
        unpinned = next(t["app_id"] for t in TILES if t["app_id"] not in pins.pins)
        hold(tile("appTile", unpinned), "dockContextMenu")
        assert not row("pin").property("actionEnabled")
        before = path.read_bytes()
        tap_touch(center(row("pin")))
        assert before == path.read_bytes()
        assert named("dockContextMenu")
        tap_touch(center(tile("dockAppTile", external)))
        assert root.property("screenName") == "apps" and not named("dockContextMenu")
        assert not launches

        search = find("appsSearch")
        search.setProperty("text", "First note")
        word = center(search, search.property("leftPadding") + QFontMetricsF(search.property("font")).horizontalAdvance("Fi"))
        keyboard_requests.clear()
        tap_touch(word)
        assert search.property("cursorPosition") == 2 and search.property("activeFocus")
        assert find("shellKeyboard").property("opened") and "show" not in keyboard_requests
        tap_touch(word)
        assert search.property("selectedText") == "First"
        hold(search, "textContextMenu", 15, touchscreen=True)
        choose("all")
        choose("cut")
        assert search.property("text") == "" and QGuiApplication.clipboard().text() == "First note"

        hold(search, "textContextMenu")
        tap_touch(center(find("statusGestureTarget")))
        assert not named("textContextMenu") and not root.property("shadeOpen")
        keyboard_requests.clear()
        assert tile("dockAppTile", external).isVisible()
        hold(tile("dockAppTile", external), "dockContextMenu")
        assert "show" not in keyboard_requests and not search.property("activeFocus")
        assert not named("shellKeyboard") or not find("shellKeyboard").property("opened")
        root.back()

        running.append(external)
        refresh()
        QGuiApplication.clipboard().setText(config["apps"][0]["name"])
        hold(search, "textContextMenu")
        choose("paste")
        assert len(named("appTile")) == 1
        tap(tile("appTile", external))
        assert launches == [external]
        hold(tile("appTile", external), "dockContextMenu")
        assert launches == [external]
        choose("open")
        assert launches == [external, external]
        hold(tile("appTile", external), "dockContextMenu")
        choose("close")
        assert quits == [external]
        search.setProperty("text", "")
        hold(tile("appTile", "sklo-settings"), "dockContextMenu")
        assert not row("pin").property("actionEnabled")
        choose("open")
        assert root.property("screenName") == "settings"
        root.back()
        until(lambda: root.property("screenName") == "apps")

        # Built-ins own their pin identities; no visual alias of an external pin.
        for ident in list(pins.pins):
            if ident.startswith("sklo-"):
                assert pins.toggle(ident)
        refresh()
        for builtin_id in ("sklo-files","sklo-terminal"):
            hold(tile("appTile",builtin_id),"dockContextMenu")
            choose("pin")
            assert changes[-1]==(builtin_id,True) and builtin_id in pins.pins
            hold(tile("dockAppTile",builtin_id),"dockContextMenu")
            choose("pin")
            assert changes[-1]==(builtin_id,True) and builtin_id not in pins.pins

        root.showProgram("sklo-notes")
        until(lambda: named("notesProgram") and len(model.noteRows) == 2 and not model.noteBusy)
        def note_row(ident):
            return next(i for i in named("noteRow") if variant(i.property("modelData"))["id"] == ident)
        tap(note_row(first))
        until(lambda: model.selectedNote == first and not model.noteBusy)
        hold(note_row(second), "noteContextMenu")
        choose("share")
        until(lambda: not model.noteBusy and QGuiApplication.clipboard().text() == "Second note")
        assert model.selectedNote == first
        hold(note_row(second), "noteContextMenu")
        choose("trash")
        click("Перемістити")
        until(lambda: len(model.noteRows) == 1 and not model.noteBusy)
        assert model.selectedNote == first and model.noteText == "First note"

        editor = find("notesEditor")
        metrics = QFontMetricsF(editor.property("font"))
        word = center(editor, metrics.horizontalAdvance("Fi"), 12)
        tap_touch(word)
        assert editor.property("cursorPosition") == 2
        tap_touch(word)
        assert editor.property("selectedText") == "First"
        start = center(editor, 1, 12)
        end = center(editor, metrics.horizontalAdvance("First note") + 4, 12)
        QTest.qWait(app.styleHints().mouseDoubleClickInterval())
        tap(editor, metrics.horizontalAdvance("First note") + 4, 12)
        assert not editor.property("selectedText") and editor.property("cursorPosition") == len("First note"), (
            editor.property("selectedText"), editor.property("cursorPosition"))
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, start)
        QTest.mouseMove(view, center(editor, metrics.horizontalAdvance("First "), 12), 40)
        QTest.mouseMove(view, end, 40)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, end)
        assert editor.property("selectedText") == "First note", editor.property("selectedText")

        hold(editor, "textContextMenu", 15, 12)
        choose("all")
        assert editor.property("selectedText") == "First note"
        choose("copy")
        assert QGuiApplication.clipboard().text() == "First note"
        assert editor.property("selectedText") == "First note"
        QGuiApplication.clipboard().setText("Changed")
        hold(editor, "textContextMenu", 15, 12)
        choose("paste")
        until(lambda: model.noteText == "Changed")
        click("Зберегти")
        until(lambda: model.noteRows[0]["preview"] == "Changed")
        hold(note_row(first), "noteContextMenu")
        choose("trash")
        click("Скасувати")
        assert find("notesProgram").property("targetNote") == "" and model.selectedNote == first
        hold(note_row(first), "noteContextMenu")
        choose("trash")
        click("Перемістити")
        until(lambda: not model.selectedNote and not model.noteRows and not model.noteBusy)
        assert not named("notesEditor") and model.noteText == ""
        trashed, = (home / "Документи/Нотатки/.Trash").glob(first + "-*.txt")
        assert trashed.read_text() == "Changed"
        close_program()

        root.showProgram("sklo-alarm")
        until(lambda: named("alarmPage"))
        assert model.alarmSave("", 7, 0, [0,1,2,3,4,5,6])
        until(lambda: len(model.alarms) == 1 and named("alarmRow") and not model.alarmSaving)
        ident = model.alarms[0]["id"]
        assert model.alarmSave("", 8, 0, [0,1,2,3,4,5,6])
        until(lambda: len(named("alarmRow")) == 2 and not model.alarmSaving)
        first_alarm = next(i for i in named("alarmRow") if variant(i.property("modelData"))["id"] == ident)
        second_alarm = next(i for i in named("alarmRow") if i is not first_alarm)
        hold(first_alarm, "alarmContextMenu", 40, 35)
        choose("edit")
        alarm_page = find("alarmPage")
        assert alarm_page.property("editing") == ident, (alarm_page.property("editing"), ident, model.alarms)
        # 022в: the editor is a full page (list hidden while editing); cancel returns to the list.
        assert not named("alarmRow")
        click("Скасувати")
        until(lambda: not alarm_page.property("editor") and len(named("alarmRow")) == 2)
        assert not alarm_page.property("editing")
        second_alarm = next(i for i in named("alarmRow") if variant(i.property("modelData"))["id"] != ident)
        hold(second_alarm, "alarmContextMenu", 40, 35)
        choose("trash")
        until(lambda: len(model.alarms) == 1 and not model.alarmSaving)
        hold(find("alarmRow"), "alarmContextMenu", 40, 35)
        choose("trash")
        until(lambda: not model.alarms and not model.alarmSaving)
        assert not alarm_page.property("editing")
        close_program()

        root.showProgram("sklo-calculator")
        until(lambda: named("calculatorProgram"))
        click("Конвертер")
        amount = find("converterAmount")
        model.converter.setAmount("12")
        hold(amount, "textContextMenu")
        choose("all")
        QGuiApplication.clipboard().setText("34")
        choose("paste")
        assert model.converter.amount == "34"
        hold(amount, "textContextMenu")
        choose("all")
        choose("cut")
        assert model.converter.amount == "" and QGuiApplication.clipboard().text() == "34"
        model.converter.setAmount("56")
        assert amount.property("text") == "56"

        model.converter.setCategory("Валюти")
        tap(find("converterSource"))
        currency = find("converterCurrencySearch")
        converter = find("converterProgram")
        QGuiApplication.clipboard().setText("USD")
        hold(currency, "textContextMenu")
        choose("paste")
        assert converter.property("query") == "USD"
        hold(currency, "textContextMenu")
        choose("all")
        choose("cut")
        assert converter.property("query") == "" and QGuiApplication.clipboard().text() == "USD"
        converter.setProperty("query", "EUR")
        assert currency.property("text") == "EUR"
        root.back()
        root.back()
        close_program()

        root.showProgram("sklo-files")
        until(lambda: named("filesProgram") and model.files and not model.files.busy)
        def file_row(name):
            return next(i for i in named("fileRow") if variant(i.property("modelData"))["name"] == name)
        hold(file_row("one.txt"), "fileContextMenu")
        assert model.files.selected == ["one.txt"]
        choose("share")
        assert QGuiApplication.clipboard().text() == str(home / "one.txt")
        p = center(file_row("two.txt"))
        QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
        QTest.qWait(650)
        QTest.mouseRelease(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
        assert set(model.files.selected) == {"one.txt", "two.txt"}
        assert not named("fileContextMenu")

        file_list = find("filesList")
        start = center(file_row("z03.txt"))
        end = center(file_list, file_list.width()/2, 30)
        origin = file_list.property("contentY")
        QTest.touchEvent(view, touch).press(0, start, view).commit()
        for step in range(1, 5):
            QTest.qWait(30)
            point = start + (end - start) * (step / 4)
            QTest.touchEvent(view, touch).move(0, point, view).commit()
        QTest.qWait(550)
        QTest.touchEvent(view, touch).release(0, end, view).commit()
        assert file_list.property("contentY") > origin and not named("fileContextMenu"), (
            origin, file_list.property("contentY"), named("fileContextMenu"))
        until(lambda: not file_list.property("moving"))
        file_list.setProperty("contentY", origin)

        model.files.clearSelection()
        until(lambda: any(variant(row.property("modelData"))["name"] == "one.txt" for row in named("fileRow")))
        hold(file_row("one.txt"), "fileContextMenu")
        choose("rename")
        filename = find("filesNameField")
        hold(filename, "textContextMenu")
        choose("all")
        choose("cut")
        assert filename.property("text") == "" and QGuiApplication.clipboard().text() == "one.txt"
        hold(filename, "textContextMenu")
        choose("paste")
        assert filename.property("text") == "one.txt"
        click("Скасувати")
        assert not warnings, warnings
    finally:
        model.stop()
        view.setSource(QUrl())
        delete(view)
        assert not warnings, warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class HoldQmlTests(unittest.TestCase):
    def test_long_press_menus_and_clipboard(self):
        result = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-c", SCRIPT],
            cwd=SHELL, env={**os.environ, "QT_QPA_PLATFORM":"offscreen",
            "QT_QUICK_BACKEND":"software", "QT_SCALE_FACTOR":"1", "QML_DISABLE_DISK_CACHE":"1"},
            capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)
