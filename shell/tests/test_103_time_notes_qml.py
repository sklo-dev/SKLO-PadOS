# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 2а нового вигляду: час, календар, нагадування й нотатки."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import os
import time
from datetime import datetime,timezone
from pathlib import Path
from PySide6.QtCore import QObject,QPointF,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from builtin_programs import TILES
from programs_model import ProgramsModel
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])
home=Path(os.environ["HOME"])
NOW=datetime(2026,12,17,9,41,tzinfo=timezone.utc).timestamp()
mono=[1000.]
model=ProgramsModel(home=home,sound=False,zone=lambda:timezone.utc,wall=lambda:NOW,
                    monotonic=lambda:mono[0],countdown_clock=lambda:mono[0])
view=QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
bridge=attach_keyboard(view)
live=dict(clock="09:41",date="Четвер, 17 грудня",tone="night",volume=11,bluetooth="on",
          wifi=dict(state="up",arcs=3),battery=dict(state="battery",percent=78,severity="normal"))
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,
    screenName="apps",programModel=model,programTiles=list(TILES),asyncAssets=False))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
view.show()
root=view.rootObject()

def items(parent=None):
    parent=parent or root
    yield parent
    for child in parent.childItems():yield from items(child)

def named(name):
    return [i for i in items() if i.objectName()==name and i.isVisible()]

def wait(predicate,seconds=6):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:QTest.qWait(10)
    assert predicate(),("deadline",warnings)

def one(name):
    wait(lambda:named(name))
    return named(name)[0]

def texts():
    return [str(i.property("text")) for i in items() if i.isVisible() and isinstance(i.property("text"),str)]

def button(label):
    wait(lambda:any(i.property("label")==label and i.isVisible() and i.isEnabled() for i in items()))
    return next(i for i in items() if i.property("label")==label and i.isVisible() and i.isEnabled())

def tap(item):
    point=item.mapToItem(root,QPointF(item.width()/2,item.height()/2)).toPoint()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    QTest.qWait(80)

def click(label):
    tap(button(label))

def targets():
    for item in items():
        if item.isVisible() and item.property("label") is not None and item.property("kind") is not None:
            assert item.width()>=44 and item.height()>=44,(item.property("label"),item.width(),item.height())

def opened(ident,name):
    root.showProgram(ident)
    page=one(name)
    QTest.qWait(150)
    host=page
    while host.parentItem() and not (host.width()==768 and host.mapToItem(root,QPointF()).y()==30):host=host.parentItem()
    assert host.width()==768 and host.mapToItem(root,QPointF()).y()==30,(name,host.width())
    assert not any(i.property("label")=="‹ Назад" and i.isVisible() for i in items()),name
    assert "‹ Назад" not in texts(),name
    targets()
    return page

def closed():
    root.back()
    wait(lambda:root.property("screenName")!="program")

def nested(page,open_it,check):
    open_it()
    wait(check)
    targets()
    root.back()
    wait(lambda:not check())
    assert root.property("screenName")=="program",page.objectName()

# Секундомір: кола, поточне коло, найшвидше й найповільніше, «Продовжити».
page=opened("sklo-stopwatch","stopwatchProgram")
click("Старт")
for step in (5,3,9):
    mono[0]+=step
    model.tick()
    click("Коло")
wait(lambda:len(named("stopwatchLapRow"))==3)
assert "Найшвидше" in texts() and "Найповільніше" in texts()
assert "+00:00:03.0" in texts()
assert one("stopwatchSplit").property("text")=="Коло 4 · 00:00:00.0"
click("Пауза")
assert button("Продовжити")
assert one("stopwatchState").property("text")=="Пауза · Кіл: 3"
click("Скинути")
wait(lambda:not named("stopwatchLapRow"))
assert button("Старт")
closed()

# Таймер: набори, залишок, час завершення, «+1 хв», «Скасувати».
page=opened("sklo-timer","timerProgram")
click("10 хв")
click("Старт")
wait(lambda:model.timerRunning)
assert one("timerRemaining").property("text")=="00:10:00"
assert one("timerFinish").property("text")=="Завершиться о 09:51"
assert model.timerTotal==600
tap(one("timerAddMinute"))
wait(lambda:model.remaining==660)
assert model.timerTotal==660
click("Пауза")
assert one("timerFinish").property("text")=="Відлік призупинено"
tap(one("timerAddMinute"))
wait(lambda:model.remaining==720)
assert not model.timerRunning
click("Продовжити")
wait(lambda:model.timerRunning)
click("Скасувати")
wait(lambda:model.remaining==0)
model.timerStart(86399)
model.timerAddMinute()
assert model.remaining==86399 and model.timerTotal==86399
model.timerCancel()
closed()

# Будильник: найближчий, дні-набори, пробний дзвінок без зміни стану.
page=opened("sklo-alarm","alarmProgram")
assert one("alarmNext").property("text")=="Активних будильників немає"
nested(page,lambda:tap(one("alarmAdd")),lambda:named("alarmEditor"))
tap(one("alarmAdd"))
click("Будні")
assert one("alarmPage").property("days").toVariant()==[0,1,2,3,4]
nested(page,lambda:(one("alarmEditor").setProperty("contentY",
    one("alarmEditor").property("contentHeight")-one("alarmEditor").height()),QTest.qWait(80),
    tap(one("alarmTestEditor"))),lambda:named("alarmTest"))
assert named("alarmEditor") and not model.alarms
tap(one("alarmSave"))
wait(lambda:len(model.alarms)==1 and not model.alarmSaving)
assert one("alarmNext").property("text").startswith("Найближчий о 07:00 · через 21 год 19 хв"),one("alarmNext").property("text")
assert any(t.endswith("Пн Вт Ср Чт Пт") for t in texts())
before=model.alarms
tap(one("alarmTestButton"))
wait(lambda:named("alarmTest"))
assert one("alarmRingTime").property("text")=="07:00" and "Пробний дзвінок" in texts()
tap(one("alarmDismiss"))
wait(lambda:not named("alarmTest"))
tap(one("alarmTestButton"))
tap(one("alarmSnooze"))
wait(lambda:not named("alarmTest"))
assert model.alarms==before and not model.ringing and not model.alarmSaving
tap(one("alarmToggle"))
wait(lambda:not model.alarms[0]["enabled"] and not model.alarmSaving)
wait(lambda:one("alarmNext").property("text")=="Усі будильники вимкнено")
closed()

# Календар: вкладені екрани, тиждень і день на годинній шкалі.
page=opened("sklo-calendar","calendarProgram")
nested(page,lambda:tap(one("calendarAdd")),lambda:named("calendarSave"))
nested(page,lambda:tap(one("calendarImport")),lambda:named("calendarImportPath"))
nested(page,lambda:tap(one("calendarAccountsButton")),lambda:named("caldavStatus"))
for start,title in (("2026-12-17T10:00","Нарада"),("2026-12-17T10:30","Дзвінок"),("2026-12-18T15:00","Лікар")):
    assert model.calendar.saveEvent("",title,start,60,"none",-1)
    wait(lambda:not model.calendar.busy)
click("Тиждень")
wait(lambda:len(named("calendarBlock"))==3)
assert len(named("calendarWeekDay"))==7
lanes={b["title"]:(b["lane"],b["lanes"]) for b in model.calendar.timeline}
assert lanes=={"Нарада":(0,2),"Дзвінок":(1,2),"Лікар":(0,1)},lanes
click("День")
wait(lambda:len(named("calendarBlock"))==2)
nested(page,lambda:tap(named("calendarBlock")[0]),lambda:named("calendarDelete"))
click("Місяць")
wait(lambda:len(named("calendarCell"))==42)
# Клавіатура відкрита: поле й «Зберегти» лишаються видимими.
tap(one("calendarAdd"))
field=one("calendarReminder")
tap(field)
wait(lambda:root.property("keyboardAvailableHeight")<1024)
QTest.qWait(250)
limit=root.property("keyboardAvailableHeight")
for item in (field,one("calendarSave")):
    bottom=item.mapToItem(root,QPointF(0,item.height())).y()
    assert item.isVisible() and bottom<=limit,(item.objectName(),bottom,limit)
for _ in range(2):
    if named("calendarSave"):
        root.back()
        QTest.qWait(150)
wait(lambda:not named("calendarSave"))
closed()

# Нагадування: списки, рядок із видаленням через підтвердження, редактор.
page=opened("sklo-reminders","remindersProgram")
for title in ("Купити хліб","Подзвонити"):
    assert model.reminders.quickAdd(title)
    wait(lambda:not model.reminders.busy)
wait(lambda:len(named("reminderRow"))==2)
assert len(named("reminderList"))>=5
nested(page,lambda:click("+ З деталями"),lambda:named("reminderSave"))
nested(page,lambda:tap(one("reminderNewList")),lambda:named("reminderListSave"))
nested(page,lambda:tap(one("reminderDefaultTimeButton")),lambda:named("reminderDefaultTime"))
nested(page,lambda:tap(named("reminderRowDelete")[0]),lambda:any(t=="Видалити нагадування?" for t in texts()))
assert len(model.reminders.rows)==2
tap(named("reminderRowDelete")[0])
click("Видалити")
wait(lambda:len(model.reminders.rows)==1 and not model.reminders.busy)
closed()

# Нотатки: порожній стан, «Автозбережено», дата, кошик із лічильником.
page=opened("sklo-notes","notesProgram")
wait(lambda:not model.noteBusy)
assert model.trashCount==0 and not model.noteSaved
tap(one("notesEmptyNew"))
wait(lambda:named("notesEditor") and model.selectedNote and model.noteSaved)
assert one("notesSaveState").property("text")=="Автозбережено"
one("notesEditor").setProperty("text","Список\nперший рядок")
assert not model.noteSaved and one("notesSaveState").property("text")=="Зберігається…"
click("Зберегти")
wait(lambda:model.noteSaved and len(named("noteRow"))==1)
wait(lambda:"перший рядок" in texts())
assert one("noteUpdated").property("text")
nested(page,lambda:tap(one("notesTrashButton")),lambda:any(t.startswith("Перемістити до кошика?") for t in texts()))
tap(one("notesTrashButton"))
click("Перемістити")
wait(lambda:model.trashCount==1 and not model.noteBusy)
nested(page,lambda:tap(one("notesTrashFolder")),lambda:named("notesTrashList"))
closed()

assert not warnings,warnings
model.stop()
view.close()
'''


class TimeNotesQmlTests(unittest.TestCase):
    def test_new_look_and_functions(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, HOME=tmp, PYTHONPATH=str(SHELL), PYTHONDONTWRITEBYTECODE="1",
                       QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
            result = subprocess.run([sys.executable, "-c", SCRIPT], env=env, text=True,
                                    capture_output=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
