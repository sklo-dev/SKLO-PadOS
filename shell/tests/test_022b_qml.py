# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual QML pages, isolated home and fixture settings; no real RTC."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from datetime import datetime,timezone
from pathlib import Path
import tempfile,time
from PySide6.QtCore import QUrl,Qt,QObject,Property,Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from main import load_config,HERE
from builtin_programs import TILES
from programs_model import ProgramsModel
from settings_model import SettingsModel
from sources import clock_data

app=QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    view=QQuickView()
    model=ProgramsModel(view,home=Path(tmp),sound=False,zone=lambda:timezone.utc,
                        wall=lambda:datetime(2026,12,10,8,tzinfo=timezone.utc).timestamp())
    settings=SettingsModel(view,fixture=True)
    live={"clock":"12:34","date":"Четвер","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    from keyboard_bridge import attach_keyboard
    keyboard_bridge=attach_keyboard(view)
    view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,
        screenName="apps",programModel=model,programTiles=list(TILES),settingsModel=settings,asyncAssets=False))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    def until(pred):
        end=time.monotonic()+5
        while not pred():
            assert time.monotonic()<end,"deadline"
            QTest.qWait(20)
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show()
        until(view.isExposed)
        root=view.rootObject()
        def items(item):
            yield item
            for child in item.childItems():
                yield from items(child)
        def named(name):
            return next((i for i in items(root) if i.objectName()==name and i.isVisible()),None)
        root.showProgram("sklo-calendar")
        until(lambda:named("calendarProgram"))
        assert len(model.calendar.cells)==42
        assert model.calendar.saveEvent("","Проба","2026-12-10T09:00",30,"weekly",10)
        until(lambda:not model.calendar.busy)
        assert len(model.calendar.events)==1
        model.calendar.show("week","2026-12-10")
        assert len(model.calendar.cells)==7
        model.calendar.show("day","2026-12-10")
        assert len(model.calendar.cells)==0
        root.setProperty("live",dict(live,tone="day"))
        root.back()
        until(lambda:root.property("screenName")=="apps")
        root.showSettings()
        until(lambda:named("settingsPanel"))
        named("settingsPanel").navigate("datetime")
        until(lambda:named("timeSettings"))
        settings.setNtp(False)
        settings.prepareTime("2026-12-10T08:30")
        assert settings.dialog.get("source")=="time"
        settings.respond(False,"")
        settings.setTimeDisplay(False,"compact")
        assert settings.data["timePrefs"]=={"format24":False,"style":"compact"}
        for hour,expected in ((0,"12:04 AM"),(13,"1:04 PM")):
            reading=clock_data(datetime(2026,12,10,hour,4,tzinfo=timezone.utc),format24=False)
            root.setProperty("live",{**live,**reading})
            until(lambda:all(next(i for i in items(root) if i.objectName()==name).property("text")==expected
                             for name in ("statusClock","homeClock")))
        root.back()
        until(lambda:root.property("screenName")=="settings")
        root.back()
        until(lambda:root.property("screenName")=="apps")
        root.showProgram("sklo-calendar")
        until(lambda:named("calendarProgram"))
        # A settings change propagates immediately to every visible time label.
        fixed=datetime(2026,12,10,13,4,tzinfo=timezone.utc)
        def update_clock():
            root.setProperty("live",{**live,**clock_data(fixed,format24=settings.data["timePrefs"]["format24"])})
        settings.dataChanged.connect(update_clock)
        def format_time(label, expected12, expected24):
            settings.openPage("datetime")
            settings.setTimeDisplay(False,"compact")
            update_clock()
            until(lambda:named(label) and expected12 in named(label).property("text"))
            assert named("statusClock").property("text")=="1:04 PM"
            settings.setTimeDisplay(True,"compact")
            until(lambda:named(label) and expected24 in named(label).property("text"))
            assert named("statusClock").property("text")=="13:04"
        format_time("calendarDisplayTime","9:00 AM","09:00")
        ident=model.calendar.events[0]["id"]
        class BusyManager(QObject):
            @Property("QStringList",constant=True)
            def hidden(self):return []
            @Property(bool,constant=True)
            def destructiveBusy(self):return True
            @Slot(str,result=bool)
            def contains(self,ident):return False
        manager=BusyManager(view)
        root.setProperty("appManager",manager)
        assert not named("calendarProgram").property("editor")
        root.openCalendarNotice(ident,"2026-12-10")
        QTest.qWait(50)
        assert not root.property("pendingDockAction")
        assert not named("calendarProgram").property("editor")
        root.setProperty("appManager",None)
        root.openCalendarNotice(ident,"2026-12-10")
        until(lambda:named("calendarProgram").property("editor"))
        assert named("calendarProgram").property("editing")==ident
        root.back()
        model.calendar._alert="Проба · сервер сповіщень недоступний"
        model.calendar.changed.emit()
        until(lambda:named("calendarAlert"))
        assert "недоступний" in named("calendarAlert").property("text")
        root.back()
        until(lambda:root.property("screenName")=="apps")
        assert model.alarmSave("",13,4,[3])
        until(lambda:not model.alarmSaving)
        root.showProgram("sklo-alarm")
        until(lambda:named("alarmDisplayTime"))
        format_time("alarmDisplayTime","1:04 PM","13:04")
        root.back()
        until(lambda:root.property("screenName")=="apps")
        from reminders_store import INBOX
        assert model.reminders.saveReminder("",INBOX,"Task","","2026-12-10","13:04","none",0)
        until(lambda:not model.reminders.busy)
        root.showProgram("sklo-reminders")
        until(lambda:named("reminderDisplayTime"))
        format_time("reminderDisplayTime","1:04 PM","13:04")
        assert not warnings,warnings
    finally:
        model.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''


TIME_SCRIPT=r'''
from datetime import datetime,timezone
from threading import get_ident
from unittest.mock import Mock,patch
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from settings_model import SettingsModel,fixture_state
import time

app=QCoreApplication([])
gui=get_ident()
calls=[]
state=fixture_state()["time"].copy()
state.pop("available")
class Client:
    def status(self):
        calls.append(("worker",get_ident()))
        return dict(state)
    def change(self,request):
        calls.append(("worker",get_ident()))
        if request["op"]=="set-timezone":state["timezone"]=request["zone"]
        if request["op"]=="ntp":state["ntp"]=request["enabled"]
        return dict(state),""
radio=Mock()
radio.snapshot.return_value=fixture_state()["radio"]
model=SettingsModel(radio=radio,power=Mock(),bluez=Mock(),nm=Mock(),bus=Mock(),time_client=Client())
def until(pred):
    end=time.monotonic()+3
    while not pred():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(20)
try:
    with patch("settings_model.time.tzset",side_effect=lambda:calls.append(("tzset",get_ident()))):
        model.openPage("datetime")
        until(lambda:not model.busy and model.data["time"]["available"])
        assert [x for x in calls if x[0]=="tzset"]==[("tzset",gui)],calls
        model.refreshTime()
        until(lambda:not model.busy)
        model.setNtp(False)
        until(lambda:not model.busy and not model.data["time"]["ntp"])
        model.setTimezone("Europe/Berlin")
        until(lambda:not model.busy)
        assert [x for x in calls if x[0]=="tzset"]==[("tzset",gui)],calls
        # A failed status read followed by the same zone is not a zone change.
        from settings_model import EMPTY
        model._update_data({"time":dict(EMPTY["time"])})
        model.refreshTime()
        until(lambda:not model.busy and model.data["time"]["available"])
        assert [x for x in calls if x[0]=="tzset"]==[("tzset",gui)],calls
        model.setTimezone("UTC")
        until(lambda:not model.busy and model.data["time"]["timezone"]=="UTC")
        assert [x for x in calls if x[0]=="tzset"]==[("tzset",gui)]*2,calls
        assert all(t!=gui for kind,t in calls if kind=="worker"),calls
        stamp=datetime(2026,12,10,16,42,tzinfo=timezone.utc).timestamp()
        with patch("settings_model.time.time",return_value=stamp):
            assert model.manualTimeText()=="2026-12-10 16:42"
finally:
    model.stop()
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class CalendarQmlTests(unittest.TestCase):
    def test_calendar_and_date_settings(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software","QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)

    def test_time_worker_and_gui_tzset(self):
        result=subprocess.run([sys.executable,"-B","-c",TIME_SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen"},
            capture_output=True,text=True,timeout=20)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
