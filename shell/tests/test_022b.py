# SPDX-License-Identifier: GPL-2.0-or-later
"""Protocol and calendar tests; never touch the real system socket or clock."""
from concurrent.futures import Future
from datetime import datetime, timezone, date
from pathlib import Path
import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo
from builtin_programs import AlarmStore, AlarmScheduler, alarm_occurrences, ProgramError
from time_client import LIMIT, REPLY_LIMIT, TimeClient, TimeError, WakeAdapter, occurrence_id
from local_calendar import CalendarStore, event, instances, reminders, visible_events, import_ics
from time_preferences import TimePrefs, manual_utc, search_zones

NOW=1796820000
BERLIN=ZoneInfo("Europe/Berlin")
UTC=timezone.utc
ICS = ("BEGIN:VCALENDAR\nVERSION:2.0\nBEGIN:VEVENT\nSUMMARY:Imported\n"
       "DTSTART:20260329T023000\nEND:VEVENT\nEND:VCALENDAR\n")

def status(rows=(),managed=False):
    return dict(ntp=True,synchronized=True,timezone="Europe/Berlin",utc=NOW,rtc_utc=True,
                timezone_mode="manual",location_sha256=None,location_current=False,
                next_wake_utc=rows[0]["utc"] if rows else None,
                rtc_wake_utc=rows[0]["utc"] if rows else None,alarms=list(rows),rtc_managed=managed)

def reply(state):
    return json.dumps(state).encode()+b"\n"

class SocketFixture:
    def __init__(self,path,answers):
        self.socket=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        self.socket.bind(str(path));self.socket.listen(4)
        self.socket.settimeout(2)
        self.requests=[];self.answers=answers;self.error=None
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()
    def run(self):
        try:
            for answer in self.answers:
                with self.socket.accept()[0] as peer:
                    peer.settimeout(2)
                    data=bytearray()
                    while True:
                        part=peer.recv(8192)
                        if not part:break
                        data.extend(part)
                    self.requests.append(bytes(data))
                    if answer is None:
                        time.sleep(.15)
                    else:peer.sendall(answer)
        except (OSError,ValueError) as error:self.error=error
    def close(self):
        self.thread.join(3)
        self.socket.close()
        if self.thread.is_alive():raise AssertionError("fixture did not stop")
        if self.error:raise self.error

class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home=Path(self.tmp.name)
        self.sock=self.home/"time.sock"
    def socket_fixture(self,answers,timeout=.5):
        server=SocketFixture(self.sock,answers)
        self.addCleanup(server.close)
        return TimeClient(str(self.sock),timeout=timeout,sleep=lambda _:None),server
    def test_wire_and_busy(self):
        client,server=self.socket_fixture([b"ERR busy\n",reply(status())])
        self.assertTrue(client.status()["rtc_utc"])
        self.assertEqual(server.requests,[b'{"op":"status"}\n']*2)
    def test_timeout(self):
        client,_=self.socket_fixture([None],timeout=.03)
        with self.assertRaises(TimeError) as error:client.status()
        self.assertEqual(error.exception.code,"timeout")
    def test_error_readback(self):
        client,server=self.socket_fixture([b"ERR ntp\n",reply(status())])
        state,error=client.change({"op":"set-time","utc":NOW})
        self.assertTrue(state["ntp"]);self.assertIn("автоматичний",error)
        self.assertEqual(server.requests,[b'{"op":"set-time","utc":1796820000}\n',b'{"op":"status"}\n'])
    def test_invalid_status(self):
        client,_=self.socket_fixture([reply(dict(status(),rtc_utc=1))])
        with self.assertRaises(TimeError):client.status()
    def test_common_rtc_list_and_readback(self):
        entries=[(occurrence_id("a","1"*32,NOW+3600),NOW+3600),
                 (occurrence_id("c","1"*32,NOW+1800),NOW+1800)]
        rows=[dict(id=i,utc=t) for i,t in sorted(entries,key=lambda r:r[1])]
        client,server=self.socket_fixture([reply(status()),b"OK\n",reply(status(rows,True))])
        wake=WakeAdapter(client)
        self.assertTrue(wake.replace(entries))
        self.assertEqual(json.loads(server.requests[1]),dict(op="alarms-set",alarms=rows))
        self.assertNotEqual(entries[0][0],entries[1][0])
        self.assertTrue(wake.available)
    def test_repair_missing_rtc(self):
        entries=[(occurrence_id("a","1"*32,NOW+3600),NOW+3600)]
        rows=[dict(id=i,utc=t) for i,t in entries]
        initial=dict(status(rows,True),rtc_wake_utc=None)
        client,server=self.socket_fixture([reply(initial),b"OK\n",reply(status(rows,True))])
        self.assertTrue(WakeAdapter(client).replace(entries))
        self.assertEqual(json.loads(server.requests[1]),dict(op="alarms-set",alarms=rows))
    def test_refuse_foreign_rtc(self):
        client,server=self.socket_fixture([reply(status([dict(id="external",utc=NOW+600)],True))])
        self.assertFalse(WakeAdapter(client).replace([]))
        self.assertEqual(len(server.requests),1)
    def test_64_limit(self):
        entries=[(occurrence_id("a",str(i),NOW+60+i),NOW+60+i) for i in range(90)]
        rows=[dict(id=i,utc=t) for i,t in entries[:64]]
        client,server=self.socket_fixture([reply(status()),b"OK\n",reply(status(rows,True))])
        close = [(occurrence_id("c", str(i), NOW+3), NOW+3) for i in range(70)]
        self.assertTrue(WakeAdapter(client).replace(entries[::-1]+close))
        self.assertEqual(len(json.loads(server.requests[1])["alarms"]),64)

    def test_refilter_after_range_readback(self):
        soon = (occurrence_id("a", "soon", NOW+8), NOW+8)
        later = (occurrence_id("c", "later", NOW+600), NOW+600)
        rows = [dict(id=later[0], utc=later[1])]
        advanced = dict(status(), utc=NOW+5)
        client, server = self.socket_fixture([
            reply(status()), b"ERR range\n", reply(advanced),
            b"OK\n", reply(dict(status(rows, True), utc=NOW+5)),
        ])
        self.assertTrue(WakeAdapter(client).replace([soon, later]))
        self.assertEqual(len(json.loads(server.requests[1])["alarms"]), 2)
        self.assertEqual(json.loads(server.requests[3])["alarms"], rows)

    def test_dont_disarm_imminent_rtc(self):
        due = NOW+3
        rows = [dict(id=occurrence_id("a", "armed", due), utc=due)]
        client, server = self.socket_fixture([reply(status(rows, True))])
        wake = WakeAdapter(client)
        self.assertTrue(wake.replace([]))
        self.assertTrue(wake.error)
        self.assertEqual(server.requests, [b'{"op":"status"}\n'])

    def test_accept_intermediate_rtc_wake(self):
        due = NOW+40*86400
        ident = occurrence_id("c", "future", due)
        rows = [dict(id=ident, utc=due)]
        intermediate = dict(status(rows, True), rtc_wake_utc=NOW+27*86400)
        client, server = self.socket_fixture([reply(status()), b"OK\n", reply(intermediate)])
        wake = WakeAdapter(client)
        self.assertTrue(wake.replace([(ident, due)]))
        self.assertEqual(wake.status["rtc_wake_utc"], NOW+27*86400)
        self.assertEqual(wake.status["next_wake_utc"], due)
        self.assertEqual(len(server.requests), 3)

    def test_request_limit(self):
        client, server = self.socket_fixture([b"OK\n"])
        request = {"op": "test", "padding": ""}
        request["padding"] = "x" * (LIMIT - len(json.dumps(request, separators=(",", ":")).encode()) - 1)
        self.assertTrue(client.call(request))
        self.assertEqual(len(server.requests[0]), LIMIT)
        request["padding"] += "x"
        with self.assertRaises(TimeError) as error:
            client.call(request)
        self.assertEqual(error.exception.code, "size")
        self.assertEqual(len(server.requests), 1)

    def test_reply_limit(self):
        original = reply(dict(status(), padding=""))
        within = original.replace(b'""', b'"'+b"x"*(REPLY_LIMIT-len(original))+b'"')
        client, server = self.socket_fixture([within, within[:-1]+b" \n"])
        self.assertEqual(len(within), REPLY_LIMIT)
        self.assertEqual(client.status()["utc"], NOW)
        with self.assertRaises(TimeError) as error:
            client.status()
        self.assertEqual(error.exception.code, "protocol")
        self.assertEqual(len(server.requests), 2)
    def test_alarm_dst_and_resume(self):
        row=dict(id="f"*32,hour=2,minute=30,days=[6],enabled=True,last="")
        before=datetime(2026,3,28,12,tzinfo=BERLIN).timestamp()
        stamps=[v for _,v in alarm_occurrences([row],before,BERLIN)]
        self.assertEqual(len(stamps),3)
        self.assertEqual(datetime.fromtimestamp(stamps[0],BERLIN).date(),date(2026,4,5))
        before=datetime(2026,10,24,12,tzinfo=BERLIN).timestamp()
        stamps=[v for _,v in alarm_occurrences([row],before,BERLIN)]
        self.assertEqual(datetime.fromtimestamp(stamps[0],BERLIN).fold,0)
        due=stamps[0]
        store=AlarmStore(self.home);store.save([row])
        wall=[due-100];mono=[100.];boot=[100.]
        sched=AlarmScheduler(store,lambda:BERLIN,wall=lambda:wall[0],
                             monotonic=lambda:mono[0],resume_clock=lambda:boot[0])
        sched.tick()
        wall[0]+=103;boot[0]+=103;mono[0]+=1
        self.assertEqual(len(sched.tick()),1)
        self.assertEqual(sched.tick(),[])
        store.save(sched.rows)
        self.assertEqual(AlarmScheduler(store,lambda:BERLIN,wall=lambda:wall[0],
                         monotonic=lambda:mono[0],resume_clock=lambda:boot[0]).tick(),[])
    def test_clock_jump_catches_recent_alarm_once(self):
        row=dict(id="a"*32,hour=7,minute=0,days=list(range(7)),enabled=True,last="")
        due=datetime(2026,12,10,7,tzinfo=BERLIN).timestamp()
        store=AlarmStore(self.home);store.save([row])
        wall=[due-10];mono=[100.]
        sched=AlarmScheduler(store,lambda:BERLIN,wall=lambda:wall[0],monotonic=lambda:mono[0],resume_clock=lambda:mono[0])
        self.assertEqual(sched.tick(),[])
        wall[0]+=20;mono[0]+=1
        self.assertEqual(len(sched.tick()),1)
        self.assertEqual(sched.tick(),[])
    def test_calendar_store_permissions(self):
        row=event("Зустріч","2026-12-10T09:00",30,"weekly",10)
        store=CalendarStore(self.home);self.assertEqual(store.load(),[])
        store.save([row])
        self.assertEqual(store.load(),[row])
        path=self.home/".local/share/sklo-calendar/events.json"
        self.assertEqual(path.stat().st_mode&0o777,0o600)
        with self.assertRaises(ProgramError):store.save([row,row])
        self.assertEqual(store.load(),[row])
        path.chmod(0o644)
        with self.assertRaises(ProgramError):store.load()
    def test_calendar_repeat_dst_and_reminders(self):
        row=event("Подія","2026-03-22T02:30",30,"weekly",10,"Europe/Berlin")
        lo=datetime(2026,3,21,tzinfo=BERLIN).timestamp()
        hi=datetime(2026,4,12,23,tzinfo=BERLIN).timestamp()
        starts=instances(row,lo,hi,BERLIN)
        self.assertEqual([datetime.fromtimestamp(v,BERLIN).day for v in starts],[22,5,12])
        self.assertEqual([r[1] for r in reminders([row],lo,hi,BERLIN)],[v-600 for v in starts])
        self.assertEqual(len(visible_events([row],date(2026,4,5),1,BERLIN)),1)
        monthly=event("Місяць","2026-01-31T12:00",30,"monthly",-1)
        lo=datetime(2026,1,1,tzinfo=BERLIN).timestamp()
        hi=datetime(2026,4,30,23,tzinfo=BERLIN).timestamp()
        self.assertEqual([datetime.fromtimestamp(v,BERLIN).month for v in instances(monthly,lo,hi,BERLIN)],[1,3])

    def test_leap_year_and_last_reminder(self):
        row = event("Leap", "2024-02-29T12:00", repeat="yearly", reminder=0)
        lo = datetime(2027, 8, 1, tzinfo=UTC).timestamp()
        hi = datetime(2028, 7, 1, tzinfo=UTC).timestamp()
        leap = int(datetime(2028, 2, 29, 12, tzinfo=UTC).timestamp())
        self.assertEqual(instances(row, lo, hi, UTC), [leap])
        self.assertEqual(reminders([dict(row, last=leap)], lo, hi, UTC), [])
        row = dict(row, start="2028-02-29T12:00", repeat="daily", last=leap)
        self.assertEqual(reminders([row], leap-1, leap+86400, UTC, per_event=1)[0][1], leap+86400)
    def test_ics_simple_and_invalid(self):
        text="BEGIN:VCALENDAR\r\nVERSION:2.0\r\nBEGIN:VEVENT\r\nSUMMARY:Hello\\, world\r\nDTSTART;TZID=Europe/Berlin:20261210T090000\r\nDTEND;TZID=Europe/Berlin:20261210T093000\r\nRRULE:FREQ=WEEKLY\r\nEND:VEVENT\r\nEND:VCALENDAR"
        row=import_ics(text.encode(),BERLIN)[0]
        self.assertEqual((row["title"],row["minutes"],row["repeat"],row["zone"],row["reminder"]),("Hello, world",30,"weekly","Europe/Berlin",-1))
        for bad in [text.replace("FREQ=WEEKLY","FREQ=WEEKLY;COUNT=4"),text.replace("Europe/Berlin","Bad/Zone"),
                    text.replace("20261210T093000","20261210T083000"),text.replace("END:VEVENT","END:VALARM"),
                    text.replace("20261210T090000","20260329T023000"),"not a calendar"]:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):import_ics(bad.encode(),BERLIN)

    def test_ics_export_variants_and_rejected_data(self):
        text = ICS.replace("DTSTART:", 'DTSTART;VALUE=DATE-TIME;TZID="Europe/Berlin":')
        text = text.replace("20260329T023000", "20260329T093000")
        text = text.replace("END:VEVENT", "RRULE:BYDAY=SU;FREQ=WEEKLY\nBEGIN:VALARM\nTRIGGER:-PT15M\nEND:VALARM\nEND:VEVENT")
        text = text.replace("BEGIN:VEVENT", "BEGIN:VTIMEZONE\nTZID:Europe/Berlin\nBEGIN:STANDARD\nEND:STANDARD\nEND:VTIMEZONE\nBEGIN:VEVENT")
        row = import_ics((text+"\n\n").encode(), UTC)[0]
        self.assertEqual((row["zone"], row["repeat"], row["reminder"]), ("Europe/Berlin", "weekly", -1))
        self.assertEqual(import_ics(ICS.replace("023000", "023000Z").replace("DTSTART:", "DTSTART;VALUE=DATE-TIME:").encode(), UTC)[0]["zone"], "UTC")
        for data in (
            b"x"*(512*1024+1), ICS.replace("Imported", "Bad\x0bTitle").encode(),
            ICS.replace("Imported", "Bad\x00Title").encode(),
            ICS.replace("END:VEVENT", "STATUS:CANCELLED\nEND:VEVENT").encode(),
            ICS.replace("END:VEVENT", "EXDATE:20260329T023000\nEND:VEVENT").encode(),
            ICS.replace("DTSTART:20260329T023000", "DTSTART;VALUE=DATE:20260329").encode(),
            text.replace("BYDAY=SU", "BYDAY=MO,SU").encode(),
        ):
            with self.subTest(data=data[:100]), self.assertRaises(ProgramError):
                import_ics(data, UTC)
    def test_manual_time_and_display(self):
        self.assertEqual(manual_utc("2026-12-10T08:30","Europe/Berlin"),
                         int(datetime(2026,12,10,7,30,tzinfo=UTC).timestamp()))
        for value in ("2026-03-29T02:30","2026-10-25T02:30","2019-01-01T12:00"):
            with self.assertRaises(ValueError):manual_utc(value,"Europe/Berlin")
        self.assertIn("Europe/Berlin",[r["id"] for r in search_zones("Берлін")])
        prefs=TimePrefs(self.home)
        self.assertTrue(prefs.load()["format24"])
        prefs.save({"format24":False,"style":"compact"})
        self.assertEqual(prefs.load(),{"format24":False,"style":"compact"})
        self.assertEqual((self.home/".config/sklo-shell/time-display.json").stat().st_mode&0o777,0o600)

if __name__=="__main__":unittest.main()
