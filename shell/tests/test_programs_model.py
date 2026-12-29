# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise Python controller transitions with fake Qt; not a QML or Qt test."""
import importlib.util
from contextlib import redirect_stderr
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from io import StringIO
import json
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
from converter import RateService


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
    ProcessError = SimpleNamespace(FailedToStart=0)
    ExitStatus = SimpleNamespace(NormalExit=0, CrashExit=1)

    def __init__(self, parent):
        self.finished = BoundSignal()
        self.errorOccurred = BoundSignal()
        self.starts = []

    def start(self, command, arguments):
        self.starts.append((command, arguments))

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
    gui = ModuleType("PySide6.QtGui")
    gui.QGuiApplication = Object
    core.QObject, core.Signal, core.QTimer, core.QProcess = Object, Signal, Timer, Process
    core.QSocketNotifier = Object
    core.Qt = SimpleNamespace(ConnectionType=SimpleNamespace(QueuedConnection="queued"))
    core.Property = lambda *a, **k: property
    core.Slot = lambda *a, **k: lambda f:f
    spec = importlib.util.spec_from_file_location("fakeqt_programs_model", Path(__file__).resolve().parents[1]/"programs_model.py")
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"PySide6":pyside, "PySide6.QtCore":core, "PySide6.QtGui":gui}):
        sys.modules.pop("converter_model", None)
        sys.modules.pop("calendar_model", None)
        sys.modules.pop("reminders_model", None)
        spec.loader.exec_module(module)
    return module.ProgramsModel


class ModelTests(unittest.TestCase):
    def setUp(self):
        while not callbacks.empty():
            callbacks.get_nowait()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.mono = self.boot = 0.0
        self.wall = 1796623198.0
        self.notifications = []
        self.model = load_model()(home=Path(self.tmp.name), sound=False, notify=self.notify,
                                 monotonic=lambda:self.mono, countdown_clock=lambda:self.boot, wall=lambda:self.wall,
                                 zone=lambda:ZoneInfo("Europe/Berlin"),
                                 rate_service=RateService(Path(self.tmp.name), fetch=lambda source, day: b"[]", zone=lambda:"Europe/Berlin"))
        self.addCleanup(self.model.stop)
        self.addCleanup(lambda: self.model.converter.worker.shutdown(wait=True))

    def notify(self, summary, body):
        self.notifications.append((summary,body))
        return True

    def until(self, condition):
        deadline = time.monotonic() + 3
        while not condition():
            slot, args = callbacks.get(timeout=max(0, deadline - time.monotonic()))
            slot(*args)

    def create_note(self):
        m = self.model
        m.open("sklo-notes")
        m.newNote()
        self.until(lambda: bool(m.selectedNote) and m._note_job is None)
        return m.selectedNote

    def test_storage_lock_blocks_open_and_clears_rate_memory(self):
        service=self.model.converter.service
        service.record={"sources":{}}
        self.model.converter._rates={"USD":1}
        self.assertFalse(self.model.begin_storage("sklo-calculator"))
        self.assertTrue(self.model.begin_storage("sklo-converter"))
        self.assertFalse(self.model.begin_storage("sklo-notes"))
        self.assertFalse(self.model.open("sklo-converter"))
        self.model.end_storage()
        self.assertIsNone(service.record)
        self.assertEqual(self.model.converter._rates,{})
        self.assertFalse(self.model.begin_storage("sklo-clock"))
        self.assertTrue(self.model.open("sklo-notes"))
        self.assertFalse(self.model.begin_storage("sklo-notes"))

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

    def test_recently_deleted_workflow_042(self):
        m=self.model
        ident=self.create_note()
        m.editNote("Збережений текст");m.flush()
        self.until(lambda:not m._dirty and m._note_job is None)
        m.trashNote()
        self.until(lambda:not m.selectedNote and m._note_job is None)
        m.listTrash()
        self.until(lambda:not m.noteBusy and m._note_job is None)
        self.assertEqual([r["title"] for r in m.trashRows],["Збережений текст"])
        trash_id=m.trashRows[0]["id"]
        m.restoreTrash(trash_id)
        self.until(lambda:not m.noteBusy and m._note_job is None)
        self.assertEqual(m.notes.load(ident),"Збережений текст")
        self.assertEqual(m.trashRows,[])
        m.selectNote(ident);self.until(lambda:m.selectedNote==ident and not m.noteBusy)
        m.trashNote();self.until(lambda:not m.selectedNote and m._note_job is None)
        m.listTrash();self.until(lambda:not m.noteBusy and m._note_job is None)
        m.deleteTrash("unknown")
        self.assertEqual(len(m.trashRows),1)
        m.deleteTrash(m.trashRows[0]["id"])
        self.until(lambda:not m.noteBusy and m._note_job is None)
        self.assertEqual(m.trashRows,[])
        self.assertEqual(m.notes.trash_listing(),[])

    def test_trash_failure_is_logged_when_panel_closes(self):
        m = self.model
        ident = self.create_note()
        closes, log = [], StringIO()
        m.closeReady.connect(closes.append)
        with redirect_stderr(log), patch.object(m.notes, "trash", side_effect=OSError("injected")):
            m.trashNote()
            self.assertFalse(m.prepareClose())
            self.until(lambda: closes == [True])
            m.close()
        self.assertIn("не вдалося перемістити нотатку до кошика", log.getvalue())
        self.assertEqual(m.notes.load(ident), "")

    def test_stop_with_unsubmitted_draft(self):
        m = self.model
        ident = self.create_note()
        m.editNote("Чернетка")
        original_save = m.notes.save
        threads = []

        def save(ident, text):
            threads.append(get_ident())
            original_save(ident, text)

        with patch.object(m.notes, "save", save):
            m.stop()
            m.stop()
        self.assertEqual(m.notes.load(ident), "Чернетка")
        self.assertEqual(len(threads), 1)
        self.assertNotEqual(threads[0], get_ident())

    def test_stop_persists_reverted_text_after_active_save(self):
        m = self.model
        ident = self.create_note()
        started, release = Event(), Event()
        original_save = m.notes.save
        texts = []

        def save(ident, text):
            texts.append(text)
            started.set()
            if not release.wait(3):
                raise OSError("test deadline")
            original_save(ident, text)

        shutdown = m._notes_worker.shutdown

        def release_and_shutdown(**kwargs):
            release.set()
            shutdown(**kwargs)

        with patch.object(m.notes, "save", save), patch.object(m._notes_worker, "shutdown", release_and_shutdown):
            m.editNote("Проміжна версія")
            m.flush()
            self.assertTrue(started.wait(2))
            m.editNote("")
            m.stop()
        self.assertEqual(texts, ["Проміжна версія", ""])
        self.assertEqual(m.notes.load(ident), "")

    def test_stop_waits_for_active_trash_without_saving_draft(self):
        m = self.model
        ident = self.create_note()
        m.editNote("Відкинута чернетка")
        started, release = Event(), Event()
        trash = m.notes.trash
        shutdown = m._notes_worker.shutdown

        def delayed_trash(ident):
            started.set()
            if not release.wait(3):
                raise OSError("test deadline")
            return trash(ident)

        def release_and_shutdown(**kwargs):
            release.set()
            shutdown(**kwargs)

        with (patch.object(m.notes, "trash", delayed_trash),
              patch.object(m.notes, "save", wraps=m.notes.save) as save,
              patch.object(m._notes_worker, "shutdown", release_and_shutdown)):
            m.trashNote()
            self.assertTrue(started.wait(2))
            m.stop()
            save.assert_not_called()
        trashed, = (m.notes.home / "Документи/Нотатки/.Trash").glob(ident + "-*.txt")
        self.assertEqual(trashed.read_text(), "")
        self.assertEqual(m.notes.list(), [])

    def test_stop_saves_draft_when_trash_fails(self):
        m = self.model
        ident = self.create_note()
        m.editNote("Чернетка")
        with redirect_stderr(StringIO()), patch.object(m.notes, "trash", side_effect=OSError("injected")):
            m.trashNoteById(ident)
            m.stop()
        self.assertEqual(m.notes.load(ident), "Чернетка")

    def test_cancel_close_during_active_save_leaves_draft_editable(self):
        m = self.model
        ident = self.create_note()
        started, release = Event(), Event()
        closes = []
        original_save = m.notes.save
        m.closeReady.connect(closes.append)

        def delayed_save(ident, text):
            started.set()
            if not release.wait(3):
                raise OSError("test deadline")
            original_save(ident, text)

        with patch.object(m.notes, "save", delayed_save):
            m.editNote("Перший")
            self.assertFalse(m.prepareClose())
            try:
                self.assertTrue(started.wait(2))
                self.assertTrue(m.noteBusy)
                m.cancelClose()
                self.assertFalse(m.noteBusy)
                self.assertTrue(m._autosave.running)
                m.editNote("Другий")
            finally:
                release.set()
            self.until(lambda: m._note_job is None)
        self.assertEqual(closes, [])
        self.assertEqual(m.selectedNote, ident)
        self.assertEqual(m.noteText, "Другий")
        self.assertEqual(m.notes.load(ident), "Перший")
        m.flush()
        self.until(lambda: not m._dirty)
        self.assertEqual(m.notes.load(ident), "Другий")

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

    def test_existing_alarm_file_survives_three_programs(self):
        home = Path(self.tmp.name)
        rows = [dict(id="f"*32, hour=6, minute=45, days=[0, 2, 4], enabled=False, last="2026-12-07")]
        path = home / ".config/sklo-shell/alarms.json"
        path.parent.mkdir(parents=True, mode=0o700)
        path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
        path.chmod(0o600)
        original, mtime = path.read_bytes(), path.stat().st_mtime_ns
        m = load_model()(home=home, sound=False, monotonic=lambda: self.mono,
                         countdown_clock=lambda: self.boot, wall=lambda: self.wall,
                         zone=lambda: ZoneInfo("Europe/Berlin"))
        try:
            self.assertEqual(m.alarms, rows)
            self.assertFalse(m.open("sklo-clock"))
            for ident in ("sklo-stopwatch", "sklo-timer", "sklo-alarm"):
                with self.subTest(program=ident):
                    self.assertTrue(m.open(ident))
                    m.close()
                    self.assertEqual(m.alarms, rows)
                    self.assertEqual(path.read_bytes(), original)
                    self.assertEqual(path.stat().st_mtime_ns, mtime)
                    self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        finally:
            m.stop()

    def test_timer_in_background_and_one_notification(self):
        m=self.model
        self.assertFalse(m.open("sklo-clock"))
        m.open("sklo-stopwatch")
        m.stopwatchToggle()
        m.close()
        m.open("sklo-timer")
        m.timerStart(2)
        m.close()
        self.boot+=3
        self.wall+=3
        m.tick(); m.tick()
        self.assertEqual(self.notifications,[("Таймер","Час вичерпано")])
        self.assertEqual(m.remaining,0)
        self.assertFalse(m.timerRunning)
        self.assertEqual(m.elapsed, 0)
        self.assertEqual(m.timerAlert, "Таймер: Час вичерпано")
        m.timerStart(5)
        self.assertEqual(m.timerAlert, "")
        self.boot += 5
        m.tick()
        m.timerCancel()
        self.assertEqual(m.timerAlert, "")

    def alarm_due_next_minute(self):
        m = self.model
        due = int(self.wall // 60 + 1) * 60
        local = datetime.fromtimestamp(due, m.scheduler.zone())
        self.assertTrue(m.alarmSave("", local.hour, local.minute, [local.weekday()]))
        self.until(lambda: not m.alarmSaving)
        self.mono += due - self.wall - 1
        self.wall = due - 1
        m.tick()
        return local

    def advance_alarm(self, delta):
        self.mono += delta
        self.wall += delta
        self.model.tick()

    def test_timer_and_alarm_keep_independent_messages(self):
        m = self.model
        local = self.alarm_due_next_minute()
        m.timerStart(1)
        self.boot += 1
        self.advance_alarm(1)
        self.until(lambda: not m.alarmSaving)
        alarm = f"Будильник: {local:%H:%M}"
        self.assertEqual(m.timerAlert, "Таймер: Час вичерпано")
        self.assertEqual(m.alarmAlert, alarm)
        self.assertEqual(self.notifications, [("Таймер", "Час вичерпано"), ("Будильник", f"{local:%H:%M}")])
        m.timerStart(1)
        self.assertEqual(m.timerAlert, "")
        self.assertEqual(m.alarmAlert, alarm)
        self.boot += 1
        m.tick()
        self.assertEqual(m.timerAlert, "Таймер: Час вичерпано")
        self.assertEqual(m.alarmAlert, alarm)
        m.timerCancel()
        self.assertEqual(m.timerAlert, "")
        self.assertEqual(m.alarmAlert, alarm)

    def test_alarm_signals_once_and_retries_with_bounded_backoff(self):
        m = self.model
        m.open("sklo-alarm")
        local = self.alarm_due_next_minute()
        attempts = []

        def fail_save(rows,**session):
            attempts.append(get_ident())
            raise OSError("injected")

        with patch.object(m.store, "save", fail_save):
            self.advance_alarm(1)
            self.until(lambda: not m.alarmSaving)
            for count, delay in enumerate((1, 2, 4, 8, 16, 32, 60), 1):
                with self.subTest(delay=delay):
                    self.advance_alarm(delay - .25)
                    self.assertFalse(m.alarmSaving)
                    self.assertEqual(len(attempts), count)
                    self.advance_alarm(.25)
                    self.assertTrue(m.alarmSaving)
                    m.tick()
                    self.until(lambda: not m.alarmSaving)
                    self.assertEqual(len(attempts), count + 1)
            self.advance_alarm(59)
            self.assertFalse(m.alarmSaving)
        self.assertEqual(len(set(attempts)), 1)
        self.assertNotEqual(attempts[0], get_ident())
        self.assertEqual(self.notifications, [("Будильник", f"{local:%H:%M}")])
        self.assertTrue(m.error)
        self.advance_alarm(1)
        self.until(lambda: not m.alarmSaving)
        self.assertEqual(len(self.notifications), 1)
        self.assertEqual(m.error, "")
        self.assertEqual(m.store.load(), m.alarms)
        self.assertEqual(m._alarm_delay, 1)

    def test_061b1_each_occurrence_has_own_write_timeout(self):
        m=self.model
        m._ring.clock=lambda:self.mono
        local=self.alarm_due_next_minute()
        from datetime import timedelta
        second=local+timedelta(minutes=1)
        self.assertTrue(m.alarmSave("",second.hour,second.minute,[second.weekday()]))
        self.until(lambda:not m.alarmSaving)
        self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        first=m.ringingAlarm["occurrence"]
        self.assertEqual(len(self.notifications),1)
        original=m.store.save
        entered,release=Event(),Event()
        def delayed(rows,**session):
            entered.set()
            assert release.wait(5)
            return original(rows,**session)
        with patch.object(m.store,"save",side_effect=delayed):
            try:
                self.advance_alarm(60)
                self.assertTrue(entered.wait(2))
                self.assertEqual(m.ringingAlarm["occurrence"],first)
                self.assertEqual(len(self.notifications),1)
                self.assertFalse(m.alarm_error)
                self.advance_alarm(1)
                self.assertEqual(len(self.notifications),1)
                self.advance_alarm(1)
                self.assertEqual(len(self.notifications),2)
                self.assertIn("Не підтверджено",m.alarm_error)
            finally:release.set()
            self.until(lambda:not m.alarmSaving)
        self.assertFalse(m.alarm_error)
        self.assertEqual(len(self.notifications),2)

    def test_061b1_shutdown_pins_active_occurrence_in_full_ledger(self):
        from time_client import occurrence_id
        m=self.model
        m._ring.clock=lambda:self.mono
        self.alarm_due_next_minute()
        self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        key=m.ringingAlarm["occurrence"]
        row=m.scheduler.rows[0]
        stamp=m.ringingAlarm["utc"]
        m.scheduler.delivered=[occurrence_id("a",row["id"],stamp+i*60) for i in range(1,4097)]
        self.assertNotIn(key,m.scheduler.delivered)
        expected=m._alarm_session_snapshot()
        self.assertEqual(len(expected[1]),4096)
        self.assertIn(key,expected[1])
        # Drop the pin again, then exercise the actual stop writer.
        m.scheduler.delivered=[occurrence_id("a",row["id"],stamp+i*60) for i in range(1,4097)]
        m.stop()
        _,rings,delivered=m.store.load_session()
        self.assertEqual((rings,delivered),expected)
        self.assertEqual(len(delivered),4096)
        self.assertIn(key,delivered)

    def test_alarm_due_during_edit_is_preserved_in_followup_write(self):
        m = self.model
        local = self.alarm_due_next_minute()
        ident = m.alarms[0]["id"]
        started, release = Event(), Event()
        original_save = m.store.save
        snapshots = []

        def save(rows,**session):
            snapshots.append(rows)
            started.set()
            if not release.wait(3):
                raise OSError("test deadline")
            original_save(rows,**session)

        with patch.object(m.store, "save", save):
            m.alarmToggle(ident)
            try:
                self.assertTrue(started.wait(2))
                self.advance_alarm(1)
                self.assertTrue(m.alarmSaving)
                self.assertEqual(self.notifications, []) # no signal before durable commit
            finally:
                release.set()
            self.until(lambda: not m.alarmSaving)
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(self.notifications,[("Будильник",f"{local:%H:%M}")])
        self.assertEqual(snapshots[0][0]["last"], "")
        self.assertEqual(m.alarms[0]["last"], local.date().isoformat())
        self.assertFalse(m.alarms[0]["enabled"])
        self.assertEqual(m.store.load(), m.alarms)

    def test_061b_edit_other_alarm_cannot_skip_due_tick(self):
        m=self.model
        local=self.alarm_due_next_minute()
        m.tick()
        self.wall+=1;self.mono+=1
        self.assertTrue(m.alarmSave("",23,59,list(range(7))))
        self.until(lambda:not m.alarmSaving)
        m.tick()
        self.until(lambda:not m.alarmSaving)
        self.assertEqual(len(self.notifications),1)
        self.assertEqual(m.ringingAlarm["hour"],local.hour)
        self.assertEqual(m.ringingAlarm["minute"],local.minute)

    def test_061b_dismiss_requires_own_delivered_id(self):
        m=self.model
        self.alarm_due_next_minute()
        from threading import Event
        entered,release=Event(),Event()
        original=m.store.save
        def delayed(rows,**session):
            entered.set()
            assert release.wait(3)
            return original(rows,**session)
        with patch.object(m.store,"save",side_effect=delayed):
            self.assertTrue(m.alarmSave("",23,59,list(range(7))))
            try:
                self.assertTrue(entered.wait(2))
                self.advance_alarm(1)
                self.assertTrue(m.ringing)
                key=m.ringingAlarm["occurrence"]
                m.dismissAlarm()
                self.assertTrue(m.dismissPending)
                self.assertNotIn(key,m._alarm_job[-1])
            finally:release.set()
            # Process the preceding acknowledgment directly, not the next one.
            first=m._alarm_job[0];first.result(timeout=3)
            m._complete_alarm_write(first)
            self.assertTrue(m.dismissPending)
            self.assertTrue(m.ringing)
            self.assertIn(key,m._alarm_job[-1])
            self.until(lambda:not m.alarmSaving and not m.dismissPending)
            self.assertFalse(m.ringing)

    def test_alarm_create_toggle_and_delete(self):
        m=self.model
        self.assertTrue(m.alarmSave("",7,30,[0,1.0,2]))
        self.until(lambda: not m.alarmSaving)
        ident=m.alarms[0]["id"]
        self.assertEqual(m.alarms[0]["days"],[0,1,2])
        self.assertFalse(m.alarmSave(ident,7,30,[1.5]))
        m.alarmToggle(ident)
        self.until(lambda: not m.alarmSaving)
        self.assertFalse(m.alarms[0]["enabled"])
        self.assertEqual(m.alarms,m.store.load())
        m.alarmDelete(ident)
        self.until(lambda: not m.alarmSaving)
        self.assertEqual(m.store.load(),[])

    def test_alarm_edit_error_stays_with_clock_after_closing_it(self):
        m = self.model
        m.open("sklo-alarm")
        with patch.object(m.store, "save", side_effect=OSError("injected")):
            self.assertTrue(m.alarmSave("", 7, 30, [0]))
            m.close()
            self.create_note()
            self.until(lambda: not m.alarmSaving)
        self.assertEqual(m.error, "")
        self.assertEqual(m.alarms, [])
        m.close()
        m.open("sklo-alarm")
        self.assertIn("Не вдалося зберегти зміни будильника", m.error)

    def test_snooze_persists_and_waits_for_exact_rtc_plan(self):
        m=self.model
        self.alarm_due_next_minute()
        self.advance_alarm(1)
        self.until(lambda: not m.alarmSaving)
        self.assertTrue(m.ringing)
        ident=m.ringingAlarm["id"]
        class Wake:
            available=True
            error=""
            status=None
            def replace(self, entries):
                self.status={"alarms":[dict(id=i,utc=t) for i,t in entries]}
                return True
        m._wake=Wake()
        m._wake_worker=ThreadPoolExecutor(max_workers=1)
        expected=int(self.wall)+540
        m.silenceAlarm()
        self.assertTrue(m.ringMuted and m.ringing)
        m.snoozeAlarm()
        self.assertTrue(m.snoozePending and m.ringing)
        self.until(lambda:not m.snoozePending and not m.alarmSaving)
        self.assertFalse(m.ringing)
        self.assertEqual(m.store.load()[0]["snooze_until"],expected)
        self.assertEqual(m.store.load()[0]["snooze_count"],1)
        from time_client import occurrence_id
        self.assertIn(dict(id=occurrence_id("a",ident,expected),utc=expected),m._wake.status["alarms"])
        self.assertIn("RTC підтверджено",m.alarmAlert)
        for _ in range(18):
            self.advance_alarm(30)
        self.until(lambda:not m.alarmSaving and m._wake_job is None)
        self.assertTrue(m.ringing)
        self.assertEqual(m.ringingAlarm["snooze_count"],1)
        self.assertEqual(m.store.load()[0]["snooze_until"],0)
        m.dismissAlarm()
        self.until(lambda:not m.alarmSaving and not m.dismissPending)
        self.assertFalse(m.ringing)

    def test_061b_new_occurrence_while_snooze_waits_for_rtc(self):
        m=self.model;m._ring.clock=lambda:self.mono
        self.alarm_due_next_minute();self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        first=m.ringingAlarm["occurrence"]
        class Wake:
            available=True;error="";status={}
            def replace(self,entries):return True
        m._wake=Wake()
        # Hold RTC acknowledgment until the next regular occurrence is detected.
        with patch.object(m,"_wake_changed"),patch.object(m,"_sync_wake"):
            m.snoozeAlarm()
            self.until(lambda:not m.alarmSaving)
            self.assertTrue(m.snoozePending)
            self.wall+=7*86400;self.mono+=1
            m.tick();self.until(lambda:not m.alarmSaving)
            self.assertEqual(len(m._ring.queue),2)
            second=m._ring.queue[1][0]["occurrence"]
            self.assertNotEqual(first,second)
            self.assertEqual([x["occurrence"] for x in m.store.load_session()[1]],[second])
            m._complete_snooze(False)
            self.assertEqual(m.ringingAlarm["occurrence"],second)
        m._wake=None

    def test_snooze_storage_failure_keeps_ring_actionable(self):
        m=self.model
        self.alarm_due_next_minute()
        self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        with patch.object(m.store,"save",side_effect=OSError("test")):
            m.snoozeAlarm()
            self.until(lambda:not m.alarmSaving)
        self.assertTrue(m.ringing)
        self.assertFalse(m.snoozePending)
        self.assertIn("Не вдалося зберегти відкладення",m.ringAudioError)
        m.dismissAlarm()
        self.until(lambda:not m.alarmSaving and not m.dismissPending)
        self.assertFalse(m.ringing)

    def test_061_ring_survives_restart_at_10s_then_dismissed_once(self):
        m=self.model
        m._ring.clock=lambda:self.mono
        self.alarm_due_next_minute();self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        saved=m.store.load_session()
        self.assertEqual(len(saved[1]),1)
        ident=saved[1][0]["occurrence"]
        self.assertIn(ident,saved[2])
        self.assertTrue(m.ringing)
        # Discard the model without calling dismissal. The persistent file
        # alone is the restart input; stop must leave the active ring intact.
        m.stop()
        self.wall+=10;self.mono+=10
        cls=load_model()
        restarted=cls(home=Path(self.tmp.name),sound=False,notify=self.notify,
                      monotonic=lambda:self.mono,wall=lambda:self.wall,countdown_clock=lambda:self.boot,
                      zone=lambda:ZoneInfo("Europe/Berlin"),alarm_clock=lambda:self.mono)
        self.addCleanup(restarted.stop)
        self.assertTrue(restarted.ringing)
        self.assertEqual(restarted.ringingAlarm["occurrence"],ident)
        self.assertEqual(restarted._ring.clock()-restarted._ring.started,10)
        self.assertEqual(len(self.notifications),1)
        restarted.dismissAlarm()
        self.until(lambda:not restarted.alarmSaving and not restarted.dismissPending)
        self.assertFalse(restarted.ringing)
        self.assertEqual(restarted.store.load_session()[1],[])
        restarted.stop()
        again=cls(home=Path(self.tmp.name),sound=False,wall=lambda:self.wall,
                  monotonic=lambda:self.mono,zone=lambda:ZoneInfo("Europe/Berlin"),countdown_clock=lambda:self.boot)
        self.addCleanup(again.stop)
        self.assertFalse(again.ringing)
        again.tick();self.assertFalse(again.ringing)

    def test_061_restart_after_700s_only_missed_notice(self):
        m=self.model
        m._ring.clock=lambda:self.mono
        self.alarm_due_next_minute();self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        self.assertTrue(m.ringing)
        m.stop()
        self.wall+=700;self.mono+=700
        restarted=load_model()(home=Path(self.tmp.name),sound=False,notify=self.notify,
             wall=lambda:self.wall,monotonic=lambda:self.mono,zone=lambda:ZoneInfo("Europe/Berlin"),countdown_clock=lambda:self.boot,alarm_clock=lambda:self.mono)
        self.addCleanup(restarted.stop)
        self.assertFalse(restarted.ringing)
        self.until(lambda:not restarted.alarmSaving)
        self.assertTrue(self.notifications[-1][1].startswith("Пропущений будильник"))
        self.assertEqual(restarted.store.load_session()[1],[])
        self.assertEqual(len(self.notifications),2)

    def test_ringing_deadline_sends_missed_notice(self):
        m=self.model
        m._ring.clock=lambda:self.mono
        self.alarm_due_next_minute()
        self.advance_alarm(1)
        self.until(lambda:not m.alarmSaving)
        self.mono+=600
        m._alarm_audio_tick()
        self.assertFalse(m.ringing)
        self.assertFalse(m._alarm_audio_timer.running)
        self.until(lambda:not m.alarmSaving)
        self.assertTrue(self.notifications[-1][1].startswith("Пропущений будильник"))
