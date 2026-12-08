# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise Python controller transitions with fake Qt; not a QML or Qt test."""
import importlib.util
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo


class BoundSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in self.slots:
            slot(*args)


class Signal:
    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, instance, owner):
        if instance is None:
            return self
        return instance.__dict__.setdefault("signal_" + self.name, BoundSignal())


class Timer:
    def __init__(self, parent):
        self.timeout = BoundSignal()
        self.running = False

    def setSingleShot(self, value):
        pass

    def setInterval(self, value):
        self.interval = value

    def start(self, *args):
        self.running = True

    def stop(self):
        self.running = False


class Process:
    ProcessState = SimpleNamespace(NotRunning=0)

    def __init__(self, parent):
        self.finished = BoundSignal()

    def setStandardOutputFile(self, value):
        pass

    setStandardErrorFile = setStandardOutputFile

    @staticmethod
    def nullDevice():
        return "/dev/null"

    def state(self):
        return 0

    def kill(self):
        pass


class Object:
    def __init__(self, parent=None):
        pass


def load_model():
    pyside = ModuleType("PySide6")
    core = ModuleType("PySide6.QtCore")
    core.QObject, core.Signal, core.QTimer, core.QProcess = Object, Signal, Timer, Process
    core.Property = lambda *a, **k: property
    core.Slot = lambda *a, **k: lambda f:f
    spec = importlib.util.spec_from_file_location("fakeqt_programs_model", Path(__file__).resolve().parents[1]/"programs_model.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"PySide6":pyside, "PySide6.QtCore":core}):
        spec.loader.exec_module(module)
    return module.ProgramsModel


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mono = 0.0
        self.wall = 1796623198.0
        self.notifications = []
        self.model = load_model()(home=Path(self.tmp.name), sound=False, notify=self.notify,
                                 monotonic=lambda:self.mono, wall=lambda:self.wall,
                                 zone=lambda:ZoneInfo("Europe/Berlin"))
        self.addCleanup(self.model.stop)

    def notify(self, summary, body):
        self.notifications.append((summary,body))
        return True

    def test_note_flush_on_close_and_reopen(self):
        m = self.model
        self.assertTrue(m.open("sklo-notes"))
        m.newNote()
        ident = m.selectedNote
        m.editNote("Рядок\nТекст")
        self.assertTrue(m._autosave.running)
        with patch.object(m.notes,"save",side_effect=OSError("injected")):
            self.assertFalse(m.close())
            self.assertEqual(m.selectedNote,ident)
            self.assertTrue(m.error)
        self.assertTrue(m.close())
        self.assertEqual(m.notes.load(ident),"Рядок\nТекст")
        self.assertEqual(m.selectedNote,"")
        self.assertTrue(m.open("sklo-notes"))
        self.assertTrue(m.selectNote(ident))
        self.assertEqual(m.noteText,"Рядок\nТекст")

    def test_calculator_state_and_no_unknown_program(self):
        m=self.model
        self.assertFalse(m.open("arbitrary"))
        self.assertTrue(m.open("sklo-calculator"))
        for key in ("2","+","3","="):
            m.calcKey(key)
        self.assertEqual(m.result,"5")
        for key in ("×","4","="):
            m.calcKey(key)
        self.assertEqual(m.result,"20")
        self.assertTrue(m.close())
        self.assertTrue(m.open("sklo-calculator"))
        self.assertEqual([r["result"] for r in m.history],["20","5"])

    def test_timer_in_background_and_one_notification(self):
        m=self.model
        m.open("sklo-clock")
        m.timerStart(2)
        self.assertTrue(m.close())
        self.mono+=3
        self.wall+=3
        m.tick(); m.tick()
        self.assertEqual(self.notifications,[("Таймер","Час вичерпано")])
        self.assertEqual(m.remaining,0)
        self.assertFalse(m.timerRunning)

    def test_alarm_create_toggle_and_delete(self):
        m=self.model
        self.assertTrue(m.alarmSave("",7,30,[0,1.0,2]))
        ident=m.alarms[0]["id"]
        self.assertEqual(m.alarms[0]["days"],[0,1,2])
        self.assertFalse(m.alarmSave(ident,7,30,[1.5]))
        m.alarmToggle(ident)
        self.assertFalse(m.alarms[0]["enabled"])
        self.assertEqual(m.alarms,m.store.load())
        m.alarmDelete(ident)
        self.assertEqual(m.store.load(),[])
