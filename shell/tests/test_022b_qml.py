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
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from main import load_config,HERE
from builtin_programs import TILES
from programs_model import ProgramsModel
from settings_model import SettingsModel

app=QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    view=QQuickView()
    model=ProgramsModel(view,home=Path(tmp),sound=False,zone=lambda:timezone.utc,
                        wall=lambda:datetime(2026,12,10,8,tzinfo=timezone.utc).timestamp())
    settings=SettingsModel(view,fixture=True)
    live={"clock":"12:34","date":"Четвер","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=load_config(HERE/"config/shell.example.json"),live=live,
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
        assert not warnings,warnings
    finally:
        model.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class CalendarQmlTests(unittest.TestCase):
    def test_calendar_and_date_settings(self):
        result=subprocess.run([sys.executable,"-B","-X","faulthandler","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software","QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
