# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise Python controller transitions with fake Qt; not a QML or Qt test."""
import importlib.util
from datetime import datetime
from pathlib import Path
from queue import Queue
import sys
import tempfile
from threading import Event, get_ident
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo


class BoundSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot, connection=None):
        self.slots.append((slot, connection))

    def emit(self, *args):
        for slot, connection in self.slots:
            if connection == "queued":
                callbacks.put((slot, args))
            else:
                slot(*args)


callbacks = Queue()


class Signal:
    def __init__(self, *types):
        pass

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
    core.QSocketNotifier = Object
    core.Qt = SimpleNamespace(ConnectionType=SimpleNamespace(QueuedConnection="queued"))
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
        self.mono = self.boot = 0.0
        self.wall = 1796623198.0
        self.notifications = []
        self.model = load_model()(home=Path(self.tmp.name), sound=False, notify=self.notify,
                                 monotonic=lambda:self.mono, countdown_clock=lambda:self.boot, wall=lambda:self.wall,
                                 zone=lambda:ZoneInfo("Europe/Berlin"))
        self.addCleanup(self.model.stop)

    def notify(self, summary, body):
        self.notifications.append((summary,body))
        return True

    def until(self, condition):
        deadline = time.monotonic() + 3
        while not condition():
            slot, args = callbacks.get(timeout=max(0, deadline - time.monotonic()))
            slot(*args)

    def test_note_flush_on_close_and_reopen(self):
        m = self.model
        closes = []
        m.closeReady.connect(closes.append)
        self.assertTrue(m.open("sklo-notes"))
        m.newNote()
        self.until(lambda: bool(m.selectedNote) and m._note_job is None)
        ident = m.selectedNote
        m.editNote("Рядок\nТекст")
        self.assertTrue(m._autosave.running)
        with patch.object(m.notes,"save",side_effect=OSError("injected")):
            self.assertFalse(m.prepareClose())
            self.until(lambda: closes == [False])
            self.assertEqual(m.selectedNote,ident)
            self.assertTrue(m.error)
        with patch.object(m.notes, "listing", wraps=m.notes.listing) as listing:
            self.assertFalse(m.prepareClose())
            self.until(lambda: closes == [False, True])
            m.close()
            listing.assert_not_called()
        self.assertEqual(m.notes.load(ident),"Рядок\nТекст")
        self.assertEqual(m.selectedNote,"")
        self.assertTrue(m.open("sklo-notes"))
        m.selectNote(ident)
        self.until(lambda: m.selectedNote == ident)
        self.assertEqual(m.noteText,"Рядок\nТекст")

    def test_autosave_uses_worker_and_keeps_new_edits(self):
        m = self.model
        m.open("sklo-notes")
        m.newNote()
        self.until(lambda: bool(m.selectedNote) and m._note_job is None)
        started, finish = Event(), Event()
        threads = []
        save = m.notes.save

        def delayed_save(ident, text):
            threads.append(get_ident())
            started.set()
            if not finish.wait(3):
                raise OSError("test deadline")
            save(ident, text)

        with patch.object(m.notes, "save", delayed_save):
            m.editNote("Перший")
            m.flush()
            try:
                self.assertTrue(started.wait(2))
                self.assertNotEqual(get_ident(), threads[0])
                m.editNote("Другий")
                m.flush()
            finally:
                finish.set()
            self.until(lambda: not m._dirty and m._note_job is None)
        self.assertEqual(threads, [threads[0], threads[0]])
        self.assertEqual(m.notes.load(m.selectedNote), "Другий")

    def test_trash_does_not_require_save(self):
        m = self.model
        m.open("sklo-notes")
        m.newNote()
        self.until(lambda: bool(m.selectedNote) and m._note_job is None)
        ident = m.selectedNote
        m.editNote("Збережене")
        m.flush()
        self.until(lambda: not m._dirty and m._note_job is None)
        m.editNote("Чернетка")
        with patch.object(m.notes, "save", side_effect=OSError("injected")) as save:
            m.trashNote()
            self.until(lambda: not m.selectedNote and m._note_job is None)
            save.assert_not_called()
        trashed, = (m.notes.home / "Документи/Нотатки/.Trash").glob(ident + "-*.txt")
        self.assertEqual(trashed.read_text(), "Збережене")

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
        m.close()
        self.assertTrue(m.open("sklo-calculator"))
        self.assertEqual([r["result"] for r in m.history],["20","5"])
        for _ in range(20):
            m.calcKey("±")
            self.assertEqual(m.expression, "−(20)")
            m.calcKey("±")
            self.assertEqual(m.expression, "20")

    def test_timer_in_background_and_one_notification(self):
        m=self.model
        m.open("sklo-clock")
        m.stopwatchToggle()
        m.timerStart(2)
        m.close()
        self.boot+=3
        self.wall+=3
        m.tick(); m.tick()
        self.assertEqual(self.notifications,[("Таймер","Час вичерпано")])
        self.assertEqual(m.remaining,0)
        self.assertFalse(m.timerRunning)
        self.assertEqual(m.elapsed, 0)
        self.assertTrue(m.lastAlert)
        m.timerStart(5)
        self.assertEqual(m.lastAlert, "")
        self.boot += 5
        m.tick()
        m.timerCancel()
        self.assertEqual(m.lastAlert, "")

    def test_alarm_signals_when_save_fails_and_clears_error_after_retry(self):
        m = self.model
        m.open("sklo-clock")
        now = m.scheduler.zone()
        due = int(self.wall // 60 + 1) * 60
        local = datetime.fromtimestamp(due, now)
        self.assertTrue(m.alarmSave("", local.hour, local.minute, [local.weekday()]))
        self.mono += due - self.wall - 1
        self.wall = due - 1
        m.tick()
        self.mono += 1
        self.wall += 1
        with patch.object(m.store, "save", side_effect=OSError("injected")):
            m.tick()
            m.tick()
        self.assertEqual(self.notifications, [("Будильник", f"{local:%H:%M}")])
        self.assertTrue(m.error)
        m.tick()
        self.assertEqual(len(self.notifications), 1)
        self.assertEqual(m.error, "")
        self.assertEqual(m.store.load(), m.alarms)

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
