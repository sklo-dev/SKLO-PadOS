# SPDX-License-Identifier: GPL-2.0-or-later
"""Reminder controller: fake Qt queued signals, real files and writer."""
from concurrent.futures import Future
from datetime import datetime, timezone
from pathlib import Path
from queue import Queue, Empty
from types import ModuleType, SimpleNamespace
from unittest.mock import patch
import importlib.util
import sys
import tempfile
import unittest

from reminders_store import INBOX, RemindersStore, empty, new_row

NOW=int(datetime(2026,12,12,8,tzinfo=timezone.utc).timestamp())


def load_model(queue):
    class Bound:
        def __init__(self):self.slots=[]
        def connect(self,slot,mode=None):self.slots.append((slot,mode))
        def emit(self,*args):
            for slot,mode in self.slots:
                if mode:queue.put((slot,args))
                else:slot(*args)
    class Signal:
        def __init__(self,*args):pass
        def __set_name__(self,owner,name):self.name=name
        def __get__(self,obj,owner):
            if obj is None:return self
            return obj.__dict__.setdefault("_signal_"+self.name,Bound())
    class QObject:
        def __init__(self,parent=None):pass
    core=ModuleType("PySide6.QtCore")
    core.Signal=Signal
    core.QObject=QObject
    core.Property=lambda *a,**k:property
    core.Slot=lambda *a,**k:lambda f:f
    core.Qt=SimpleNamespace(ConnectionType=SimpleNamespace(QueuedConnection=True))
    spec=importlib.util.spec_from_file_location("test_reminders_impl",Path(__file__).resolve().parents[1]/"reminders_model.py")
    mod=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{"PySide6":ModuleType("PySide6"),"PySide6.QtCore":core}):
        spec.loader.exec_module(mod)
    return mod.RemindersModel


class ReminderModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.wall,self.boot=NOW,100.
        self.queue=Queue()
        self.notices=[]
        self.receipts=[]
        self.fallback=[]
        self.statuses=[]
        self.store=RemindersStore(self.home)

    def notify(self,title,body,action):
        future=Future()
        self.notices.append((title,body,action))
        self.receipts.append(future)
        return future

    def model(self,rows=(),**kwargs):
        if rows:self.store.save(dict(empty(),rows=list(rows)))
        cls=load_model(self.queue)
        m=cls(home=self.home,zone=lambda:timezone.utc,wall=lambda:self.wall,
              boot=lambda:self.boot,notify=kwargs.pop("notify",self.notify),
              on_notice=lambda *a:self.fallback.append(a),
              on_status=self.statuses.append,**kwargs)
        self.addCleanup(m.stop)
        return m

    def pump(self):
        fn,args=self.queue.get(timeout=3)
        fn(*args)

    def settle(self,m):
        while m.busy:self.pump()
        while not self.queue.empty():self.pump()

    def advance(self,seconds):
        self.wall+=seconds
        self.boot+=seconds

    def row(self,title="Task",at="09:00"):
        return new_row(INBOX,title,when="2026-12-12",at=at)

    def test_lists_crud_and_quick_add(self):
        m=self.model()
        self.assertTrue(m.saveList("","Home"))
        self.settle(m)
        custom=next(r["id"] for r in m.lists if r["name"]=="Home")
        m.select(custom)
        self.assertTrue(m.quickAdd("Task"))
        self.settle(m)
        ident=m.rows[0]["id"]
        self.assertTrue(m.saveList(custom,"Family"))
        self.settle(m)
        self.assertTrue(m.move(ident,INBOX))
        self.settle(m)
        m.select(INBOX)
        self.assertEqual(len(m.rows),1)
        self.assertTrue(m.move(ident,custom))
        self.settle(m)
        m.select(custom)
        self.assertTrue(m.deleteList(custom))
        self.settle(m)
        self.assertEqual(m.selected,INBOX)
        self.assertEqual(m.rows[0]["id"],ident)
        self.assertFalse(m.deleteList(INBOX))
        self.assertTrue(m.toggle(ident))
        self.settle(m)
        self.assertEqual(m.rows,[])
        m.select("completed")
        self.assertEqual(len(m.rows),1)
        self.assertTrue(m.toggle(ident))
        self.settle(m)
        self.assertTrue(m.setDateTime("10:30"))
        self.settle(m)
        self.assertEqual(self.store.load()["date_time"],"10:30")
        self.assertEqual(self.store.load()["rows"][0]["list"],INBOX)

    def test_061_forward_backward_jump_bounded_and_no_repeat(self):
        self.wall=NOW+3598
        m=self.model([self.row(),self.row("Old","08:00")])
        m.tick()
        self.wall+=8;self.boot+=1
        m.tick()
        self.assertEqual([n[0] for n in self.notices],["Task"])
        self.receipts[0].set_result(True);m.tick();self.settle(m)
        self.wall-=86400;self.boot+=1;m.tick()
        self.wall+=86400;self.boot+=1;m.tick()
        self.assertEqual([n[0] for n in self.notices],["Task"])

    def test_resume_early_action_and_stale_tap(self):
        m=self.model([self.row(),self.row("Old","08:57")])
        self.advance(3600)
        m.tick()
        self.assertEqual([n[0] for n in self.notices],["Task"])
        action=self.notices[0][2]
        action("later")
        self.pump()
        self.assertFalse(m.busy)
        self.receipts[0].set_result(True)
        m.tick()
        self.settle(m)
        row=next(r for r in self.store.load()["rows"] if r["title"]=="Task")
        self.assertEqual(row["snooze"],self.wall+3600)
        self.assertEqual(row["last"],0)
        self.assertTrue(self.statuses)
        self.advance(3600)
        m.tick()
        self.assertEqual(len(self.notices),2)
        self.receipts[1].set_result(True)
        self.notices[1][2]("done")
        self.pump()
        m.tick()
        self.settle(m)
        action("later")
        self.pump()
        self.assertFalse(m.busy)
        row=next(r for r in self.store.load()["rows"] if r["title"]=="Task")
        self.assertTrue(row["done"])

    def test_failed_receipt_write_retries_without_second_notice(self):
        m=self.model([self.row()],notify=lambda *a:False)
        self.advance(3600)
        m.tick()
        with patch.object(m.store,"save",side_effect=OSError("test")):
            m.tick()
            self.settle(m)
        self.assertEqual(len(self.fallback),1)
        self.assertFalse(self.fallback[0][1])
        self.assertTrue(m.error)
        self.assertEqual(m.saved_state["rows"][0]["last"],0)
        self.advance(5)
        m.tick()
        self.settle(m)
        self.assertEqual(len(self.fallback),1)
        self.assertEqual(self.store.load()["rows"][0]["last"],NOW+3600)

    def test_061v1_failed_receipt_writes_pause_and_recover_on_new_receipt(self):
        from contextlib import redirect_stderr
        from io import StringIO
        m=self.model([self.row(),self.row("Second","09:02")],notify=lambda *a:False)
        log=StringIO()
        with redirect_stderr(log):
            with patch.object(m.store,"save",side_effect=OSError("private fixture")) as save:
                self.advance(3600);m.tick();m.tick();self.settle(m)
                self.advance(4);m.tick()
                self.assertEqual(save.call_count,1)
                self.advance(1);m.tick();self.settle(m)
                for _ in range(10):
                    self.advance(5);m.tick();self.settle(m)
                self.assertEqual(save.call_count,12)
                self.assertEqual(m._write_failures,12)
                self.assertEqual(m._retry,float("inf"))
                self.assertTrue(m.error)
                self.advance(60);m.tick();self.settle(m)
                self.assertEqual(save.call_count,12)
                self.assertEqual(len(self.fallback),1)
                self.assertEqual(m.saved_state["rows"][0]["last"],0)
            self.advance(5);m.tick();m.tick();self.settle(m)
            self.assertEqual(len(self.fallback),2)
            self.assertEqual(m._write_failures,0)
            self.assertEqual(m._retry,0)
            self.assertFalse(m.error)
            self.assertEqual([r["last"] for r in self.store.load()["rows"]],[NOW+3600,NOW+3720])
        self.assertEqual(log.getvalue().splitlines(),[
            "Нагадування: не вдалося записати стан нагадувань",
            "Нагадування: запис стану нагадувань відновлено"])

    def test_061v1_paused_receipt_can_recover_by_explicit_edit(self):
        m=self.model([self.row()],notify=lambda *a:False)
        self.advance(3600);m.tick()
        with patch.object(m.store,"save",side_effect=OSError("fixture")) as save:
            m.tick();self.settle(m)
            for _ in range(11):
                self.advance(5);m.tick();self.settle(m)
            self.assertEqual(save.call_count,12)
        self.assertTrue(m.quickAdd("New"));self.settle(m)
        self.assertEqual(m._write_failures,0)
        self.assertEqual(m._retry,0)
        self.assertEqual(m.saved_state["rows"][0]["last"],NOW+3600)
        self.assertEqual(m.saved_state["rows"][1]["title"],"New")

    def test_061v1_paused_receipt_does_not_repeat_write_on_shutdown(self):
        m=self.model([self.row()],notify=lambda *a:False)
        self.advance(3600);m.tick()
        with patch.object(m.store,"save",side_effect=OSError("fixture")) as save:
            m.tick();self.settle(m)
            for _ in range(11):
                self.advance(5);m.tick();self.settle(m)
            m.stop()
            self.assertEqual(save.call_count,12)

    def test_061v1_paused_receipt_preserves_queued_shutdown_action(self):
        m=self.model([self.row()],notify=lambda *a:False)
        self.advance(3600);m.tick()
        with patch.object(m.store,"save",side_effect=OSError("fixture")) as save:
            m.tick();self.settle(m)
            for _ in range(11):
                self.advance(5);m.tick();self.settle(m)
            self.assertEqual(save.call_count,12)
        row=m._state["rows"][0]
        m._actions.append((row["id"],row["rev"],row["last"],"done"))
        m.stop()
        self.assertTrue(self.store.load()["rows"][0]["done"])
        self.assertEqual(m._write_failures,0)

    def test_061b_five_slow_receipts_do_not_expire_detected_rows(self):
        m=self.model([self.row(str(i)) for i in range(5)])
        self.advance(3600);m.tick()
        for i in range(5):
            self.assertEqual(len(self.receipts),i+1)
            self.advance(30)
            self.receipts[i].set_result(True)
            m.tick();self.settle(m);m.tick()
        self.assertEqual(len(self.notices),5)
        self.assertTrue(all(r["last"]==NOW+3600 for r in self.store.load()["rows"]))

    def test_receipt_timeout(self):
        m=self.model([self.row()])
        self.advance(3600)
        m.tick()
        self.advance(31)
        m.tick()
        self.settle(m)
        self.assertTrue(self.receipts[0].cancelled())
        self.assertEqual(self.fallback,[("Task",False)])
        self.assertEqual(self.store.load()["rows"][0]["last"],NOW+3600)

    def test_startup_grace(self):
        self.advance(3630)
        m=self.model([self.row(),self.row("Old","08:57")],startup_grace=True)
        m.tick()
        self.assertEqual([n[0] for n in self.notices],["Task"])

    def test_corruption_does_not_overwrite(self):
        self.store.save(empty())
        path=self.home/".local/share/sklo-reminders/reminders.json"
        path.write_text("{bad")
        m=self.model()
        self.assertFalse(m.available)
        self.assertFalse(m.quickAdd("No"))
        m.stop()
        self.assertEqual(path.read_text(),"{bad")
