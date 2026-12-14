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
                           safe_xml,same_origin,transport,href_key)
from caldav_events import parse_resources,visible,mark_days,MAX_COMPONENTS
from caldav_cache import Cache, valid_snapshot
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


def with_error(data):
    root=ET.fromstring(data)
    ET.SubElement(ET.SubElement(root,DAV+"error"),DAV+"number-of-matches-within-limits")
    return ET.tostring(root,encoding="utf-8")


def with_status(data,href,code):
    root=ET.fromstring(data)
    r=ET.SubElement(root,DAV+"response")
    ET.SubElement(r,DAV+"href").text=href
    ET.SubElement(r,DAV+"status").text=f"HTTP/1.1 {code} Fixture"
    return ET.tostring(root,encoding="utf-8")


def with_propstat(data,tag,code,index=0):
    root=ET.fromstring(data)
    r=root.findall(DAV+"response")[index]
    ps=ET.SubElement(r,DAV+"propstat")
    ET.SubElement(ps,DAV+"status").text=f"HTTP/1.1 {code} Fixture"
    ET.SubElement(ET.SubElement(ps,DAV+"prop"),tag)
    return ET.tostring(root,encoding="utf-8")


class FakeServer:
    def __init__(self):
        self.resources=[GOOD,ALLDAY,BAD,TZ]
        self.calls=[]
        self.failure=None
        self.report_failure=None
        self.discovery_reply=None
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
            if self.discovery_reply is not None:
                return 207,None,self.discovery_reply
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
        rows,counts=parse_resources([GOOD,ALLDAY,BAD,TZ],NOW-30*86400,NOW+365*86400,
                                      ZoneInfo("Europe/Berlin"),Budget())
        self.assertEqual((counts.total,counts.broken,counts.unsupported),(4,0,1))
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
    def test_count_dst_and_exdate(self):
        berlin=ZoneInfo("Europe/Berlin")
        def dates(first,last,dt,extra=()):
            start=datetime.fromisoformat(first).replace(tzinfo=berlin)
            end=datetime.fromisoformat(last).replace(tzinfo=berlin)
            rows,counts=parse_resources([ics(vevent("dst","DTSTART;TZID=Europe/Berlin:"+dt,
                "RRULE:FREQ=DAILY;COUNT=3",*extra))],int(start.timestamp()),int(end.timestamp()),UTC,Budget())
            self.assertEqual((counts.total,counts.broken,counts.unsupported),(1,0,0))
            return [datetime.fromtimestamp(r["utc"],berlin).isoformat() for r in rows]
        self.assertEqual(dates("2026-03-27","2026-04-04","20260328T023000"),
            ["2026-03-28T02:30:00+01:00","2026-03-30T02:30:00+02:00","2026-03-31T02:30:00+02:00"])
        self.assertEqual(dates("2026-03-27","2026-04-04","20260328T023000",
            ("EXDATE;TZID=Europe/Berlin:20260330T023000",)),
            ["2026-03-28T02:30:00+01:00","2026-03-31T02:30:00+02:00"])
        # A horizon starting later must not reset COUNT.
        self.assertEqual(dates("2026-03-31","2026-04-04","20260328T023000"),
            ["2026-03-31T02:30:00+02:00"])
        self.assertEqual(dates("2026-10-23","2026-10-30","20261024T023000"),
            ["2026-10-24T02:30:00+02:00","2026-10-25T02:30:00+02:00","2026-10-26T02:30:00+01:00"])

    def test_structural_ics_errors(self):
        malformed=(
            "", GOOD.split("END:VCALENDAR")[0],
            GOOD.replace("END:VEVENT",""),
            GOOD.replace("END:VEVENT","END:VALARM"),
            GOOD.replace("UID:one",""),
            GOOD.replace("DTSTART:20261212T140000Z","DTSTART:broken"),
            GOOD.replace("UID:one","UID:one\r\nUID:duplicate"),
            GOOD.replace("SUMMARY:Перша подія","broken-line"),
            GOOD.replace("SUMMARY:Перша подія","SUMMARY;broken:Перша подія"),
            GOOD.replace("DTSTART:20261212T140000Z","DTSTART:20260230T140000Z"),
            GOOD.replace("END:VEVENT","BEGIN:VALARM\r\nACTION:DISPLAY\r\nEND:VEVENT"),
            ics("BEGIN:VTIMEZONE\r\nTZID:Europe/Berlin",vevent("good","DTSTART:20261212T120000Z")),
            ics("BEGIN:VTODO\r\nUID:task\r\nEND:VTODO"),
        )
        for resource in malformed:
            with self.subTest(resource=resource):
                with self.assertRaisesRegex(CalDAVError,"кеш збережено"):
                    parse_resources([GOOD,resource],NOW-86400,NOW+86400*7,UTC,Budget())

    def test_valid_nested_components_and_quoted_parameters(self):
        data=ics("BEGIN:VTIMEZONE\r\nTZID:Europe/Berlin\r\nBEGIN:STANDARD\r\nEND:STANDARD\r\nEND:VTIMEZONE",
            vevent("event","DTSTART;TZID=Europe/Berlin:20261212T120000",
                   'SUMMARY;ALTREP="https://example.invalid/a;b":Synthetic\t title',
                   "BEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:Alarm\r\nEND:VALARM"))
        rows,counts=parse_resources([data],NOW-86400,NOW+86400*7,UTC,Budget())
        self.assertEqual((counts.total,counts.broken,counts.unsupported),(1,0,0))
        self.assertEqual([r["title"] for r in rows],["Synthetic title"])

    def test_skip_only_unsupported_event_and_overrides(self):
        master=vevent("rec","SUMMARY:Серія","DTSTART:20261212T110000Z","RRULE:FREQ=DAILY")
        override=vevent("rec","SUMMARY:Зміна","DTSTART:20261213T120000Z","RECURRENCE-ID:20261213T110000Z")
        bad=vevent("bad","SUMMARY:Bad","DTSTART:20261212T120000Z","RRULE:FREQ=DAILY;INTERVAL=2")
        good=vevent("good","SUMMARY:Good","DTSTART:20261212T120000Z")
        rows,counts=parse_resources([ics(master,good,bad),ics(override)],NOW-86400,NOW+86400*7,UTC,Budget())
        self.assertEqual((counts.total,counts.broken,counts.unsupported),(4,0,3))
        self.assertEqual([r["title"] for r in rows],["Good"])


    def test_060b2_semantics_separate_from_unsupported(self):
        bad_end=vevent("backward","DTSTART:20261212T140000Z","DTEND:20261212T130000Z")
        bad_count=vevent("zero","DTSTART:20261212T140000Z","RRULE:FREQ=DAILY;COUNT=0")
        bad_type=vevent("type","DTSTART;VALUE=DATE:20261212","DTEND:20261213T140000Z")
        unsupported=vevent("complex","DTSTART:20261212T140000Z","RRULE:FREQ=WEEKLY;BYDAY=MO,WE")
        rows,counts=parse_resources([GOOD,BAD,ics(bad_end,bad_count,bad_type,unsupported)],
                                    NOW-86400,NOW+86400*7,UTC,Budget())
        self.assertEqual((counts.total,counts.broken,counts.unsupported),(6,3,2))
        self.assertEqual([r["title"] for r in rows],["Перша подія"])

    def test_060b2_complete_discovery_allows_optional_and_member_404(self):
        server=FakeServer()
        home=("/home/",{DAV+"resourcetype":(DAV+"collection",{})})
        child=("/home/family/",{DAV+"resourcetype":(CAL+"calendar",{})})
        server.discovery_reply=with_status(with_propstat(result(home,child),APPLE+"calendar-color",404,1),
                                          "/home/deleted/",404)
        self.assertEqual(len(self.client(server).discover()),1)
        server.discovery_reply=with_status(result(child),"/home/",404)
        with self.assertRaises(CalDAVError):self.client(server).discover()

    def test_060b2_complete_report_allows_optional_and_resource_404(self):
        server=FakeServer()
        c=self.client(server)
        url=c.discover()[0]["url"]
        data=result(("/home/family/one.ics",{CAL+"calendar-data":GOOD}))
        data=with_propstat(data,DAV+"getetag",404)
        data=with_status(data,"/home/family/deleted.ics",404)
        root=ET.fromstring(data)
        ET.SubElement(root,DAV+"responsedescription").text="Fixture"
        ET.SubElement(root,DAV+"sync-token").text="fixture-token"
        server.report_failure=(207,None,ET.tostring(root,encoding="utf-8"))
        self.assertEqual(c.report(url,NOW-86400,NOW+86400),[GOOD.replace("\r\n","\n")])
        server.report_failure=(207,None,with_status(result(),"/home/family/",404))
        with self.assertRaises(CalDAVError):c.report(url,NOW-86400,NOW+86400)


    def test_060v1_href_comparison_preserves_encoded_slash_and_wire_url(self):
        self.assertEqual(href_key(BASE+"/user%40example.com/%d0%b0/%7e/%21"),
                         BASE+"/user@example.com/%D0%B0/~/!")
        self.assertNotEqual(href_key(BASE+"/a%2fb"),href_key(BASE+"/a/b"))
        self.assertEqual(href_key(BASE+"/a%2fb"),BASE+"/a%2Fb")
        self.assertNotEqual(href_key(BASE+"/a%252Fb"),href_key(BASE+"/a%2Fb"))
        calls=[]
        home="/home/user%40example.com/%d0%b0/"
        home_reply="/home/user@example.com/%D0%B0/"
        calendar=home_reply+"family%2farchive/"
        def send(method,url,headers,body,budget):
            calls.append(url)
            path=url[len(BASE):]
            if path=="/.well-known/caldav":
                return 301,"/dav/user%40example.com/",b""
            if path=="/dav/user%40example.com/":
                return 207,None,result(("/dav/user@example.com/",{
                    DAV+"current-user-principal":(DAV+"href",{},"/principal/%d0%b0/")}))
            if path=="/principal/%d0%b0/":
                return 207,None,result(("/principal/%D0%B0/",{CAL+"calendar-home-set":(DAV+"href",{},home)}))
            if path==home:
                return 207,None,result((home_reply,{DAV+"resourcetype":(DAV+"collection",{})}),
                    (calendar,{DAV+"resourcetype":(CAL+"calendar",{})}))
            if path==calendar:
                return 207,None,with_status(result((home+"family%2Farchive/one.ics",
                    {CAL+"calendar-data":GOOD})),home+"family%2Farchive/gone.ics",404)
            raise AssertionError("Unexpected fixture request")
        client=self.client(send)
        calendars=client.discover()
        self.assertEqual(len(calendars),1)
        self.assertEqual(calendars[0]["url"],BASE+calendar)
        self.assertEqual(client.report(calendars[0]["url"],NOW-86400,NOW+86400),
                         [GOOD.replace("\r\n","\n")])
        self.assertIn(BASE+home,calls)
        self.assertIn(BASE+calendar,calls)
        # Equivalent href spellings are duplicates, not distinct resources.
        duplicate=result((calendar+"one%40x.ics",{CAL+"calendar-data":GOOD}),
                         (calendar+"one@x.ics",{CAL+"calendar-data":GOOD}))
        for raw in (duplicate,with_status(result(),home_reply+"family/archive/gone.ics",404)):
            c=self.client(lambda *args:(207,None,raw))
            with self.assertRaises(CalDAVError):
                c.report(BASE+calendar,NOW-86400,NOW+86400)

    def test_060v1_well_known_ambiguous_falls_back_to_explicit_url(self):
        tag=DAV+"current-user-principal"
        well="/.well-known/caldav"
        multiple=ET.fromstring(result((well,{tag:(DAV+"href",{},"/principal/")})))
        ET.SubElement(multiple.find(".//"+tag),DAV+"href").text="/other-principal/"
        missing=with_propstat(result((well,{})),tag,404)
        for reply in (result(),result((well,{})),missing,
                      ET.tostring(multiple,encoding="utf-8"),
                      result(("/unexpected/",{tag:(DAV+"href",{},"/principal/")}))):
            with self.subTest(reply=reply):
                server=FakeServer()
                calls=[]
                def send(method,url,headers,body,budget):
                    calls.append(url)
                    if url==BASE+well:
                        return 207,None,reply
                    return server(method,url,headers,body,budget)
                client=Client(BASE+"/dav/",LOGIN,SECRET,Budget(),send=send)
                self.assertEqual(len(client.discover()),1)
                self.assertEqual(calls[:2],[BASE+well,BASE+"/dav/"])
        # A broken, forbidden, or cross-origin response must not fall back.
        for reply in (with_error(result()),with_propstat(result((well,{})),tag,507),
                      with_propstat(result((well,{})),tag,403),
                      result((well,{tag:(DAV+"href",{},"https://other.invalid/principal/")}))):
            calls=[]
            def send(*args):
                calls.append(args[1])
                return 207,None,reply
            with self.assertRaises(CalDAVError):
                Client(BASE+"/dav/",LOGIN,SECRET,Budget(),send=send).discover()
            self.assertEqual(calls,[BASE+well])
        # Do not retry the same URL or fall back after a genuine redirect.
        calls=[]
        def empty(*args):
            calls.append(args[1]);return 207,None,result()
        with self.assertRaises(CalDAVError):
            Client(BASE+well,LOGIN,SECRET,Budget(),send=empty).discover()
        self.assertEqual(calls,[BASE+well])
        calls=[]
        def redirected(*args):
            calls.append(args[1])
            return (301,"/redirected/",b"") if args[1]==BASE+well else (207,None,result())
        with self.assertRaises(CalDAVError):
            Client(BASE+"/dav/",LOGIN,SECRET,Budget(),send=redirected).discover()
        self.assertEqual(calls,[BASE+well,BASE+"/redirected/"])

    def test_060v1_optional_and_known_non_calendar_403(self):
        server=FakeServer()
        home=("/home/",{DAV+"resourcetype":(DAV+"collection",{})})
        child=("/home/family/",{DAV+"resourcetype":(CAL+"calendar",{})})
        base=with_propstat(result(home,child),DAV+"displayname",403,1)
        base=with_propstat(base,APPLE+"calendar-color",403,1)
        for name in ("inbox","outbox","notification","trashbin"):
            raw=with_status(base,"/home/"+name+"/",403)
            server.discovery_reply=raw
            self.assertEqual(len(self.client(server).discover()),1)
            raw=result(home,child,("/home/"+name+"/",{}))
            server.discovery_reply=with_propstat(raw,DAV+"resourcetype",403,2)
            self.assertEqual(len(self.client(server).discover()),1)
        for raw in (with_status(base,"/home/unknown/",403),
                    with_status(base,"/home/nested/inbox/",403),
                    with_status(result(child),"/home/",403),
                    with_propstat(result(home,("/home/family/",{})),DAV+"resourcetype",403,1),
                    with_propstat(result(home,child,("/home/inbox/",{})),DAV+"resourcetype",507,2),
                    with_status(base,"/elsewhere/inbox/",403)):
            server.discovery_reply=raw
            with self.assertRaises(CalDAVError):self.client(server).discover()
        raw=with_propstat(result(home,child,("/home/inbox/",{})),DAV+"resourcetype",403,2)
        root=ET.fromstring(raw)
        ET.SubElement(root.findall(DAV+"response")[2].findall(DAV+"propstat")[-1],DAV+"error")
        server.discovery_reply=ET.tostring(root,encoding="utf-8")
        with self.assertRaises(CalDAVError):self.client(server).discover()
        server.discovery_reply=None
        c=self.client(server)
        url=c.discover()[0]["url"]
        report=result(("/home/family/one.ics",{CAL+"calendar-data":GOOD}))
        server.report_failure=(207,None,with_propstat(report,DAV+"getetag",403))
        self.assertEqual(c.report(url,NOW-86400,NOW+86400),[GOOD.replace("\r\n","\n")])
        server.report_failure=(207,None,with_propstat(result(("/home/family/one.ics",{})),
                                                     CAL+"calendar-data",403))
        with self.assertRaises(CalDAVError):c.report(url,NOW-86400,NOW+86400)

    def test_060v1_real_dtd_rejected_but_cdata_accepted(self):
        for raw in (b'<!DOCTYPE D:multistatus><D:multistatus xmlns:D="DAV:"/>',
                    b'<!DOCTYPE x [<!ENTITY z "fixture">]><D:multistatus xmlns:D="DAV:"/>',
                    b'<!DOCTYPE x SYSTEM "file:///nonexistent-fixture"><D:multistatus xmlns:D="DAV:"/>'):
            with self.assertRaises(CalDAVError):safe_xml(raw)
        payload=GOOD.replace("END:VEVENT","DESCRIPTION:<!DOCTYPE html> & literal\r\nEND:VEVENT")
        raw=(b'<D:multistatus xmlns:D="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav">'
             b'<!-- <!DOCTYPE ignored> --><D:response><D:href>/home/family/one.ics</D:href>'
             b'<D:propstat><D:status>HTTP/1.1 200 OK</D:status><D:prop><C:calendar-data><![CDATA['
             +payload.encode()+b']]></C:calendar-data></D:prop></D:propstat></D:response></D:multistatus>')
        root=safe_xml(raw)
        self.assertEqual(root.find(".//"+CAL+"calendar-data").text,payload.replace("\r\n","\n"))
        server=FakeServer()
        server.report_failure=(207,None,raw)
        c=self.client(server)
        rows,counts=parse_resources(c.report(BASE+"/home/family/",NOW-86400,NOW+86400),
                                    NOW-86400,NOW+86400,UTC,Budget())
        self.assertEqual((len(rows),counts.broken,counts.unsupported),(1,0,0))
        self.assertEqual(safe_xml(b'<D:multistatus xmlns:D="DAV:"><D:responsedescription>A&amp;B</D:responsedescription></D:multistatus>').find(DAV+"responsedescription").text,"A&B")

    def test_060v1_date_case_extensions_and_unsupported_parameters(self):
        rows,counts=parse_resources([ics(
            vevent("date","SUMMARY:Date","DTSTART;VALUE=date:20261212","DTEND;VALUE=date:20261213"),
            vevent("apple","SUMMARY:Apple","DTSTART;X-APPLE-OMIT-YEAR=1604;VALUE=DATE:20261212",
                   "DTEND;VALUE=DATE;X-FIXTURE=foo:20261213","RRULE:FREQ=DAILY;COUNT=3",
                   "EXDATE;x-foo=bar;VALUE=date:20261213"),
            vevent("timed","SUMMARY:Timed","DTSTART;X-FIXTURE=foo;VALUE=date-time:20261212T140000Z",
                   "DTEND;X-OTHER=bar:20261212T150000Z"),
            vevent("other-param","DTSTART;VALUE=DATE;OTHER=fixture:20261212"),
            vevent("timezone-date","DTSTART;TZID=Europe/Berlin:20261212"))],
            NOW-86400,NOW+7*86400,UTC,Budget())
        self.assertEqual((counts.total,counts.broken,counts.unsupported),(5,0,2))
        self.assertEqual([r["day"] for r in rows if r["title"]=="Apple"],["2026-12-12","2026-12-14"])
        self.assertEqual([r["endDay"] for r in rows if r["title"]=="Date"],["2026-12-13"])
        self.assertEqual(len([r for r in rows if r["title"]=="Timed"]),1)
        with self.assertRaises(CalDAVError):
            parse_resources([ics(vevent("bad","DTSTART;VALUE=date:20260230"))],
                            NOW-86400,NOW+86400,UTC,Budget())

    def test_060v1_multiple_exrules_and_rdates_are_unsupported_not_broken(self):
        rows,counts=parse_resources([GOOD,ics(
            vevent("rdates","DTSTART:20261212T140000Z","RDATE:20261213T140000Z","RDATE:20261214T140000Z"),
            vevent("exrules","DTSTART:20261212T140000Z","EXRULE:FREQ=DAILY","EXRULE:FREQ=WEEKLY"))],
            NOW-86400,NOW+7*86400,UTC,Budget())
        self.assertEqual((len(rows),counts.total,counts.broken,counts.unsupported),(1,3,0,2))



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
    def setup_snapshot(self,tmp):
        server=FakeServer()
        service=Service(tmp,vault=FakeVault(),send=server,wall=lambda:NOW)
        service.unlock(MASTER,lambda:True)
        service.add("caldav",BASE,LOGIN,SECRET,lambda:True)
        account=service.cache.index()[0]
        ident,cal=account["id"],account["calendars"][0]["id"]
        service.choose(ident,cal,True,"#654321")
        self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
        self.addCleanup(service.lock)
        return service,server,ident,cal

    def test_incomplete_discovery_preserves_index_and_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            service,server,ident,cal=self.setup_snapshot(tmp)
            directory=Path(tmp)/".local/share/sklo-calendar/caldav"
            index=directory/"index.json"
            snapshot=directory/service.cache.filename(ident,cal)
            before=index.read_bytes(),snapshot.read_bytes()
            mtimes=index.stat().st_mtime_ns,snapshot.stat().st_mtime_ns
            home=("/home/",{DAV+"resourcetype":(DAV+"collection",{})})
            child=("/home/family/",{DAV+"resourcetype":(CAL+"calendar",{})})
            for reply in (result(),result(child),result(home,home),
                          result(home,("/home",{DAV+"resourcetype":(DAV+"collection",{})})),
                          result(("/home/",{DAV+"resourcetype":(CAL+"calendar",{})})),
                          result(home,child,child),result(home,("/elsewhere/",child[1])),
                          result(home,(child[0],{**child[1],CAL+"supported-calendar-component-set":None})),
                          result(home,child).replace(b"HTTP/1.1 200 OK",b"HTTP/1.1 404 Not Found",1)):
                server.discovery_reply=reply
                message=service.sync(UTC,lambda:True)
                self.assertIn("кеш збережено",message)
                self.assertEqual((index.read_bytes(),snapshot.read_bytes()),before)
                self.assertEqual((index.stat().st_mtime_ns,snapshot.stat().st_mtime_ns),mtimes)
                self.assertTrue(service.cache.index()[0]["calendars"][0]["selected"])
            # A complete home-only response is positive evidence of removal.
            server.discovery_reply=result(home)
            self.assertIn("Оновлено календарів: 0",service.sync(UTC,lambda:True))
            self.assertEqual(service.cache.index()[0]["calendars"],[])
            self.assertFalse(snapshot.exists())

    def test_broken_report_preserves_snapshot_but_unsupported_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            service,server,ident,cal=self.setup_snapshot(tmp)
            path=Path(tmp)/".local/share/sklo-calendar/caldav"/service.cache.filename(ident,cal)
            before=path.read_bytes()
            service.wall=lambda:NOW+60
            for broken in (GOOD.split("END:VCALENDAR")[0],GOOD.replace("END:VEVENT",""),"","   "):
                server.resources=[GOOD,broken]
                message=service.sync(UTC,lambda:True)
                self.assertIn("недоступно: 1",message)
                self.assertEqual(path.read_bytes(),before)
            server.resources=[GOOD,ics(vevent("complex","DTSTART:20261212T120000Z",
                                             "RRULE:FREQ=WEEKLY;BYDAY=MO,WE"))]
            self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
            snap=service.cache.snapshot(ident,cal)
            self.assertEqual(snap["updated"],NOW+60)
            self.assertEqual(snap["skipped"],1)
            self.assertEqual(len(snap["rows"]),1)
            # Empty REPORT (no resources at all) is a valid empty calendar.
            server.resources=[]
            self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
            self.assertEqual(service.cache.snapshot(ident,cal)["rows"],[])

    def test_060b2_incomplete_multistatus_preserves_bytes_and_mtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            service,server,ident,cal=self.setup_snapshot(tmp)
            directory=Path(tmp)/".local/share/sklo-calendar/caldav"
            index=directory/"index.json"
            snapshot=directory/service.cache.filename(ident,cal)
            before=index.read_bytes(),snapshot.read_bytes()
            mtime=snapshot.stat().st_mtime_ns
            home=("/home/",{DAV+"resourcetype":(DAV+"collection",{})})
            child=("/home/family/",{DAV+"resourcetype":(CAL+"calendar",{})})
            service.wall=lambda:NOW+60
            for reply in (with_error(result()),with_error(result(home)),
                          with_status(result(home),"/home/incomplete/",507),
                          with_status(result(home),"/home/incomplete/",200),
                          with_propstat(result(home,child),DAV+"displayname",507,1),
                          with_propstat(result(home),DAV+"resourcetype",404)):
                server.discovery_reply=reply
                message=service.sync(UTC,lambda:True)
                self.assertIn("кеш збережено",message)
                self.assertEqual((index.read_bytes(),snapshot.read_bytes()),before)
                self.assertEqual(snapshot.stat().st_mtime_ns,mtime)
            server.discovery_reply=None
            good=result(("/home/family/one.ics",{CAL+"calendar-data":GOOD}))
            unknown=ET.fromstring(good)
            ET.SubElement(unknown,"unknown")
            nested=ET.fromstring(good)
            ET.SubElement(ET.SubElement(nested.find(DAV+"response"),DAV+"error"),
                          DAV+"number-of-matches-within-limits")
            bare=ET.Element(DAV+"multistatus")
            ET.SubElement(ET.SubElement(bare,DAV+"response"),DAV+"href").text="/home/family/bare.ics"
            text=ET.Element(DAV+"multistatus")
            text.text="not an empty multistatus"
            for reply in (with_error(result()),with_error(good),
                          with_status(result(),"/home/family/incomplete.ics",507),
                          with_status(good,"/home/family/incomplete.ics",403),
                          with_status(good,"/home/family/incomplete.ics",200),
                          with_propstat(good,DAV+"getetag",507),
                          with_propstat(result(("/home/family/one.ics",{DAV+"getetag":"v1"})),
                                        CAL+"calendar-data",404),
                          *(ET.tostring(root,encoding="utf-8") for root in (unknown,nested,bare,text))):
                server.report_failure=(207,None,reply)
                message=service.sync(UTC,lambda:True)
                self.assertIn("недоступно: 1",message)
                self.assertEqual(snapshot.read_bytes(),before[1])
                self.assertEqual(snapshot.stat().st_mtime_ns,mtime)
            # Valid resource 404 and optional property 404 are not an error.
            server.report_failure=(207,None,with_status(
                with_propstat(good,DAV+"getetag",404),"/home/family/gone.ics",404))
            self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
            self.assertEqual(len(service.cache.snapshot(ident,cal)["rows"]),1)

    def test_060b2_all_broken_preserves_but_mixed_updates(self):
        with tempfile.TemporaryDirectory() as tmp:
            service,server,ident,cal=self.setup_snapshot(tmp)
            path=Path(tmp)/".local/share/sklo-calendar/caldav"/service.cache.filename(ident,cal)
            before=path.read_bytes()
            mtime=path.stat().st_mtime_ns
            bad_end=ics(vevent("backward","DTSTART:20261212T140000Z","DTEND:20261212T130000Z"))
            bad_count=ics(vevent("zero","DTSTART:20261212T140000Z","RRULE:FREQ=DAILY;COUNT=0"))
            service.wall=lambda:NOW+60
            server.resources=[bad_end,bad_count]
            self.assertIn("Пошкоджений ресурс ICS",service.sync(UTC,lambda:True))
            self.assertEqual(path.read_bytes(),before)
            self.assertEqual(path.stat().st_mtime_ns,mtime)
            server.resources=[GOOD,bad_end,bad_count,BAD]
            self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
            snapshot=service.cache.snapshot(ident,cal)
            self.assertEqual((snapshot["skipped"],snapshot["broken"],snapshot["unsupported"]),(3,2,1))
            self.assertEqual(len(snapshot["rows"]),1)
            self.assertEqual(snapshot["updated"],NOW+60)
            # A valid event outside the horizon still means not all broken.
            server.resources=[bad_end,ics(vevent("past","DTSTART:20200101T140000Z"))]
            self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
            snapshot=service.cache.snapshot(ident,cal)
            self.assertEqual((snapshot["rows"],snapshot["broken"],snapshot["unsupported"]),([],1,0))
            # Without previous rows the all-broken calendar can report counts.
            server.resources=[bad_end,bad_count]
            self.assertIn("Оновлено календарів: 1",service.sync(UTC,lambda:True))
            snapshot=service.cache.snapshot(ident,cal)
            self.assertEqual((snapshot["rows"],snapshot["broken"],snapshot["unsupported"]),([],2,0))

    def test_060v1_sync_100_events_with_repeated_rdate(self):
        with tempfile.TemporaryDirectory() as tmp:
            service,server,ident,cal=self.setup_snapshot(tmp)
            server.resources=[ics(vevent("valid-"+str(i),"DTSTART:20261212T140000Z"))
                              for i in range(100)]
            server.resources.append(ics(vevent("rdates","DTSTART:20261212T140000Z",
                             "RDATE:20261213T140000Z","RDATE:20261214T140000Z")))
            self.assertEqual(service.sync(UTC,lambda:True),"Оновлено календарів: 1")
            snap=service.cache.snapshot(ident,cal)
            self.assertEqual((len(snap["rows"]),snap["skipped"],snap["broken"],snap["unsupported"]),(100,1,0,1))

    def test_060v1_component_limit_counts_skipped_and_preserves_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            service,server,ident,cal=self.setup_snapshot(tmp)
            events=[vevent("unsupported-"+str(i),"DTSTART:20261212T140000Z",
                           "RDATE:20261213T140000Z") for i in range(MAX_COMPONENTS-1)]
            server.resources=[GOOD]+[ics(*events[i:i+256]) for i in range(0,len(events),256)]
            self.assertEqual(service.sync(UTC,lambda:True),"Оновлено календарів: 1")
            snap=service.cache.snapshot(ident,cal)
            self.assertEqual((len(snap["rows"]),snap["skipped"],snap["broken"],snap["unsupported"]),
                             (1,MAX_COMPONENTS-1,0,MAX_COMPONENTS-1))
            self.assertEqual(valid_snapshot(snap),snap)
            path=Path(tmp)/".local/share/sklo-calendar/caldav"/service.cache.filename(ident,cal)
            before=path.read_bytes(),path.stat().st_mtime_ns
            server.resources.append(ics(vevent("overflow","DTSTART:20261212T140000Z","RDATE:20261213T140000Z")))
            self.assertIn("Забагато подій календаря",service.sync(UTC,lambda:True))
            self.assertEqual((path.read_bytes(),path.stat().st_mtime_ns),before)

    def test_060b2_snapshot_counter_compatibility(self):
        old=dict(updated=NOW,skipped=2,rows=[])
        self.assertEqual(valid_snapshot(old),old)
        self.assertEqual(valid_snapshot(dict(old,broken=1,unsupported=1))["broken"],1)
        for extra in (dict(broken=1),dict(broken=-1,unsupported=3),
                      dict(broken=2,unsupported=1),dict(broken=True,unsupported=1)):
            with self.assertRaises(ValueError):valid_snapshot(dict(old,**extra))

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
