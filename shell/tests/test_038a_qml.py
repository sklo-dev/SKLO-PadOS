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
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES, Notes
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
    config = external_settings(load_config(HERE / "config/shell.example.json"))
    config.update(files_in_dock=False, terminal_in_dock=False)
    path = home / ".config/sklo-shell/user.json"
    pins = UserDock(config, path, builtin_tiles=TILES)
    view = QQuickView()
    provider = PreviewProvider()
    view.engine().addImageProvider("sklo-files", provider)
    model = ProgramsModel(view, home=home, sound=False, files_provider=provider)
    live = {"clock":"12:34", "date":"Середа", "tone":"night",
            "battery":{"state":"battery","percent":84,"severity":"normal"},
            "wifi":{"state":"up","arcs":3}, "bluetooth":"on", "volume":10}
    view.resize(768, 1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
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
        launches, changes = [], []
        root.launchRequested.connect(launches.append)

        def refresh():
            cfg = pins.effective()
            root.setProperty("appMenus", app_menus(cfg, [], builtin_tiles=TILES))
            root.setProperty("dockModel", decorated_dock(cfg, [], builtin_tiles=TILES, include_open=True))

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

        def hold(item, menu, x=None, y=None):
            p = center(item, x, y)
            QTest.mousePress(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p)
            until(lambda: named(menu))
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
            tap(item)

        def click(label):
            item = next(i for i in items(root) if i.isVisible() and i.isEnabled() and i.property("label") == label)
            tap(item)

        def close_program(target="apps"):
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
        tap(row("pin"))
        assert before == path.read_bytes()
        root.back()
        assert root.property("screenName") == "apps" and not named("dockContextMenu")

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
        hold(editor, "textContextMenu", 15, 12)
        choose("all")
        assert editor.property("selectedText") == "First note"
        hold(editor, "textContextMenu", 15, 12)
        choose("copy")
        assert QGuiApplication.clipboard().text() == "First note"
        QGuiApplication.clipboard().setText("Changed")
        hold(editor, "textContextMenu", 15, 12)
        choose("paste")
        until(lambda: model.noteText == "Changed")
        close_program()

        root.showProgram("sklo-alarm")
        until(lambda: named("alarmPage"))
        assert model.alarmSave("", 7, 0, [0,1,2,3,4,5,6])
        until(lambda: len(model.alarms) == 1 and named("alarmRow") and not model.alarmSaving)
        ident = model.alarms[0]["id"]
        hold(find("alarmRow"), "alarmContextMenu", 40, 35)
        choose("edit")
        assert find("alarmPage").property("editing") == ident
        hold(find("alarmRow"), "alarmContextMenu", 40, 35)
        choose("trash")
        until(lambda: not model.alarms and not model.alarmSaving)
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
