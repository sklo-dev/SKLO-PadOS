# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 1а нового вигляду: годинник, смуга стану, Домівка й сітка програм."""
import importlib.util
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
from PySide6.QtCore import QObject,QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from builtin_programs import TILES
from programs_model import ProgramsModel

app=QGuiApplication([])
home=Path(os.environ["HOME"])
NOW=datetime(2026,12,17,9,41,tzinfo=timezone.utc).timestamp()
model=ProgramsModel(home=home,sound=False,zone=lambda:timezone.utc,wall=lambda:NOW)
view=QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
live=dict(clock="09:41",date="Четвер, 17 грудня",tone="night",volume=11,bluetooth="on",
          wifi=dict(state="up",arcs=3),battery=dict(state="battery",percent=78,severity="normal"))
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,
    programModel=model,programTiles=list(TILES),asyncAssets=False))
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
    assert predicate(),"deadline"

def one(name):
    wait(lambda:named(name))
    return named(name)[0]

def tap(item):
    point=item.mapToItem(root,QPointF(item.width()/2,item.height()/2)).toPoint()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    QTest.qWait(80)

def rect(item):
    point=item.mapToItem(root,QPointF())
    return (point.x(),point.y(),item.width(),item.height())

def shot(name):
    folder=os.environ.get("SKLO_SHOTS")
    if folder:
        for tone in ("night","day"):
            root.setProperty("live",{**live,"tone":tone})
            QTest.qWait(250)
            view.grabWindow().save(f"{folder}/{name}-{tone}.png")
        root.setProperty("live",live)
        QTest.qWait(150)

# Empty Home: honest empty states, no folders created by looking.
assert one("statusHint").property("text")=="SKLO"
assert one("homeAlarmTime").property("text")=="Вимкн."
assert one("homeEvents").property("text")=="Вільний день"
assert one("homeDate").property("text")==live["date"]
assert one("homeNewNote") and one("homeOpenCalendar") and not named("homeNote")
assert not (home/"Документи").exists()

tap(one("homeOpenCalendar"))
wait(lambda:root.property("programId")=="sklo-calendar")
root.closeProgram("home")
wait(lambda:root.property("screenName")=="home")
QTest.qWait(100)

# Large and small clock, one shared instance.
def clock():
    large=one("homeClock")
    return large.property("logicalSize"),large.property("font").family(),large.property("weight")
assert clock()==(76,root.findChild(QObject,"homeClock").property("typeface"),700),clock()
assert one("homeClock").property("text")=="09:41"
assert rect(one("homeHub"))[1]==236

# Fill the real models.
assert model.alarmSave("",7,30,list(range(7)))
wait(lambda:not model.alarmSaving)
assert model.calendar.saveEvent("","Нарада","2026-12-17T10:00",60,"none",0)
wait(lambda:not model.calendar.busy)
assert model.calendar.saveEvent("","Завтрашня","2026-12-18T10:00",30,"none",0)
wait(lambda:not model.calendar.busy)
for title in ("Купити хліб","Подзвонити"):
    assert model.reminders.quickAdd(title)
    wait(lambda:not model.reminders.busy)
ident=model.notes.create()
model.notes.save(ident,"Список справ\nперший рядок\nдругий рядок")
model.hub.refresh();model.hub.refreshNotes()
wait(lambda:model.hub.data["noteCount"]==1 and model.hub.data["reminderCount"]==2)
assert model.hub.data["nextAlarm"]=="07:30"
assert [e["title"] for e in model.hub.data["events"]]==["Нарада"]
assert model.hub.data["note"]["title"]=="Список справ"
assert model.hub.data["note"]["preview"]=="перший рядок\nдругий рядок"
wait(lambda:named("homeEvent") and named("homeNote"))
assert one("homeAlarmTime").property("text")=="07:30"
assert one("homeEvents").property("text")=="1 подія сьогодні"
assert len(named("homeReminderDone"))==2
for name in ("homeAlarm","homeReminderDone","homeReminderText","homeTimerToggle","homeTimerPreset",
             "homeNewNote","homeCalendarTitle","homeRemindersTitle","homeTimerTitle","homeNotesTitle"):
    for item in named(name):
        assert item.width()>=44 and item.height()>=44,(name,item.width(),item.height())
dock=one("compactDockPanel")
for name in ("homeCalendar","homeReminders","homeTimer","homeNotes"):
    x,y,w,h=rect(one(name))
    assert x>=24 and x+w<=744.01 and y+h<rect(dock)[1],(name,x,y,w,h)
shot("home-large")

# Completing a reminder from Home.
tap(named("homeReminderDone")[0])
wait(lambda:len(named("homeReminderDone"))==1)

# Quick timer runs on Home and is mirrored in the status strip.
tap(named("homeTimerPreset")[0])
wait(lambda:model.timerRunning)
assert one("homeTimerValue").property("text") in ("05:00","04:59")
wait(lambda:one("statusHint").property("text").startswith("Таймер 04:5"))
tap(one("homeTimerToggle"))
assert not model.timerRunning and model.remaining>0
tap(one("homeTimerReset"))
assert model.remaining==0 and one("statusHint").property("text")=="SKLO"

# Widgets open their programs and Back returns to Home.
def opens(item,app_id):
    tap(item)
    wait(lambda:root.property("screenName")=="program")
    assert root.property("programId")==app_id,root.property("programId")
def home_again():
    root.closeProgram("home")
    wait(lambda:root.property("screenName")=="home")
    QTest.qWait(100)
for name,app_id in (("homeAlarm","sklo-alarm"),("homeCalendarTitle","sklo-calendar"),
                    ("homeRemindersTitle","sklo-reminders"),("homeTimerTitle","sklo-timer")):
    opens(one(name),app_id)
    home_again()
opens(named("homeEvent")[0],"sklo-calendar")
home_again()
opens(one("homeNote"),"sklo-notes")
wait(lambda:model.selectedNote==ident)
home_again()
opens(one("homeNewNote"),"sklo-notes")
wait(lambda:model.selectedNote not in ("",ident))
root.back()
wait(lambda:root.property("screenName")=="home")

# Small clock: less height for the clock, more for the widgets.
bar=one("statusGestureTarget").parentItem()
large_top=rect(one("homeHub"))[1]
root.findChild(QObject,"homePanel").setProperty("clockLarge",False)
bar.setProperty("timePrefs",{"format24":True,"style":"compact"})
QTest.qWait(150)
assert one("homeClock").property("logicalSize")==43
assert rect(one("homeHub"))[1]==148<large_top
assert rect(one("homeNotes"))[3]>300
assert one("homeAlarmTime").property("text")=="07:30"
x,y,w,h=rect(one("homeDate"))
assert x>=0 and x+w<=rect(one("homeEventsInline"))[0]+.01
assert rect(one("homeAlarm"))[0]+rect(one("homeAlarm"))[2]<=768
shot("home-small")

# Status strip in a window: notification count wording and one compact clock.
for count,text in ((1,"1 сповіщення"),(3,"3 сповіщення"),(5,"5 сповіщень"),(12,"12 сповіщень"),(21,"21 сповіщення")):
    bar.setProperty("notificationCount",count)
    assert one("statusHint").property("text")==text
bar.setProperty("notificationCount",0)

# Catalog: four columns, search, clear and the empty answer.
root.setProperty("screenName","apps")
wait(lambda:named("appTile") and named("statusClock") and not named("homeClock"))
tiles=named("appTile")
columns=sorted({round(rect(t)[0]) for t in tiles})
assert len(columns)==4,columns
assert all(t.width()==66 and t.property("framed") and t.property("corner")==16.5 for t in tiles)
labels=named("appLabel")
assert all(l.property("typeface")==one("statusClock").property("typeface") for l in labels)
assert rect(one("searchField"))==(24,52,720,48)
total=len(tiles)
field=one("appsSearch")
field.setProperty("text","кальк")
wait(lambda:len(named("appTile"))==1)
assert named("appLabel")[0].property("text")=="Калькулятор"
tap(one("uiSearchClear"))
wait(lambda:len(named("appTile"))==total)
field.setProperty("text","яяя")
wait(lambda:not named("appTile") and named("appsEmpty"))
assert "яяя" in one("appsEmpty").property("text")
field.setProperty("text","")
shot("apps")

model.stop()
assert not warnings,warnings
view.close()
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class FrameQmlTests(unittest.TestCase):
    def test_clock_home_and_catalog(self):
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([sys.executable, "-c", SCRIPT], cwd=SHELL,
                env={**os.environ, "HOME": home, "QT_QPA_PLATFORM": "offscreen",
                     "QT_QUICK_BACKEND": "software", "QT_SCALE_FACTOR": "1",
                     "QML_DISABLE_DISK_CACHE": "1", "PYTHONDONTWRITEBYTECODE": "1"},
                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)


if __name__ == "__main__":
    unittest.main()
