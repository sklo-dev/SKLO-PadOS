# SPDX-License-Identifier: GPL-2.0-or-later
"""060: synthetic credentials only; never contact an external service."""
import base64
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timezone
from io import StringIO
from pathlib import Path
import os
import ssl
import stat
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
from caldav_client import (DAV,CAL,APPLE,MAX_XML,Budget,CalDAVError,Client,endpoint,
                           safe_xml,same_origin,transport)
from caldav_events import parse_resources,visible,mark_days
from caldav_cache import Cache
from caldav_service import Service
from local_calendar import CalendarStore,event
from vault_store import VaultStore, VaultError, WrongPassword, libraries
from vault_auth import UnlockThrottle

LOGIN="synthetic-login-060@example.invalid"
SECRET="SYNTHETIC-app-password-060!"
MASTER="Synthetic master password 060!"
BASE="https://calendar.example.invalid"
IDENT="a"*32
UTC=timezone.utc
NOW=int(datetime(2026,12,12,12,tzinfo=UTC).timestamp())


def ics(*events):
    return "BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"+"\r\n".join(events)+"\r\nEND:VCALENDAR\r\n"


def vevent(uid, *lines):
    return "\r\n".join(("BEGIN:VEVENT","UID:"+uid,*lines,"END:VEVENT"))


GOOD=ics(vevent("one","SUMMARY:Перша подія","DTSTART:20261212T140000Z","DTEND:20261212T150000Z"))
ALLDAY=ics(vevent("two","SUMMARY:Відпустка","DTSTART;VALUE=DATE:20261212",
                 "DTEND;VALUE=DATE:20261215","RRULE:FREQ=WEEKLY;COUNT=3",
                 "EXDATE;VALUE=DATE:20261219"))
BAD=ics(vevent("bad","SUMMARY:Пошкоджена","DTSTART;TZID=Unknown/Zone:20261212T120000"))
TZ=ics("BEGIN:VTIMEZONE\r\nTZID:Europe/Berlin\r\nEND:VTIMEZONE",
       vevent("tz","SUMMARY:Час","DTSTART;TZID=Europe/Berlin:20261212T131523",
              "DTEND;TZID=Europe/Berlin:20261212T134523"))
def result(*entries):
    root=ET.Element(DAV+"multistatus")
    for href,props in entries:
        r=ET.SubElement(root,DAV+"response")
        ET.SubElement(r,DAV+"href").text=href
        ps=ET.SubElement(r,DAV+"propstat")
        ET.SubElement(ps,DAV+"status").text="HTTP/1.1 200 OK"
        p=ET.SubElement(ps,DAV+"prop")
        for tag,value in props.items():
            n=ET.SubElement(p,tag)
            if isinstance(value,tuple):
                ET.SubElement(n,value[0],value[1] if len(value)>1 else {})
                if len(value)>2:n[0].text=value[2]
            else:n.text=value
    return ET.tostring(root,encoding="utf-8")


class FakeServer:
    def __init__(self):
        self.resources=[GOOD,ALLDAY,BAD,TZ]
        self.calls=[]
        self.failure=None
        self.report_failure=None
        self.name="Родина"
        self.thread_ids=[]
    def __call__(self,method,url,headers,body,budget):
        self.thread_ids.append(threading.get_ident())
        budget.remaining()
        assert method in ("PROPFIND","REPORT")
        assert headers["Authorization"]=="Basic "+base64.b64encode((LOGIN+":"+SECRET).encode()).decode()
        assert headers["User-Agent"]=="SKLO-Calendar/1"
        assert headers["Accept-Encoding"]=="identity"
        self.calls.append((method,url,headers["Depth"]))
        if self.failure is not None:
            if isinstance(self.failure,Exception):raise self.failure
            return self.failure
        path=url[len(BASE):]
        if path=="/.well-known/caldav":
            return 301,"/dav/",b""
        if path=="/dav/":
            return 207,None,result((path,{DAV+"current-user-principal":(DAV+"href",{},"/principal/")}))
        if path=="/principal/":
            return 207,None,result((path,{CAL+"calendar-home-set":(DAV+"href",{},"/home/")}))
        if path=="/home/":
            assert headers["Depth"]=="1"
            return 207,None,result((path,{DAV+"resourcetype":(DAV+"collection",{})}),
                ("/home/family/",{DAV+"resourcetype":(CAL+"calendar",{}),
                    DAV+"displayname":self.name,APPLE+"calendar-color":"#123456FF",
                    CAL+"supported-calendar-component-set":(CAL+"comp",{"name":"VEVENT"})}),
                ("/home/tasks/",{DAV+"resourcetype":(CAL+"calendar",{}),
                    DAV+"displayname":"Tasks",CAL+"supported-calendar-component-set":(CAL+"comp",{"name":"VTODO"})}))
        if path=="/home/family/" and method=="REPORT":
            if self.report_failure:return self.report_failure
            root=ET.fromstring(body)
            tr=root.find(".//"+CAL+"time-range")
            assert tr is not None and tr.get("start") and tr.get("end")
            return 207,None,result(*[(path+str(i)+".ics",{DAV+"getetag":'"v1"',CAL+"calendar-data":data})
                                    for i,data in enumerate(self.resources)])
        return 404,None,b""


class FakeVault:
    def __init__(self):
        self.db=None
        self.items=[]
        self.locks=0
    def lock(self):self.db=None;self.locks+=1
    def unlock(self,password):
        if password!=MASTER:raise WrongPassword("fixture")
        self.db=object()
    def load_idle(self):return 5
    def caldav_accounts(self):
        if self.db is None:raise VaultError("locked")
        return [dict(a) for a in self.items]
    def add_caldav_account(self,provider,url,login,secret):
        self.items.append(dict(id=IDENT,provider=provider,url=url,login=login,secret=secret))
        return IDENT
    def delete_caldav_account(self,ident):
        self.items=[a for a in self.items if a["id"]!=ident]


class ProtocolTests(unittest.TestCase):
    def client(self,server):
        return Client(BASE+"/",LOGIN,SECRET,Budget(),send=server)
    def test_shared_auth_gate(self):
        gate=UnlockThrottle()
        for i in range(5):
            token=gate.begin(100)
            self.assertIsNotNone(token)
            self.assertIsNone(gate.begin(100))
            gate.finish(token,100,"password")
        self.assertIsNone(gate.begin(104.9))
        token=gate.begin(105)
        gate.finish(token,105,"password")
        self.assertIsNone(gate.begin(114.9))
        token=gate.begin(115)
        gate.finish(token,115,"ok")
        self.assertEqual(gate.failures,0)
        self.assertEqual(gate.retry_at,0)

    def test_discovery_and_report(self):
        server=FakeServer()
        c=self.client(server)
        calendars=c.discover()
        self.assertEqual(len(calendars),1)
        self.assertEqual(calendars[0]["color"],"#123456")
        self.assertEqual(calendars[0]["name"],"Родина")
        self.assertEqual(c.report(calendars[0]["url"],NOW-30*86400,NOW+365*86400),[r.replace("\r\n","\n") for r in server.resources])
        self.assertEqual([x[2] for x in server.calls],["0","0","0","1","1"])
        with self.assertRaises(CalDAVError):c.request("PUT",BASE+"/",b"",0)
    def test_reject_cross_origin_and_http(self):
        for target in ("https://attacker.invalid/","http://calendar.example.invalid/",
                       "https://calendar.example.invalid:444/","//attacker.invalid/"):
            with self.subTest(target=target):
                server=FakeServer();server.failure=(302,target,b"")
                with self.assertRaises(CalDAVError):self.client(server).discover()
                self.assertEqual(len(server.calls),1)
        for url in ("http://example.invalid","https://u:p@example.invalid/",
                    "https://example.invalid/a?token=x","https://example.invalid/a#x",
                    "https://example.invalid/a\nb","https://example.invalid\\@x/"):
            with self.assertRaises(CalDAVError):endpoint(url)
        self.assertEqual(same_origin(BASE+"/a/","../b"),BASE+"/b")
    def test_errors_bounds_and_no_echo(self):
        for failure in ((401,None,b""),(207,None,b"x"*(MAX_XML+1)),TimeoutError(SECRET),
                        (207,None,b'<!DOCTYPE x [<!ENTITY z "secret">]><x>&z;</x>')):
            server=FakeServer();server.failure=failure
            with self.assertRaises(CalDAVError) as caught:self.client(server).discover()
            self.assertNotIn(SECRET,str(caught.exception))
        for raw in ('<!DOCTYPE x><x/>'.encode("utf-16"),
                    b'<D:multistatus xmlns:D="DAV:">'+b'<a>'*30+b'</a>'*30+b'</D:multistatus>',
                    b'<D:multistatus xmlns:D="DAV:">'+b'<a/>'*30001+b'</D:multistatus>'):
            with self.assertRaises(CalDAVError):safe_xml(raw)
        server=FakeServer()
        c=Client(BASE,LOGIN,SECRET,Budget(lambda:False),send=server)
        with self.assertRaises(CalDAVError):c.discover()
        self.assertEqual(server.calls,[])
    def test_cross_origin_discovered_href(self):
        server=FakeServer()
        server.failure=(207,None,result(("/.well-known/caldav",{DAV+"current-user-principal":
                            (DAV+"href",{},"https://other.invalid/principal/")})))
        with self.assertRaises(CalDAVError):self.client(server).discover()
        self.assertEqual(len(server.calls),1)
    def test_ics_dates_exceptions_and_known_tzid(self):
        rows,skipped=parse_resources([GOOD,ALLDAY,BAD,TZ],NOW-30*86400,NOW+365*86400,
                                      ZoneInfo("Europe/Berlin"),Budget())
        self.assertEqual(skipped,1)
        allday=[r for r in rows if r["day"]]
        self.assertEqual([r["day"] for r in allday],["2026-12-12","2026-12-26"])
        self.assertEqual(allday[0]["endDay"],"2026-12-15")
        tz=next(r for r in rows if r["title"]=="Час")
        self.assertEqual(datetime.fromtimestamp(tz["utc"],UTC).isoformat(),"2026-12-12T12:15:23+00:00")
        self.assertIn("2026-12-14",mark_days(rows,date(2026,12,12),7,UTC))
        later=visible(rows,date(2026,12,14),1,ZoneInfo("America/Los_Angeles"),"Родина","#123456")
        self.assertEqual(len(later),1)
        self.assertTrue(later[0]["readonly"] and later[0]["allDay"])
        self.assertEqual(later[0]["reminder"],-1)
    def test_skip_only_unsupported_event_and_overrides(self):
        master=vevent("rec","SUMMARY:Серія","DTSTART:20261212T110000Z","RRULE:FREQ=DAILY")
        override=vevent("rec","SUMMARY:Зміна","DTSTART:20261213T120000Z","RECURRENCE-ID:20261213T110000Z")
        bad=vevent("bad","SUMMARY:Bad","DTSTART:broken")
        good=vevent("good","SUMMARY:Good","DTSTART:20261212T120000Z")
        rows,skipped=parse_resources([ics(master,good,bad),ics(override)],NOW-86400,NOW+86400*7,UTC,Budget())
        self.assertEqual(skipped,3)
        self.assertEqual([r["title"] for r in rows],["Good"])


def exercise(self,service,server,home):
    with self.assertRaises(CalDAVError):service.sync(UTC,lambda:True)
    self.assertFalse(server.calls)
    service.unlock(MASTER,lambda:True)
    service.add("caldav",BASE,LOGIN,SECRET,lambda:True)
    index=service.cache.index()
    ident=index[0]["id"]
    cal=index[0]["calendars"][0]["id"]
    self.assertFalse(index[0]["calendars"][0]["selected"])
    service.choose(ident,cal,True,"#654321")
    self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
    snap=service.cache.snapshot(ident,cal)
    self.assertEqual(snap["skipped"],1)
    self.assertEqual(len(snap["rows"]),4)
    self.assertEqual(service.cache.index()[0]["calendars"][0]["color"],"#654321")
    # Failure preserves old durable snapshot. A successful repeated REPORT
    # replaces rather than appends; remote deletions disappear.
    server.report_failure=(401,None,b"")
    self.assertIn("пароль застосунку",service.sync(UTC,lambda:True))
    self.assertEqual(service.cache.snapshot(ident,cal),snap)
    server.report_failure=None
    server.resources=[ics(vevent("echo","SUMMARY:"+SECRET,"DTSTART:20261212T140000Z"))]
    server.name=LOGIN
    service.sync(UTC,lambda:True)
    rows=service.cache.snapshot(ident,cal)["rows"]
    self.assertEqual([r["title"] for r in rows],["[приховано]"])
    self.assertEqual(service.cache.index()[0]["calendars"][0]["name"],"[приховано]")
    for file in Path(home).rglob("*"):
        if file.is_file():
            data=file.read_bytes()
            for secret in (LOGIN,SECRET,MASTER,BASE):
                self.assertNotIn(secret.encode(),data)
            self.assertEqual(stat.S_IMODE(file.stat().st_mode),0o600)
    service.lock()
    self.assertIsNone(service.vault.db)
    self.assertEqual(len(service.view()[1]),1)
    service.unlock(MASTER,lambda:True)
    service.remove(ident)
    self.assertEqual(service.cache.index(),[])
    self.assertIsNone(service.cache.snapshot(ident,cal))
    self.assertEqual(service.accounts(),[])
    service.lock()


class ServiceTests(unittest.TestCase):
    def test_private_cache_repeat_remove_and_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            server=FakeServer()
            home=Path(tmp)
            local=[event("Локальна","2026-12-12T10:00",reminder=10)]
            CalendarStore(home).save(local)
            service=Service(home,vault=FakeVault(),send=server,wall=lambda:NOW)
            log=StringIO()
            with redirect_stdout(log),redirect_stderr(log):
                exercise(self,service,server,home)
            self.assertEqual(CalendarStore(home).load(),local)
            self.assertNotIn(SECRET,log.getvalue())
            self.assertNotIn(LOGIN,log.getvalue())
    def test_real_kdbx_when_available(self):
        try:libraries()
        except VaultError:self.skipTest("Потрібні наявні python3-pykeepass і python3-pyotp")
        with tempfile.TemporaryDirectory() as tmp:
            vault=VaultStore(tmp)
            vault.create(MASTER)
            vault.lock()
            service=Service(tmp,vault=vault,send=FakeServer(),wall=lambda:NOW)
            try:
                exercise(self,service,service.send,tmp)
                vault.unlock(MASTER)
                self.assertEqual(vault.caldav_accounts(),[])
                self.assertEqual(vault.rows("password"),[])
            finally:vault.lock()


if __name__=="__main__":
    unittest.main()
