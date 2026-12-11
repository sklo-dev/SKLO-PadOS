# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded sklo-time protocol client; use from a worker, never the Qt GUI."""
import json
import re
import socket
import time
import hashlib

LIMIT=8192
REPLY_LIMIT=32768
MAX_ALARMS=64
WAKE_LEAD = 8
WAKE_HORIZON = 366 * 86400
MIN_UTC = 1577836800
MAX_UTC = 4102444799
ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z")
OWN=re.compile(r"[acr]-[0-9a-f]{30}\Z")
ERRORS={
    "busy":"Помічник часу зайнятий; повторіть",
    "ntp":"Спочатку вимкніть автоматичний час",
    "rtc":"Не вдалося налаштувати пробудження RTC",
    "rtc_mode":"RTC має працювати за UTC",
    "rtc_conflict":"RTC уже використовується іншою службою",
    "location":"Немає актуальних даних місця",
    "range":"Значення поза дозволеними межами",
    "peer":"Немає дозволу на помічник часу",
    "service":"Системна служба часу недоступна",
    "command":"Система відхилила зміну часу",
    "timeout":"Помічник часу не відповів вчасно",
}

class TimeError(ValueError):
    def __init__(self,code):
        self.code=code
        super().__init__(ERRORS.get(code,"Помічник часу недоступний або відхилив запит"))

def unique(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError("duplicate")
        result[k]=v
    return result

def bad_constant(value):
    raise ValueError(value)

def valid_status(obj):
    required={"ntp","synchronized","timezone","utc","rtc_utc","timezone_mode",
              "location_sha256","location_current","next_wake_utc","rtc_wake_utc","alarms","rtc_managed"}
    if type(obj) is not dict or not required<=obj.keys():
        raise TimeError("protocol")
    if any(type(obj[k]) is not bool for k in ("ntp","synchronized","location_current","rtc_managed","rtc_utc")):
        raise TimeError("protocol")
    if type(obj["timezone"]) is not str or not 1<=len(obj["timezone"])<=255 or obj["timezone_mode"] not in ("manual","location"):
        raise TimeError("protocol")
    if any(obj[k] is not None and type(obj[k]) is not int for k in ("utc","next_wake_utc","rtc_wake_utc")):
        raise TimeError("protocol")
    if type(obj["utc"]) is not int or type(obj["alarms"]) is not list or len(obj["alarms"])>MAX_ALARMS:
        raise TimeError("protocol")
    if obj["location_sha256"] is not None and (type(obj["location_sha256"]) is not str or not re.fullmatch(r"[a-f0-9]{64}",obj["location_sha256"])):
        raise TimeError("protocol")
    ids=set()
    for row in obj["alarms"]:
        if (type(row) is not dict or row.keys()!={"id","utc"} or type(row["id"]) is not str
                or not ID.fullmatch(row["id"]) or row["id"] in ids or type(row["utc"]) is not int):
            raise TimeError("protocol")
        ids.add(row["id"])
    return obj

class TimeClient:
    def __init__(self,path="/run/sklo-time.sock",timeout=8,retries=2,sleep=time.sleep):
        self.path,self.timeout,self.retries,self.sleep=path,timeout,retries,sleep

    def once(self,request):
        data=json.dumps(request,separators=(",",":"),allow_nan=False).encode("utf-8")+b"\n"
        if len(data)>LIMIT:
            raise TimeError("size")
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
                deadline=time.monotonic()+self.timeout
                sock.settimeout(self.timeout)
                sock.connect(self.path)
                sock.sendall(data)
                sock.shutdown(socket.SHUT_WR)
                reply=bytearray()
                while True:
                    remaining=deadline-time.monotonic()
                    if remaining<=0:
                        raise TimeError("timeout")
                    sock.settimeout(remaining)
                    part=sock.recv(min(4096,REPLY_LIMIT+1-len(reply)))
                    if not part: break
                    reply.extend(part)
                    if len(reply)>REPLY_LIMIT:
                        raise TimeError("protocol")
        except TimeoutError:
            raise TimeError("timeout") from None
        except OSError:
            raise TimeError("io") from None
        if not reply.endswith(b"\n") or reply.count(b"\n")!=1:
            raise TimeError("protocol")
        if reply.startswith(b"ERR "):
            try: code=reply[4:-1].decode("ascii")
            except UnicodeError: raise TimeError("protocol") from None
            if not re.fullmatch(r"[a-z_]{1,32}",code):
                raise TimeError("protocol")
            raise TimeError(code)
        if request["op"]!="status":
            if reply!=b"OK\n": raise TimeError("protocol")
            return True
        try:
            return valid_status(json.loads(reply,object_pairs_hook=unique,parse_constant=bad_constant))
        except (ValueError,TypeError,KeyError,RecursionError) as error:
            if isinstance(error,TimeError): raise
            raise TimeError("protocol") from None

    def call(self,request):
        for attempt in range(self.retries+1):
            try: return self.once(request)
            except TimeError as error:
                if error.code!="busy" or attempt==self.retries: raise
                self.sleep(.15*(attempt+1))

    def status(self):
        return self.call({"op":"status"})

    def change(self,request):
        """Always reread after a mutation, including a rejected mutation."""
        state, error = self.change_result(request)
        return state, str(error) if error else ""

    def change_result(self, request):
        try: self.call(request)
        except TimeError as error:
            try: state=self.status()
            except TimeError: state=None
            return state, error
        return self.status(), None

def occurrence_id(kind,ident,utc):
    return kind+"-"+hashlib.sha256((ident+":"+str(utc)).encode("ascii")).hexdigest()[:30]

class WakeAdapter:
    """One replace-all owner for calendar, alarms and reminders; no direct RTC writes."""
    available=False
    def __init__(self,client=None):
        self.client=client or TimeClient()
        self.available=False
        self.error=""
        self.status=None

    def replace(self,entries):
        self.available=False
        self.error=""
        try:
            state=self.client.status()
            self.status=state
            entries = sorted(entries, key=lambda entry: (entry[1], entry[0]))
            for attempt in range(2):
                if not state["rtc_utc"]:
                    raise TimeError("rtc_mode")
                if any(not OWN.fullmatch(row["id"]) for row in state["alarms"]):
                    raise TimeError("rtc_conflict")
                rows = self._eligible(entries, state["utc"])
                if len({r["id"] for r in rows}) != len(rows) or any(not OWN.fullmatch(r["id"]) for r in rows):
                    raise TimeError("range")
                armed = state["rtc_wake_utc"]
                next_wake = state["next_wake_utc"]
                ready = state["rtc_managed"] and armed is not None and next_wake is not None and state["utc"] < armed <= next_wake
                if rows == state["alarms"] and (not rows or ready):
                    break
                if ready and armed == next_wake and armed < state["utc"] + 15:
                    # Preserve a programmed alarm through its final seconds.
                    self.error = str(TimeError("busy"))
                    self.available = True
                    return True
                state, error = self.client.change_result({"op":"alarms-set","alarms":rows})
                self.status = state
                if not error:
                    break
                if (attempt or state is None or error.code != "range"
                        or self._eligible(entries, state["utc"]) == rows):
                    raise error
            if state is None or state["alarms"]!=rows:
                raise TimeError("protocol")
            if rows and (not state["rtc_managed"] or state["next_wake_utc"]!=rows[0]["utc"]
                         or state["rtc_wake_utc"] is None or not state["utc"]<state["rtc_wake_utc"]<=rows[0]["utc"]):
                raise TimeError("rtc")
            # Empty, unclaimed RTC is not a verified wake capability.
            self.available=bool(state["rtc_managed"] and ((not rows and state["rtc_wake_utc"] is None) or (rows and state["rtc_wake_utc"] is not None)))
            return self.available
        except TimeError as error:
            self.error=str(error)
            return False

    @staticmethod
    def _eligible(entries, now):
        # The helper requires five seconds of lead time. Allow for transport.
        first = max(MIN_UTC, now + WAKE_LEAD)
        last = min(MAX_UTC, now + WAKE_HORIZON)
        return [dict(id=ident, utc=stamp) for ident, stamp in entries if first <= stamp <= last][:MAX_ALARMS]
