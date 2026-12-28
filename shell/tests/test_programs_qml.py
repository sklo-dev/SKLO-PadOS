# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual lazy program pages through Main.qml, optional Qt 6.8.2 offscreen."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path("tests").resolve()))
import tempfile
from threading import Event
import time
from types import SimpleNamespace
from unittest.mock import patch
from PySide6.QtCore import QPointF, QCoreApplication, QEvent, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES
from converter import RateService
from test_converter import fixture_fetch, stamp
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from switcher_controller import SwitcherController


class Launcher:
    def __init__(self):
        self.stopping = Event()
        self.focused = []

    def show_power_menu(self, opened):
        pass

    def clear_power_menu(self):
        pass

    def checked_tree(self):
        return {"type": "root", "nodes": [{"id": 11, "app_id": "qterminal", "pid": 999999}]}

    def _focus_app(self, command):
        self.focused.append(command)
        return True


def until(predicate, seconds=3):
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, "deadline"
        QTest.qWait(10)


def exercise(view, model, launcher, worker, fake, alerts):
    root = view.rootObject()
    programs = {"qterminal": {"name": "Термінал", "icon": "prompt", "color": "#243546"}}
    switcher = SwitcherController(root, SimpleNamespace(menuOpen=False, dialog={}),
                                  launcher, worker, programs, view)
    root.setProperty("switcherModel", switcher)
    view.show()
    until(view.isExposed)
    requested, keyboard, destroyed, clock_loads = [], [], [], []
    root.launchRequested.connect(requested.append)
    root.showKeyboardRequested.connect(lambda: keyboard.append(True))
    home_moves = []
    root.backHomeRequested.connect(lambda: home_moves.append(True))

    def items(parent):
        yield parent
        for child in parent.childItems():
            yield from items(child)

    def named(name):
        return [item for item in items(root) if item.objectName() == name and item.isVisible()]

    def find(name):
        return named(name)[0]

    def tap(item):
        point = item.mapToScene(item.boundingRect().center()).toPoint()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)

    def button(label):
        return next((item for item in items(root) if item.isVisible() and item.isEnabled()
                     and item.property("label") == label), None)

    def click(label):
        until(lambda: button(label) is not None)
        tap(button(label))

    def open_program(ident, name):
        assert root.property("screenName") == "apps"
        root.showProgram(ident)
        until(lambda: named(name))
        assert root.property("screenName") == "program"
        assert find("programLoader").property("item") is not None
        assert not requested
        find(name).destroyed.connect(lambda: destroyed.append(name))
        if ident in ("sklo-stopwatch", "sklo-timer", "sklo-alarm"):
            loader = find("clockTabLoader")
            page = ident.removeprefix("sklo-") + "Page"
            assert loader.property("item").objectName() == page
            loader.loaded.connect(lambda: clock_loads.append(page))

    def closed(name, count, target="apps"):
        until(lambda: root.property("screenName") == target)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        until(lambda: destroyed.count(name) == count)
        assert not find("programLoader").property("active")
        assert find("programLoader").property("item") is None
        assert not clock_loads, clock_loads

    def write_note(text):
        tap(find("notesEditor"))
        until(lambda: find("notesEditor").hasActiveFocus())
        QGuiApplication.clipboard().setText(text)
        QTest.keyClick(view, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
        QTest.keyClick(view, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        assert model.noteText == text

    def row(ident):
        return next((item for item in named("noteRow")
                     if item.property("modelData").property("id").toString() == ident), None)

    assert not find("programLoader").property("active")
    open_program("sklo-notes", "notesProgram")
    click("+ Нова нотатка")
    until(lambda: model.selectedNote and not model.noteBusy)
    first = model.selectedNote
    assert not keyboard and not find("notesEditor").hasActiveFocus()
    write_note("First note")
    assert not keyboard and find("shellKeyboard").property("opened")
    QTest.qWait(150)
    editor=find("notesEditor")
    def virtual_key(label):
        tap(next(item for item in named("shellKey") if item.property("label")==label))
        QTest.qWait(20)
    editor.setProperty("cursorPosition",0)
    virtual_key("ї")
    assert model.noteText=="їFirst note"
    editor.select(0,2)
    virtual_key("ґ")
    assert model.noteText=="ґirst note"
    write_note("abc\ndef\nghi")
    editor.setProperty("cursorPosition",5)
    space=next(i for i in named("shellKey") if i.property("label")=="" and i.property("actionKey")=="text")
    point=space.mapToScene(space.boundingRect().center()).toPoint()
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    until(lambda:find("shellKeyboard").property("trackpadActive"))
    QTest.mouseMove(view,point+QPointF(0,-28).toPoint())
    until(lambda:editor.property("cursorPosition")==1)
    QTest.mouseMove(view,point+QPointF(18,-28).toPoint())
    until(lambda:editor.property("cursorPosition")==2)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point+QPointF(18,-28).toPoint())
    assert model.noteText=="abc\ndef\nghi" and not find("shellKeyboard").property("domainOpen")
    write_note("First note")
    until(lambda: model.noteRows and model.noteRows[0]["title"] == "First note")
    click("+ Нова нотатка")
    until(lambda: model.selectedNote != first and not model.noteBusy)
    second = model.selectedNote
    write_note("Second note")
    until(lambda: row(first) is not None)
    tap(row(first))
    until(lambda: model.selectedNote == first)
    assert find("notesEditor").property("text") == "First note"
    until(lambda: row(second) is not None)
    tap(row(second))
    until(lambda: model.selectedNote == second)
    assert find("notesEditor").property("text") == "Second note"

    tap(find("notesTrashButton"))
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert not find("notesProgram").property("confirmation") and model.selectedNote == second
    tap(find("notesTrashButton"))
    click("Перемістити")
    until(lambda: not model.selectedNote and len(model.noteRows) == 1)
    until(lambda: row(first) is not None)
    tap(row(first))
    until(lambda: model.selectedNote == first)

    with patch.object(model.notes, "save", side_effect=OSError("injected")):
        write_note("Unsaved note")
        switcher.toggle()
        until(lambda: named("switcherRow") and not switcher.busy)
        assert root.property("oskBlocked")
        tap(find("switcherRow"))
        until(lambda: switcher.error)
        assert switcher.opened and not switcher.busy and not launcher.focused
        assert root.property("screenName") == "program" and model.noteText == "Unsaved note"
    tap(find("switcherRow"))
    closed("notesProgram", 1, "home")
    until(lambda: launcher.focused == ["[con_id=11] focus"])
    assert not switcher.opened

    root.setProperty("screenName", "apps")
    open_program("sklo-notes", "notesProgram")
    until(lambda: row(first) is not None)
    tap(row(first))
    until(lambda: model.selectedNote == first)
    assert find("notesEditor").property("text") == "Unsaved note"
    click("Нещодавно видалені")
    until(lambda: not model.noteBusy and len(model.trashRows)==1)
    assert model.trashRows[0]["title"]=="Second note"
    click("Відновити")
    until(lambda:not model.noteBusy and not model.trashRows and any(r["id"]==second for r in model.noteRows))
    assert model.notes.load(second)=="Second note"
    click("До списку нотаток")
    until(lambda:row(second) is not None)
    tap(row(second));until(lambda:model.selectedNote==second)
    tap(find("notesTrashButton"));click("Перемістити")
    until(lambda:not model.noteBusy and not model.selectedNote)
    click("Нещодавно видалені")
    until(lambda:not model.noteBusy and len(model.trashRows)==1)
    click("Видалити назавжди");click("Скасувати")
    assert len(model.trashRows)==1
    click("Видалити назавжди");click("Видалити назавжди")
    until(lambda:not model.noteBusy and not model.trashRows)
    assert not any(p.name.endswith(".txt") for p in (model.notes.home / "Документи/Нотатки/.Trash").iterdir())
    click("До списку нотаток")
    click("+ Нова нотатка");until(lambda:model.selectedNote and not model.noteBusy)
    tap(find("notesTrashButton"));click("Перемістити")
    until(lambda:not model.noteBusy and not model.selectedNote)
    click("Нещодавно видалені")
    until(lambda:not model.noteBusy and len(model.trashRows)==1)
    click("Очистити все");click("Скасувати")
    assert len(model.trashRows)==1
    click("Очистити все");click("Очистити")
    until(lambda:not model.noteBusy and not model.trashRows)
    assert not any(p.name.endswith(".txt") for p in (model.notes.home / "Документи/Нотатки/.Trash").iterdir())
    QTest.keyClick(view,Qt.Key.Key_Back)
    assert not find("notesProgram").property("trashOpen")
    QTest.keyClick(view, Qt.Key.Key_Back)
    closed("notesProgram", 2)

    open_program("sklo-calculator", "calculatorProgram")
    assert not find("calculatorKeys").property("historyOpen") and not named("calculatorHistory")
    wide=find("calculatorKey-7").width()
    eq=find("calculatorKey-="); percent=find("calculatorKey-%")
    assert abs(eq.width()-(3*wide+20))<.1
    assert abs(eq.x()+eq.width()-find("calculatorKeys").width())<.1
    assert eq.y()==percent.y() and abs(eq.x()-percent.width()-10)<.1
    assert wide>=160 and find("calculatorKey-7").height()>=80
    tap(find("calculatorHistoryButton"))
    until(lambda:named("calculatorHistory"))
    assert find("calculatorKey-7").width()<wide
    QTest.keyClick(view,Qt.Key.Key_Back)
    assert not find("calculatorKeys").property("historyOpen") and not named("calculatorHistory")
    assert find("calculatorKey-7").width()==wide
    for key in ("2", "+", "3", "="):
        click(key)
    assert model.result == "5"
    result=find("calculatorResult")
    assert result.property("contentWidth")<=result.width()+1 and result.property("contentHeight")>=40
    click("AC")
    for key in "1234567890"*16:model.calcKey(key)
    QTest.qWait(20)
    expression=find("calculatorExpression")
    assert expression.property("text")=="1234567890"*16
    assert expression.property("contentWidth")<=expression.width()+1
    click("AC")
    click("‹ Назад")
    closed("calculatorProgram", 1)
    open_program("sklo-calculator", "calculatorProgram")
    assert model.history[0]["result"] == "5"
    root.longBack()
    closed("calculatorProgram", 2, "home")
    root.setProperty("screenName", "apps")

    for index, tone in enumerate(("night", "day"), 1):
        root.setProperty("live", dict(root.property("live").toVariant(), tone=tone))
        open_program("sklo-stopwatch", "stopwatchProgram")
        assert named("stopwatchPage")
        click("Старт")
        click("Коло")
        assert model.laps
        click("Скинути")
        root.back()
        closed("stopwatchProgram", index)
        open_program("sklo-timer", "timerProgram")
        assert named("timerPage")
        click("Старт")
        assert model.timerRunning
        root.back()
        closed("timerProgram", index * 2 - 1)
        open_program("sklo-timer", "timerProgram")
        assert model.timerRunning
        click("Скасувати")
        root.back()
        closed("timerProgram", index * 2)
        open_program("sklo-alarm", "alarmProgram")
        assert named("alarmPage") and not model.wakeAvailable
        click("+ Новий будильник")
        until(lambda:named("alarmEditor"))
        click("Зберегти")
        until(lambda: len(model.alarms) == index and len(named("alarmRow")) == index and not named("alarmEditor"))
        before = model.store.load()
        tap(find("alarmToggle"))
        until(lambda:not model.alarmSaving and not model.alarms[0]["enabled"])
        assert not named("alarmEditor")
        tap(find("alarmToggle"))
        until(lambda:not model.alarmSaving and model.alarms[0]["enabled"])
        click("+ Новий будильник")
        until(lambda:named("alarmEditor"))
        click("Скасувати")
        until(lambda:not named("alarmEditor"))
        assert model.store.load() == before
        if tone == "night":
            root.back()
            closed("alarmProgram", index)
        else:
            root.longBack()
            closed("alarmProgram", index, "home")
        assert model.store.load() == before
    root.setProperty("screenName", "apps")
    open_program("sklo-calculator", "calculatorProgram")
    assert not model.converter.active and not model.converter.busy
    click("Конвертер")
    until(lambda: named("converterProgram"))
    until(lambda: not model.converter.busy)
    model.converter.setCategory("Температура")
    model.converter.setAmount("100")
    until(lambda: find("converterResult").property("text") == "212")
    amount=find("converterAmount")
    tap(amount)
    until(lambda: named("shellKeyboard") and find("shellKeyboard").property("purpose")=="number")
    QTest.qWait(150)
    amount.selectAll()
    virtual_key("2")
    assert model.converter.amount=="2"
    virtual_key("⌄")
    until(lambda:not named("shellKeyboard"))
    model.converter.setCategory("Валюти")
    model.converter.setAmount("2")
    until(lambda: find("converterResult").property("text") == "96")
    assert model.converter.primaryCurrency == "Основна валюта: EUR (Німеччина)"
    assert model.converter.units[0]["key"] == "EUR"
    model.converter.swap()
    until(lambda: model.converter.source == "UAH" and model.converter.target == "EUR")
    model.converter.swap()
    tap(find("converterSource"))
    until(lambda: named("converterCurrencySearch"))
    find("converterProgram").setProperty("query", "__no_currency_match__")
    until(lambda: find("converterChoices").property("count") == 0 and find("converterNoResults").isVisible())
    assert find("converterNoResults").property("text") == "Немає результатів"
    find("converterProgram").setProperty("query", "")
    until(lambda: find("converterChoices").property("count") > 0)
    root.back()
    root.back()
    root.back()
    closed("calculatorProgram", 3)
    assert not model.converter.active
    root.setProperty("screenName", "apps")
    open_program("sklo-notes", "notesProgram")
    until(lambda: row(first) is not None)
    tap(row(first))
    until(lambda: model.selectedNote == first)
    write_note("Saved by long Back")
    tap(find("notesTrashButton"))
    assert find("notesProgram").property("confirmation")
    root.longBack()
    closed("notesProgram", 3, "home")
    assert model.notes.load(first) == "Saved by long Back"
    assert not home_moves

    root.setProperty("screenName", "apps")
    open_program("sklo-calculator", "calculatorProgram")
    switcher.toggle()
    until(lambda: named("switcherRow") and not switcher.busy)
    root.longBack()
    closed("calculatorProgram", 4, "home")
    assert not switcher.opened and home_moves == [True]
    root.setProperty("screenName", "apps")
    open_program("sklo-calculator", "calculatorProgram")
    transform = find("clockTransform")
    bar = transform.parentItem()
    until(lambda: bar.property("compactClock") and not bar.property("clockAnimating"))
    compact_scale = transform.scale()
    motion = []
    bar.clockAnimatingChanged.connect(lambda: motion.append(bar.property("clockAnimating")))
    root.goHome()
    until(lambda: bar.property("clockAnimating") and compact_scale < transform.scale() < 1)
    closed("calculatorProgram", 5, "home")
    until(lambda: transform.scale() == 1 and not bar.property("clockAnimating"))
    assert motion == [True, False], motion

    root.setProperty("screenName", "apps")
    due = datetime.fromtimestamp(model.scheduler.wall() + 2, timezone.utc)
    assert model.alarmSave("", due.hour, due.minute, [due.weekday()])
    until(lambda: not model.alarmSaving)
    model.timerStart(2)
    fake[0] = 3.0
    model.tick()
    model.tick()
    until(lambda:not model.alarmSaving)
    assert alerts == [("Таймер", "Час вичерпано"), ("Будильник", f"{due:%H:%M}")], alerts
    until(lambda:named("alarmRing"))
    QTest.keyClick(view, Qt.Key.Key_VolumeDown)
    until(lambda:model.ringMuted)
    assert model.ringing
    assert root.property("oskBlocked")
    tap(find("alarmDismiss"))
    until(lambda:not named("alarmRing"))
    open_program("sklo-timer", "timerProgram")
    assert find("clockAlert").property("text") == "Таймер: Час вичерпано"
    root.back()
    closed("timerProgram", 5)
    open_program("sklo-alarm", "alarmProgram")
    assert find("clockAlert").property("text") == f"Будильник: {due:%H:%M}"
    root.back()
    closed("alarmProgram", 3)
    open_program("sklo-stopwatch", "stopwatchProgram")
    assert find("clockAlert").property("text") == ""
    root.back()
    closed("stopwatchProgram", 3)
    open_program("sklo-reminders","remindersProgram")
    reminders=model.reminders
    find("reminderQuickInput").setProperty("text","Перевірка")
    tap(find("reminderQuickAdd"))
    until(lambda:len(reminders.rows)==1 and not reminders.busy)
    tap(find("reminderComplete"))
    until(lambda:not reminders.rows and not reminders.busy)
    reminders.select("completed")
    until(lambda:len(named("reminderRow"))==1)
    root.back()
    closed("remindersProgram",1)
    switcher.stop()


def run(app, tmp):
    config=load_config(HERE/'tests/legacy-shell.json')
    original=config['apps'][0]
    for tile in TILES:
        config['apps'].append(dict(original,app_id=tile['app_id']))
        config['dock']['apps'].append(dict(original,app_id=tile['app_id']))
    filtered=external_settings(config)
    assert all(t['app_id'] not in {x['app_id'] for x in TILES} for t in filtered['apps']+filtered['dock']['apps'])
    view=QQuickView()
    alerts=[]; fake=[0.0]
    def notify(summary,body):
        alerts.append((summary,body)); return True
    model=ProgramsModel(view,home=Path(tmp),sound=False,notify=notify,
                        countdown_clock=lambda:fake[0],wall=lambda:1796623198.0 + fake[0],
                        monotonic=lambda:fake[0],zone=lambda:timezone.utc,
                        rate_service=RateService(Path(tmp), fetch=fixture_fetch, clock=lambda:stamp(2026,12,9), zone=lambda:"Europe/Berlin"))
    live={'clock':'12:34','date':'Субота','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.resize(768,1024)
    from keyboard_bridge import attach_keyboard
    keyboard_bridge=attach_keyboard(view)
    view.setInitialProperties({'settings':filtered,'live':live,'screenName':'apps','asyncAssets':False,
                               'programModel':model,'programTiles':list(TILES)})
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status() == QQuickView.Status.Ready, view.errors()
        with ThreadPoolExecutor(max_workers=1) as worker:
            exercise(view, model, Launcher(), worker, fake, alerts)
    finally:
        model.stop()
        view.close()
        view.setSource(QUrl())
        app.processEvents()
        delete(view)
    assert not warnings, warnings


app = QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    run(app, tmp)
    if hasattr(os, "timerfd_create") and hasattr(time, "CLOCK_BOOTTIME"):
        model = ProgramsModel(home=Path(tmp), sound=False)
        try:
            assert model._timer_fd is not None
            model._timer.stop()
            model.timerStart(1)
            until(lambda: model.timerAlert and not model.timerRunning)
        finally:
            model.stop()
            delete(model)
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class ProgramsQmlTests(unittest.TestCase):
    def test_actual_screens_and_loader_lifecycle(self):
        result = subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
          capture_output=True,text=True,timeout=90)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
