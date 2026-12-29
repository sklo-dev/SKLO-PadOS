# SPDX-License-Identifier: GPL-2.0-or-later
"""Review 2 regressions. Real Python models, fake Qt dispatch; no system services."""
from concurrent.futures import Future
from contextlib import redirect_stderr
from io import StringIO
from datetime import datetime, timezone
import importlib.util
from pathlib import Path
import sys
import tempfile
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from threading import Event

from builtin_programs import ProgramError
from local_calendar import CalendarStore, event
from sources import clock_data
from test_programs_model import load_model, callbacks, Object, Signal
from time_client import occurrence_id

UTC=timezone.utc
START=int(datetime(2026,12,10,8,59,50,tzinfo=UTC).timestamp())
ICS=b"BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nSUMMARY:Imported\nDTSTART:20261210T110000Z\nEND:VEVENT\nEND:VCALENDAR\n"

def load_calendar():
    core=ModuleType("PySide6.QtCore")
    core.QObject,core.Signal=Object,Signal
    core.Property=lambda *a,**k:property
    core.Slot=lambda *a,**k:lambda f:f
    core.Qt=SimpleNamespace(ConnectionType=SimpleNamespace(QueuedConnection="queued"))
    spec=importlib.util.spec_from_file_location("review2_calendar",Path(__file__).resolve().parents[1]/"calendar_model.py")
    module=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{"PySide6":ModuleType("PySide6"),"PySide6.QtCore":core}):
        spec.loader.exec_module(module)
    return module

def until(predicate):
    deadline=time.monotonic()+3
    while not predicate():
        slot,args=callbacks.get(timeout=max(0,deadline-time.monotonic()))
        slot(*args)

def clear_callbacks():
    while not callbacks.empty():callbacks.get_nowait()

class CalendarReviewTests(unittest.TestCase):
    def setUp(self):
        clear_callbacks()
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.wall,self.boot=START,100.
        self.module=load_calendar()
        clock=patch.object(self.module,"boottime",lambda:self.boot)
        clock.start()
        self.addCleanup(clock.stop)
        self.presented=[]
        self.notify=Mock(return_value=False)
        self.rows=[event("First","2026-12-10T09:00",reminder=0),
                   event("Second","2026-12-10T09:01",reminder=0)]
        CalendarStore(self.home).save(self.rows)
        self.model=self.module.CalendarModel(home=self.home,zone=lambda:UTC,wall=lambda:self.wall,
                           notify=self.notify,on_reminder=lambda body,sent:self.presented.append((body,sent)))
        self.addCleanup(self.model.stop)
        self.saved=[]
        self.model.eventsSaved.connect(lambda:self.saved.append(self.model.saved_rows))

    def advance(self,seconds):
        self.wall+=seconds
        self.boot+=seconds
        self.model.tick()

    def settle(self):
        until(lambda:self.model._reminder_job is None and not self.model.busy)

    def test_submit_false_advances_and_does_not_repeat(self):
        self.advance(11)
        m=self.model
        self.assertEqual(self.presented,[("First",False)])
        self.assertIn("сервер сповіщень недоступний",m.alert)
        self.assertIsNone(m._pending_reminder)
        self.assertEqual(m._previous,self.wall)
        self.assertEqual(m._rows[0]["last"],START+10)
        self.assertFalse(m.busy)
        self.settle()
        self.assertEqual(m.store.load()[0]["last"],START+10)
        self.assertTrue(self.saved)
        self.advance(1)
        self.notify.assert_called_once_with("First")
        self.advance(60)
        self.settle()
        self.assertEqual(self.presented,[("First",False),("Second",False)])

    def test_no_server_is_also_fallback(self):
        self.model.notify=None
        self.advance(11)
        self.assertEqual(self.presented,[("First",False)])
        self.assertIn("недоступний",self.model.alert)
        self.settle()

    def test_receipt_success_before_last_write(self):
        receipt=Future()
        self.notify.return_value=receipt
        self.advance(11)
        m=self.model
        self.assertIs(m._receipt,receipt)
        self.assertEqual(m.store.load()[0]["last"],0)
        self.assertEqual(self.presented,[])
        self.advance(10)
        self.notify.assert_called_once()
        receipt.set_result(True)
        self.advance(1)
        self.assertEqual(self.presented,[("First",True)])
        self.assertNotIn("недоступний",m.alert)
        self.settle()
        self.assertEqual(m.store.load()[0]["last"],START+10)

    def test_negative_cancelled_and_exception_receipts(self):
        for outcome in ("negative","cancelled","exception"):
            with self.subTest(outcome=outcome):
                m=self.model
                receipt=Future()
                self.notify.reset_mock()
                self.notify.return_value=receipt
                m._rows=m._saved_rows=self.rows
                m._previous,m._boot=START,100.
                m._next_check=None
                self.wall,self.boot=START,100.
                self.presented.clear()
                self.advance(11)
                if outcome=="negative":receipt.set_result(False)
                elif outcome=="cancelled":receipt.cancel()
                else:receipt.set_exception(RuntimeError("fixture"))
                self.advance(1)
                self.assertEqual(self.presented,[("First",False)])
                self.assertIsNone(m._pending_reminder)
                self.assertEqual(m._rows[0]["last"],START+10)
                self.settle()
                self.advance(1)
                self.notify.assert_called_once()

    def test_timeout_unblocks_new_due_and_cancels_queued_receipt(self):
        receipt=Future()
        self.notify.side_effect=[receipt,False]
        self.advance(55) # 09:00:45, within startup/resume window
        self.assertEqual(self.presented,[])
        self.advance(15) # second event is due while receipt is pending
        self.assertEqual(self.presented,[])
        self.advance(15) # deadline at 09:01:15
        self.assertTrue(receipt.cancelled())
        self.assertEqual(self.presented,[("First",False),("Second",False)])
        self.settle()
        self.assertEqual([r["last"] for r in self.model.store.load()],[START+10,START+70])
        self.advance(121)
        self.assertEqual(self.notify.call_count,2)

    def test_timeout_running_receipt_late_success_no_local_duplicate(self):
        receipt=Future()
        self.assertTrue(receipt.set_running_or_notify_cancel())
        self.notify.return_value=receipt
        self.advance(11)
        self.advance(30)
        self.assertFalse(receipt.cancelled())
        self.assertEqual(self.presented,[("First",False)])
        receipt.set_result(True)
        self.advance(1)
        self.settle()
        self.assertEqual(self.presented,[("First",False)])
        self.notify.assert_called_once()

    def test_retry_write_is_silent_and_does_not_redeliver(self):
        m=self.model
        original=m.store.save
        m._error="Помилка редактора"
        with patch.object(m.store,"save",side_effect=OSError("fixture")) as save:
            self.advance(11)
            self.assertFalse(m.busy)
            self.settle()
            self.assertEqual(m.error,"Помилка редактора")
            self.assertEqual(m.saved_rows[0]["last"],0)
            self.assertEqual(m._rows[0]["last"],START+10)
            self.assertEqual(m._retry_write,self.boot+5)
            self.advance(4)
            self.assertEqual(save.call_count,1)
        with patch.object(m.store,"save",wraps=original) as save:
            self.advance(1)
            self.settle()
            save.assert_called_once()
        self.assertEqual(m.error,"Помилка редактора")
        self.assertEqual(m.store.load()[0]["last"],START+10)
        self.assertEqual(self.presented,[("First",False)])
        self.notify.assert_called_once()

    def test_054_last_write_pause_and_recovery(self):
        m=self.model
        stream=StringIO()
        warnings=[]
        m.on_write_warning=warnings.append
        original=m.store.save
        with redirect_stderr(stream):
            with patch.object(m.store,"save",side_effect=OSError("private fixture")) as save:
                self.advance(11)
                self.settle()
                for _ in range(11):
                    self.advance(5)
                    self.settle()
                self.assertEqual(save.call_count,12)
                self.assertEqual(m._write_failures,12)
                self.assertEqual(m._retry_write,float("inf"))
                self.assertEqual(warnings,["Календар: не вдається зберегти стан нагадувань"])
                self.assertEqual(m.reminderWriteWarning,warnings[0])
                # The second reminder is at START+70. It resumes the writer.
                self.advance(1)
                self.settle()
                self.assertEqual(save.call_count,12)
            self.advance(3)
            self.settle()
            self.assertEqual(len(self.presented),2)
            self.assertEqual(m._write_failures,0)
            self.assertEqual(m.reminderWriteWarning,"")
            self.assertEqual(m.store.load()[0]["last"],START+10)
        lines=stream.getvalue().splitlines()
        self.assertEqual(lines,["Календар: не вдалося записати стан нагадувань",
                                "Календар: запис стану нагадувань відновлено"])

    def test_054_calendar_alert_expires_and_exact_open(self):
        m=self.model
        requested=[]
        callbacks=[]
        m.openRequested.connect(lambda *args:requested.append(args))
        m.notify_event=lambda body,callback:(callbacks.append(callback) or True)
        self.advance(11)
        self.settle()
        self.assertEqual(m.alert,"First")
        callbacks[0]()
        self.assertEqual(requested,[(self.rows[0]["id"],"2026-12-10")])
        self.assertEqual(m.openOccurrence(*requested[0])["id"],self.rows[0]["id"])
        self.assertEqual(m.openOccurrence("missing","2026-12-10"),{})
        self.advance(7)
        self.assertEqual(m.alert,"First")
        self.advance(1)
        self.assertEqual(m.alert,"")
        self.assertEqual(self.presented,[("First",True)])
        self.assertEqual(m.store.load()[0]["last"],START+10)

    def test_edit_queued_behind_reminder_write_preserves_last(self):
        m=self.model
        entered,release=Event(),Event()
        original=m.store.save
        def delayed(rows):
            entered.set()
            if not release.wait(3):raise OSError("test deadline")
            original(rows)
        with patch.object(m.store,"save",side_effect=delayed):
            self.advance(11)
            try:
                self.assertTrue(entered.wait(2))
                self.assertFalse(m.busy)
                self.assertTrue(m.saveEvent(self.rows[0]["id"],"Renamed","2026-12-10T09:00",60,"none",0))
                self.assertTrue(m.busy)
            finally:release.set()
            self.settle()
        saved=next(r for r in m.store.load() if r["id"]==self.rows[0]["id"])
        self.assertEqual((saved["title"],saved["last"]),("Renamed",START+10))
        self.assertEqual(m.saved_rows,m._rows)
        self.assertEqual(self.presented,[("First",False)])

    def test_stop_commits_accepted_receipt_without_new_sound(self):
        receipt=Future()
        self.notify.return_value=receipt
        self.advance(11)
        receipt.set_result(True)
        self.model.stop()
        self.assertEqual(self.model.store.load()[0]["last"],START+10)
        self.assertEqual(self.presented,[])
        self.model.stop()

    def test_stop_leaves_unconfirmed_receipt_unconsumed(self):
        receipt=Future()
        self.notify.return_value=receipt
        self.advance(11)
        self.model.stop()
        self.assertTrue(receipt.cancelled())
        self.assertEqual(self.model.store.load()[0]["last"],0)
        self.assertEqual(self.presented,[])

    def test_stop_flushes_failed_last_write(self):
        m=self.model
        with patch.object(m.store,"save",side_effect=OSError("fixture")):
            self.advance(11)
            self.settle()
        self.assertEqual(m.saved_rows[0]["last"],0)
        m.stop()
        self.assertEqual(m.store.load()[0]["last"],START+10)
        self.assertEqual(self.presented,[("First",False)])

    def test_import_relative_and_links(self):
        m=self.model
        directory=self.home/"Downloads"
        directory.mkdir()
        (directory/"a.ics").write_bytes(ICS)
        (self.home/"linked").symlink_to(directory,target_is_directory=True)
        (self.home/"link.ics").symlink_to(directory/"a.ics")
        self.assertEqual(m._read_import(self.home,("Downloads","a.ics")),ICS)
        for parts in (("..","a.ics"),("/tmp/a.ics",),("linked","a.ics"),("link.ics",)):
            with self.subTest(parts=parts),self.assertRaises(ProgramError):
                m._read_import(self.home,parts)
        m.importFile("Downloads/a.ics")
        self.settle()
        self.assertEqual(len(m.store.load()),3)
        m.importFile("~/Downloads/a.ics")
        self.settle()
        self.assertEqual(len(m.store.load()),3)
        for path,word in (("../Downloads/a.ics","домашній"),("Downloads/../Downloads/a.ics","домашній"),
                          ("https://example.invalid/a.ics","домашній"),("/outside/a.ics","домашній"),
                          ("linked/a.ics","посиланням"),("link.ics","посиланням")):
            with self.subTest(path=path):
                m.importFile(path)
                self.settle()
                self.assertIn(word,m.error)
                self.assertEqual(len(m.store.load()),3)

class ProgramsReviewTests(unittest.TestCase):
    def setUp(self):
        clear_callbacks()
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.model=load_model()(home=Path(self.tmp.name),sound=False,wall=lambda:START,
                              countdown_clock=lambda:0.,zone=lambda:UTC)
        self.addCleanup(self.model.stop)

    def test_wake_dirty_during_inflight_rebuilds_saved_calendar(self):
        m=self.model
        m._wake=SimpleNamespace(replace=Mock(),error="")
        m._wake_worker=Mock()
        first,second=Future(),Future()
        m._wake_worker.submit.side_effect=[first,second]
        m._sync_wake(force=True)
        self.assertFalse(m._wake_dirty)
        self.assertEqual(m._wake_worker.submit.call_args.args[1],())
        row=event("Next","2026-12-10T11:00",reminder=0)
        m.calendar._rows=[row]
        m._wake_changed()
        self.assertTrue(m._wake_dirty)
        self.assertEqual(m._wake_worker.submit.call_count,1)
        m.calendar._saved_rows=[row]
        first.set_result(True)
        until(lambda:m._wake_job is second)
        self.assertFalse(m._wake_available)
        due=int(datetime(2026,12,10,11,tzinfo=UTC).timestamp())
        self.assertEqual(m._wake_worker.submit.call_args.args[1],((occurrence_id("c",row["id"],due),due),))
        second.set_result(True)
        until(lambda:m._wake_job is None)
        self.assertTrue(m.wakeAvailable)
        self.assertFalse(m._wake_dirty)
        m._sync_wake()
        self.assertEqual(m._wake_worker.submit.call_count,2)

    def test_three_source_saved_wake_plan(self):
        from reminders_store import new_row, INBOX, empty
        m=self.model
        m._wake=SimpleNamespace(replace=Mock(),error="")
        m._wake_worker=Mock()
        future=Future()
        m._wake_worker.submit.return_value=future
        due=int(datetime(2026,12,10,11,0,tzinfo=UTC).timestamp())
        m._alarm_saved=[dict(id="a"*32,hour=11,minute=0,days=[3],enabled=True,last="")]
        event_row=event("Next","2026-12-10T11:00",reminder=0)
        m.calendar._saved_rows=[event_row]
        row=new_row(INBOX,"Next",when="2026-12-10",at="11:00")
        m.reminders._saved=dict(empty(),rows=[row])
        m.reminders._state=dict(empty(),rows=[new_row(INBOX,"Unsaved",when="2026-12-10",at="10:00")])
        m._sync_wake(force=True)
        entries=m._wake_worker.submit.call_args.args[1]
        self.assertIn((occurrence_id("a","a"*32,due),due),entries)
        self.assertIn((occurrence_id("c",event_row["id"],due),due),entries)
        self.assertEqual([x for x in entries if x[0].startswith("r-")],[(occurrence_id("r",row["id"],due),due)])
        future.set_result(True)
        until(lambda:m._wake_job is None)
        m.reminders._available=False
        m._sync_wake(force=True)
        self.assertEqual(m._wake_worker.submit.call_count,1)
        self.assertFalse(m.wakeAvailable)

    def test_calendar_actual_callback_marks_failure(self):
        m=self.model
        m.calendar.notify=lambda body:False
        row=event("Reminder","2026-12-10T09:00",reminder=0)
        m.calendar._rows=[row]
        m.calendar._pending_reminder=([(row,START+10)],START+11,100.)
        m.calendar._deliver_reminders()
        self.assertIn("сервер сповіщень недоступний",m._clock_alerts["sklo-calendar"])

    def test_crash_exit_retry_cancelled_by_new_alert_and_stop(self):
        m=self.model
        ns=m._present_alert.__func__.__globals__
        process=ns["QProcess"]
        m.sound_enabled=True
        with patch.object(ns["shutil"],"which",return_value="/bin/paplay"),patch.object(Path,"is_file",return_value=True):
            m._present_alert("sklo-calendar","Календар","First",False)
            self.assertEqual(m._sound_attempts,1)
            m._sound_finished(0,process.ExitStatus.CrashExit)
            self.assertTrue(m._sound_retry.running)
            m._present_alert("sklo-calendar","Календар","Second",True)
            self.assertFalse(m._sound_retry.running)
            self.assertEqual(m._sound_attempts,1)
            self.assertEqual(len(m.sound.starts),2)
            m._sound_finished(0,process.ExitStatus.CrashExit)
            self.assertTrue(m._sound_retry.running)
            m.stop()
            self.assertFalse(m._sound_retry.running)
            self.assertIsNone(m._sound_command)

    def test_clock_data_12_hours(self):
        for hour,expected in ((0,"12:04 AM"),(1,"1:04 AM"),(12,"12:04 PM"),(23,"11:04 PM")):
            now=datetime(2026,12,10,hour,4,tzinfo=UTC)
            self.assertEqual(clock_data(now,format24=False)["clock"],expected)
            self.assertEqual(clock_data(now,format24=True)["clock"],f"{hour:02}:04")

if __name__=="__main__":unittest.main()
