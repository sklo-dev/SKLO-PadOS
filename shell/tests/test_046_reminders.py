# SPDX-License-Identifier: GPL-2.0-or-later
"""046: durable reminders, recurrence, trusted actions and combined RTC limits."""
from datetime import datetime, timezone
from pathlib import Path
import os
import stat
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo
from builtin_programs import ProgramError
from reminders_store import (RemindersStore, INBOX, empty, new_row, validate, due_stamp,
                             complete, notice_action, due_rows, wake_entries, scan_window,
                             view_rows, list_rows)
from time_client import WakeAdapter, occurrence_id
from notification_store import Store

UTC=timezone.utc
BERLIN=ZoneInfo("Europe/Berlin")


def utc(value,zone=UTC):
    return int(datetime.fromisoformat(value).replace(tzinfo=zone).timestamp())


def state(*rows):
    return dict(empty(),rows=list(rows))


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home=Path(tmp.name)
        self.store=RemindersStore(self.home)
        self.path=self.home/".local/share/sklo-reminders/reminders.json"

    def test_roundtrip_modes(self):
        self.assertEqual(self.store.load(),empty())
        data=state(new_row(INBOX,"Робота","Рядок\nТекст","2026-12-12","09:15","weekly",3))
        self.store.save(data)
        self.assertEqual(self.store.load(),data)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode),0o700)

    def test_bad_rows_and_lists(self):
        row=new_row(INBOX,"Task")
        for change in (dict(title=""),dict(priority=True),dict(priority=4),dict(date="2026-02-30"),
                       dict(repeat="weekly"),dict(time="09:00"),dict(list="1"*32),
                       dict(note="a"*2049),dict(rev="../x"),dict(done=True,snooze=123)):
            with self.subTest(change=change),self.assertRaises(ValueError):
                self.store.save(state(dict(row,**change)))
        for data in (state(row,row),dict(empty(),lists=[]),
                     dict(empty(),lists=empty()["lists"]+[dict(id="1"*32,name="нагадування")]),
                     dict(empty(),date_time="25:00")):
            with self.assertRaises(ValueError):self.store.save(data)
        self.assertFalse(self.path.exists())

    def test_bounds(self):
        for data in (state(*(new_row(INBOX,"Task") for _ in range(257))),
                     dict(empty(),lists=empty()["lists"]+[dict(id=f"{i:032x}",name=str(i)) for i in range(1,33)]),
                     state(*(new_row(INBOX,"Task","я"*2048) for _ in range(130)))):
            with self.assertRaises(ValueError):self.store.save(data)
        self.assertFalse(self.path.exists())

    def test_corruption_and_atomic_failure(self):
        data=state(new_row(INBOX,"First"))
        self.store.save(data)
        before=self.path.read_bytes()
        with patch("builtin_programs.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError):self.store.save(state(new_row(INBOX,"Second")))
        self.assertEqual(self.path.read_bytes(),before)
        self.assertFalse(list(self.path.parent.glob(".tmp-*")))
        for raw in (b'{',b'{"lists":[],"lists":[],"rows":[],"date_time":"09:00"}',b'x'*(512*1024+1)):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError):self.store.load()
            self.assertEqual(self.path.read_bytes(),raw)

    def test_links_rejected(self):
        self.store.save(empty())
        target=self.home/"target"
        target.write_bytes(self.path.read_bytes());target.chmod(0o600)
        self.path.unlink();self.path.symlink_to(target)
        with self.assertRaises(OSError):self.store.load()
        with self.assertRaises(ValueError):self.store.save(empty())
        self.path.unlink();os.link(target,self.path)
        with self.assertRaises(ValueError):self.store.load()
        with self.assertRaises(ValueError):self.store.save(empty())


class ScheduleTests(unittest.TestCase):
    def test_date_only_and_override(self):
        row=new_row(INBOX,"Task",when="2026-12-12")
        self.assertEqual(due_stamp(row,BERLIN,"09:00"),utc("2026-12-12T09:00",BERLIN))
        self.assertEqual(due_stamp(row,BERLIN,"10:30"),utc("2026-12-12T10:30",BERLIN))
        self.assertIsNone(due_stamp(new_row(INBOX,"No date"),BERLIN,"09:00"))

    def test_recurrence_anchor_and_completion(self):
        for repeat,day,next_day in (("daily","2026-12-12","2026-12-13"),
            ("weekly","2026-12-12","2026-12-19"),("monthly","2026-01-31","2026-03-31"),
            ("yearly","2028-02-29","2032-02-29")):
            row=new_row(INBOX,"Task",when=day,at="09:00",repeat=repeat)
            advanced=complete(row,UTC,"09:00",utc(day+"T09:01"))
            self.assertEqual(advanced["date"],next_day)
            self.assertEqual(advanced["anchor"],day)
            self.assertFalse(advanced["done"])
            self.assertNotEqual(advanced["rev"],row["rev"])
            validate(state(advanced))
        row=new_row(INBOX,"Task",when="2026-12-01",at="09:00",repeat="daily")
        self.assertEqual(complete(row,UTC,"09:00",utc("2026-12-12T10:00"))["date"],"2026-12-13")
        row=new_row(INBOX,"Unscheduled")
        self.assertTrue(complete(row,UTC,"09:00",0)["done"])
        self.assertFalse(complete(complete(row,UTC,"09:00",0),UTC,"09:00",0)["done"])

    def test_dst_gap_fold(self):
        gap=new_row(INBOX,"Gap",when="2026-03-29",at="02:30",repeat="daily")
        self.assertEqual(due_stamp(gap,BERLIN,"09:00"),utc("2026-03-30T02:30",BERLIN))
        self.assertIsNone(due_stamp(dict(gap,repeat="none"),BERLIN,"09:00"))
        fold=new_row(INBOX,"Fold",when="2026-10-25",at="02:30")
        stamp=due_stamp(fold,BERLIN,"09:00")
        self.assertEqual(stamp,utc("2026-10-25T00:30"))
        self.assertEqual(len(due_rows(state(fold),stamp-1,stamp+3600,BERLIN)),1)

    def test_smart_lists_and_counts(self):
        now=utc("2026-12-12T12:00")
        old=new_row(INBOX,"Late",when="2026-12-11")
        today=new_row(INBOX,"Today",when="2026-12-12",at="15:00")
        future=new_row(INBOX,"Future",when="2026-12-13")
        undated=new_row(INBOX,"Undated")
        done=dict(new_row(INBOX,"Done",when="2026-12-12"),done=True)
        data=state(old,today,future,undated,done)
        rows=view_rows(data,"today",False,now,UTC)
        self.assertEqual([r["title"] for r in rows],["Late","Today"])
        self.assertTrue(rows[0]["overdue"]);self.assertFalse(rows[1]["overdue"])
        self.assertEqual(len(view_rows(data,"scheduled",False,now,UTC)),3)
        self.assertEqual(len(view_rows(data,"all",True,now,UTC)),5)
        self.assertEqual([r["title"] for r in view_rows(data,"completed",False,now,UTC)],["Done"])
        self.assertEqual({r["id"]:r["count"] for r in list_rows(data,now,UTC)}[INBOX],4)

    def test_actions_and_stale_receipt(self):
        now=utc("2026-12-12T09:00")
        row=dict(new_row(INBOX,"Task",when="2026-12-12",at="09:00"),last=now)
        self.assertEqual(due_rows(state(row),now-1,now+1,UTC),[])
        snoozed=notice_action(row,row["rev"],now,"later",UTC,"09:00",now)
        self.assertEqual(snoozed["snooze"],now+3600)
        self.assertEqual(wake_entries(state(snoozed),now,now+3601,UTC),
                         [(occurrence_id("r",row["id"],now+3600),now+3600)])
        self.assertIsNone(notice_action(snoozed,row["rev"],now,"done",UTC,"09:00",now))
        self.assertIsNone(notice_action(row,row["rev"],now+1,"done",UTC,"09:00",now))
        self.assertTrue(notice_action(row,row["rev"],now,"done",UTC,"09:00",now)["done"])
        self.assertEqual(due_rows(dict(state(row),date_time="12:00"),now,now+14400,UTC),[])

    def test_resume_window_and_clock_jump(self):
        now=utc("2026-12-12T09:00")
        self.assertEqual(scan_window(now-3600,0,now,3600),(now-120,now))
        self.assertEqual(scan_window(now-3600,0,now,1),(now-120,now))
        self.assertEqual(scan_window(now,0,now-1,1),(now-121,now-1))
        rows=[new_row(INBOX,"Old",when="2026-12-12",at="08:57"),
              new_row(INBOX,"Recent",when="2026-12-12",at="08:59")]
        self.assertEqual([r["title"] for r,_ in due_rows(state(*rows),now-120,now,UTC)],["Recent"])

    def test_three_sources_nearest_64_and_foreign_protection(self):
        now=utc("2026-12-12T08:00")
        row=new_row(INBOX,"Task",when="2026-12-12",at="09:00")
        r=wake_entries(state(row),now,now+86400,UTC)[0]
        a=(occurrence_id("a",row["id"],r[1]),r[1])
        c=(occurrence_id("c",row["id"],r[1]),r[1])
        self.assertEqual(len({r[0],a[0],c[0]}),3)
        extras=[(occurrence_id("a",f"{i:032x}",now+7200+i),now+7200+i) for i in range(70)]
        entries=extras+[r,c,a]
        class Client:
            def __init__(self):
                self.rows=[]
                self.calls=[]
            def status(self):
                first=self.rows[0]["utc"] if self.rows else None
                return dict(utc=now,rtc_utc=True,rtc_managed=True,rtc_wake_utc=first,
                            next_wake_utc=first,alarms=self.rows)
            def change_result(self,request):
                self.calls.append(request)
                self.rows=request["alarms"]
                return self.status(),None
        client=Client()
        wake=WakeAdapter(client)
        self.assertTrue(wake.replace(entries))
        self.assertEqual(len(client.rows),64)
        self.assertEqual({x["id"] for x in client.rows[:3]},{a[0],c[0],r[0]})
        self.assertTrue(wake.replace(entries))
        self.assertEqual(len(client.calls),1)
        client.rows=[dict(id="foreign",utc=now+7200)]
        self.assertFalse(wake.replace(entries))
        self.assertEqual(len(client.calls),1)


class NoticeTests(unittest.TestCase):
    def test_trusted_actions_and_untrusted_collision(self):
        actions=[];signals=[]
        store=Store(lambda *args:signals.append(args),clock=lambda:100)
        fields=["done","Виконано","later","Через 1 год"]
        ident=store.notify(":1.1",0,"Нагадування","Task","",fields,0,local_action=actions.append)
        rev=store.snapshot()[1]["revision"]
        self.assertTrue(store.snapshot()[1]["localActions"])
        spoof=store.notify(":1.2",ident,"Нагадування","Fake","",fields,0)
        self.assertNotEqual(spoof,ident)
        self.assertFalse(store.close(ident,sender=":1.2"))
        self.assertFalse(store.ui("activate",ident,"wrong","done"))
        self.assertFalse(store.ui("activate",ident,rev,"default"))
        self.assertFalse(store.ui("activate",ident,rev,"other"))
        spoof_rev=next(r["revision"] for r in store.snapshot()[0] if r["id"]==spoof)
        self.assertTrue(store.ui("activate",spoof,spoof_rev,"done"))
        self.assertEqual(actions,[])
        self.assertTrue(store.ui("activate",ident,rev,"later"))
        self.assertEqual(actions,["later"])
        self.assertFalse(store.ui("activate",ident,rev,"done"))
        self.assertTrue(any(x[:2]==(":1.2","ActionInvoked") for x in signals))


if __name__=="__main__":
    unittest.main()
