# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only CalDAV over verified HTTPS. No logging or third-party packages."""
import base64
import hashlib
import http.client
import queue
import re
import socket
import ssl
import threading
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
import xml.etree.ElementTree as ET
from xml.parsers import expat
from datetime import datetime, timezone

DAV = "{DAV:}"
CAL = "{urn:ietf:params:xml:ns:caldav}"
APPLE = "{http://apple.com/ns/ical/}"
MAX_XML = 2 * 1024 * 1024
MAX_CALENDARS = 32
MAX_REQUESTS = 100
_RESOLVERS = threading.BoundedSemaphore(2)


class CalDAVError(ValueError):
    """Only fixed, non-secret-bearing messages cross the transport boundary."""


def endpoint(value):
    try:
        if (type(value) is not str or not 1 <= len(value) <= 2048
                or not value.isascii() or any(ord(c) <= 32 or ord(c) >= 127 for c in value)
                or "\\" in value or "#" in value or "?" in value):
            raise ValueError
        p = urlsplit(value)
        if p.scheme != "https" or not p.hostname or p.username is not None or p.password is not None:
            raise ValueError
        host = p.hostname
        port = 443 if p.port is None else p.port
        if not 1 <= port <= 65535 or "%" in host:
            raise ValueError
        path = p.path or "/"
        if not path.startswith("/") or re.search(r"%(?![a-fA-F0-9]{2})", path):
            raise ValueError
        netloc = "[" + host + "]" if ":" in host else host
        if port != 443:
            netloc += ":" + str(port)
        return urlunsplit(("https", netloc, path, "", ""))
    except (ValueError, UnicodeError):
        raise CalDAVError("Потрібна коректна HTTPS-адреса без логіна, пароля або параметрів") from None


def origin(value):
    p = urlsplit(value)
    return p.hostname, p.port or 443


def same_origin(base, href):
    if (type(href) is not str or not href or not href.isascii()
            or any(ord(c) <= 32 or ord(c) >= 127 for c in href) or "\\" in href):
        raise CalDAVError("Неприпустима адреса CalDAV")
    target = endpoint(urljoin(base, href))
    if origin(target) != origin(base):
        host,port=origin(target)
        if (origin(base)[0]=="caldav.icloud.com" and port==443
                and re.fullmatch(r"p[0-9]{1,6}-caldav\.icloud\.com",host)):
            raise CalDAVError("Apple вказав регіональний хост "+host+"; введіть його HTTPS-адресу окремо")
        raise CalDAVError("Сервер вказав інший хост; введіть його HTTPS-адресу окремо")
    return target


# Comparisons only: preserve the server's original request URL and cache ID.
# In particular, encoded slash and percent must never become delimiters.
_PATH_EQUIVALENT = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~!$&'()*+,;=@")
_NON_CALENDAR_MEMBERS = frozenset(("inbox","outbox","notification","trashbin"))


def href_key(url):
    p=urlsplit(url)
    def normalize(match):
        c=chr(int(match[0][1:],16))
        return c if c in _PATH_EQUIVALENT else match[0].upper()
    return urlunsplit((p.scheme,p.netloc,re.sub(r"%[0-9A-Fa-f]{2}",normalize,p.path),"",""))


class AmbiguousPropertyHref(CalDAVError):
    pass


def calendar_id(url):
    return hashlib.sha256(url.encode("ascii")).hexdigest()


def clean_label(value, fallback="Календар"):
    if not isinstance(value, str):
        return fallback
    result = " ".join("".join(c if c.isprintable() else " " for c in value).split())
    return result[:160] or fallback


def safe_xml(data):
    if len(data) > MAX_XML:
        raise CalDAVError("Відповідь CalDAV завелика")
    try:
        # Decode UTF-8 first, then reject actual declarations at parse time.
        # Markup-like text in CDATA/comments is not a DTD.
        text=data.decode("utf-8-sig")
        if "\x00" in text:
            raise ValueError
        tree=ET.TreeBuilder()
        parser=expat.ParserCreate(namespace_separator="}")
        depth=count=0
        def name(tag):
            return "{"+tag if "}" in tag else tag
        def start(tag,attrs):
            nonlocal depth,count
            depth+=1
            count+=1
            if count>30000 or depth>24:
                raise ValueError
            tree.start(name(tag),{name(k):v for k,v in attrs.items()})
        def end(tag):
            nonlocal depth
            tree.end(name(tag))
            depth-=1
        def forbidden(*args):
            raise ValueError
        parser.StartElementHandler=start
        parser.EndElementHandler=end
        parser.CharacterDataHandler=tree.data
        parser.StartDoctypeDeclHandler=forbidden
        parser.EntityDeclHandler=forbidden
        parser.ExternalEntityRefHandler=forbidden
        parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        parser.Parse(text,True)
        root=tree.close()
        if root.tag != DAV + "multistatus":
            raise ValueError
    except (ET.ParseError, expat.ExpatError, UnicodeError, ValueError, RecursionError):
        raise CalDAVError("Некоректна або небезпечна XML-відповідь CalDAV") from None
    validate_multistatus(root)
    return root


def validate_multistatus(root):
    allowed={DAV+"response",DAV+"responsedescription",DAV+"sync-token"}
    if (root.tag!=DAV+"multistatus" or (root.text or "").strip()
            or any(child.tag not in allowed or (child.tail or "").strip() for child in root)
            or any(len(root.findall(tag))>1 for tag in (DAV+"responsedescription",DAV+"sync-token"))
            or any(len(node) for tag in (DAV+"responsedescription",DAV+"sync-token")
                   for node in root.findall(tag))):
        raise CalDAVError("Неповна відповідь CalDAV; кеш збережено")


class Budget:
    def __init__(self, allowed=lambda: True, seconds=60):
        self.allowed = allowed
        self.clock = lambda: time.clock_gettime(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else time.monotonic()
        self.end = self.clock() + min(seconds, 60)
        self.requests = 0

    def remaining(self):
        if not self.allowed():
            raise CalDAVError("Синхронізацію призупинено")
        left = self.end - self.clock()
        if left <= 0:
            raise CalDAVError("Час синхронізації вичерпано")
        return left

    def request(self):
        self.remaining()
        self.requests += 1
        if self.requests > MAX_REQUESTS:
            raise CalDAVError("Забагато запитів CalDAV")


def resolve(host, port, budget):
    # libc DNS may ignore socket timeouts. Bound waiting and the number of
    # abandoned resolver threads; they carry host/port, never credentials.
    if not _RESOLVERS.acquire(blocking=False):
        raise CalDAVError("DNS тимчасово недоступний")
    result = queue.Queue(1)
    def run():
        try:
            result.put(socket.getaddrinfo(host, port, type=socket.SOCK_STREAM))
        except Exception:
            result.put(None)
        finally:
            _RESOLVERS.release()
    try:
        threading.Thread(target=run, daemon=True, name="caldav-dns").start()
    except Exception:
        _RESOLVERS.release()
        raise CalDAVError("DNS недоступний") from None
    end = budget.clock() + min(10, budget.remaining())
    while True:
        left = min(end-budget.clock(), budget.remaining())
        if left <= 0:
            raise CalDAVError("Час DNS вичерпано")
        try:
            addresses = result.get(timeout=min(.2,left))
        except queue.Empty:
            continue
        if not addresses:
            raise CalDAVError("DNS недоступний")
        return addresses[:16]


def tls_context():
    # create_default_context() reads SSLKEYLOGFILE and may create the file
    # immediately. Construct directly, without consulting that variable.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.check_hostname = True
    # Preserve CPython 3.13's default verification flags (Debian 13).
    ctx.verify_flags |= ssl.VERIFY_X509_STRICT | ssl.VERIFY_X509_PARTIAL_CHAIN
    ctx.load_default_certs(ssl.Purpose.SERVER_AUTH)
    ctx.keylog_filename = None
    return ctx


class HTTPS(http.client.HTTPSConnection):
    def __init__(self, host, port, budget):
        super().__init__(host, port, timeout=min(10,budget.remaining()), context=tls_context())
        self.budget = budget
        self._create_connection = self._connect_bounded

    def _connect_bounded(self, address, timeout, source_address):
        host, port = address
        end = self.budget.clock() + min(10,self.budget.remaining())
        for family, socktype, proto, _, sockaddr in resolve(host, port, self.budget):
            left = min(end-self.budget.clock(), self.budget.remaining())
            if left <= 0:
                break
            sock = socket.socket(family, socktype, proto)
            try:
                sock.settimeout(left)
                sock.connect(sockaddr)
                sock.settimeout(max(.001,min(end-self.budget.clock(),self.budget.remaining())))
                return sock
            except CalDAVError:
                sock.close()
                raise
            except OSError:
                sock.close()
        raise CalDAVError("Не вдалося встановити HTTPS-з'єднання")


def transport(method, url, headers, body, budget):
    if method not in ("PROPFIND","REPORT"):
        raise CalDAVError("Операцію запису заборонено")
    p = urlsplit(endpoint(url))
    connection = HTTPS(p.hostname, p.port or 443, budget)
    stopped = threading.Event()
    active_socket = None
    response = None
    def interrupt():
        # Also stops a slow trickle of headers/body and checks screen/cancel.
        while not stopped.wait(.1):
            try:
                budget.remaining()
            except CalDAVError:
                sock = active_socket
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                return
    watcher = threading.Thread(target=interrupt, daemon=True, name="caldav-deadline")
    try:
        connection.connect()
        active_socket = connection.sock
        budget.remaining()
        watcher.start()
        connection.sock.settimeout(min(10,budget.remaining()))
        connection.request(method, p.path or "/", body=body, headers=headers)
        response = connection.getresponse()
        size = response.getheader("Content-Length")
        if size is not None and (not size.isdecimal() or int(size)>MAX_XML):
            raise CalDAVError("Відповідь CalDAV завелика")
        if response.getheader("Content-Encoding","identity").lower() != "identity":
            raise CalDAVError("Непідтримуване кодування відповіді")
        data = bytearray()
        while True:
            budget.remaining()
            chunk = response.read1(min(65536,MAX_XML+1-len(data)))
            if not chunk:
                break
            data.extend(chunk)
            if len(data)>MAX_XML:
                raise CalDAVError("Відповідь CalDAV завелика")
        budget.remaining()
        if size is not None and len(data)!=int(size):
            raise CalDAVError("Неповна відповідь CalDAV")
        return response.status, response.getheader("Location"), bytes(data)
    except CalDAVError:
        raise
    except (OSError, http.client.HTTPException, ValueError, OverflowError):
        raise CalDAVError("HTTPS недоступний, сертифікат не підтверджено або час вичерпано") from None
    finally:
        stopped.set()
        if response is not None:response.close()
        connection.close()


def _status_code(value):
    match=re.fullmatch(r"HTTP/\d(?:\.\d)? ([1-5]\d{2})(?: .*)?",(value or "").strip())
    return int(match[1]) if match else None


def properties(root, required=(), forbidden_member=None, missing_required=False):
    """Yield a property map, or None for an allowed absent/denied resource.

    A property 404/403 is not a resource 404. Only optional properties
    may be absent, except a denied known non-calendar home member, or
    an absent (not forbidden) principal in the well-known fallback.
    All other unsuccessful statuses are treated as incomplete.
    """
    validate_multistatus(root)
    required=set(required)
    def incomplete():
        return CalDAVError("Неповна відповідь CalDAV; кеш збережено")
    for response in root.findall(DAV+"response"):
        hrefs=response.findall(DAV+"href")
        if len(hrefs)!=1 or not hrefs[0].text or len(hrefs[0]):
            raise incomplete()
        href=hrefs[0].text
        statuses=response.findall(DAV+"status")
        groups=response.findall(DAV+"propstat")
        if response.find(DAV+"error") is not None:
            raise incomplete()
        if statuses:
            if len(statuses)!=1 or len(statuses[0]) or groups:
                raise incomplete()
            code=_status_code(statuses[0].text)
            if code!=404 and not (code==403 and forbidden_member and forbidden_member(href)):
                raise incomplete()
            yield href,None
            continue
        if not groups:
            raise incomplete()
        props={}
        seen=set()
        denied_required=False
        for propstat in groups:
            nodes=propstat.findall(DAV+"prop")
            statuses=propstat.findall(DAV+"status")
            if (len(nodes)!=1 or len(statuses)!=1 or len(statuses[0])
                    or propstat.find(DAV+"error") is not None):
                raise incomplete()
            code=_status_code(statuses[0].text)
            if code not in (200,403,404) or (code!=200 and not len(nodes[0])):
                raise incomplete()
            for prop in nodes[0]:
                if prop.tag in seen:
                    raise CalDAVError("Неоднозначні властивості CalDAV; кеш збережено")
                seen.add(prop.tag)
                if code==200:
                    props[prop.tag]=prop
                elif prop.tag in required:
                    if code==404 and missing_required:
                        continue
                    if code!=403 or not forbidden_member or not forbidden_member(href):
                        raise incomplete()
                    denied_required=True
        if denied_required:
            yield href,None
            continue
        if not missing_required and not required.issubset(props):
            raise incomplete()
        yield href,props


class Client:
    def __init__(self, url, login, secret, budget, send=transport, label_filter=clean_label):
        self.url = endpoint(url)
        if (type(login) is not str or type(secret) is not str or not login or not secret
                or ":" in login or len(login)>1024 or len(secret)>4096
                or any(not c.isprintable() for c in login+secret)):
            raise CalDAVError("Некоректні облікові дані CalDAV")
        self.authorization = "Basic "+base64.b64encode((login+":"+secret).encode("utf-8")).decode("ascii")
        self.budget = budget
        self.send = send
        self.label_filter=label_filter

    def request(self, method, url, body, depth, missing=False):
        if method not in ("PROPFIND","REPORT"):
            raise CalDAVError("Операцію запису заборонено")
        url = same_origin(self.url,url)
        for _ in range(5):
            self.budget.request()
            headers = {"Authorization":self.authorization,"Depth":str(depth),
                       "Content-Type":"application/xml; charset=utf-8",
                       "Accept-Encoding":"identity","User-Agent":"SKLO-Calendar/1",
                       "Connection":"close"}
            try:
                status, location, data = self.send(method,url,headers,body,self.budget)
            except CalDAVError:
                raise
            except Exception:
                raise CalDAVError("Не вдалося отримати відповідь CalDAV") from None
            self.budget.remaining()
            if len(data)>MAX_XML:
                raise CalDAVError("Відповідь CalDAV завелика")
            if status in (301,302,307,308):
                url = same_origin(url,location)
                continue
            if status in (401,403):
                raise CalDAVError("CalDAV: перевірте логін, пароль застосунку та права")
            if missing and status in (404,405,501):
                return url,None
            if status != 207:
                raise CalDAVError("Сервер не повернув CalDAV multistatus")
            return url,safe_xml(data)
        raise CalDAVError("Забагато перенаправлень CalDAV")

    def propfind(self,url,tags,depth=0,missing=False):
        root=ET.Element(DAV+"propfind")
        prop=ET.SubElement(root,DAV+"prop")
        for tag in tags:
            ET.SubElement(prop,tag)
        return self.request("PROPFIND",url,ET.tostring(root,encoding="utf-8"),depth,missing)

    def property_href(self, base, root, tag, allow_missing=False):
        # A depth-0 result must identify the requested resource.
        found=[]
        seen=set()
        for href,props in properties(root,(tag,),missing_required=allow_missing):
            resource=href_key(same_origin(base,href)).rstrip("/")
            if resource in seen:
                raise CalDAVError("Повторний ресурс CalDAV; кеш збережено")
            seen.add(resource)
            if resource != href_key(base).rstrip("/") or props is None:
                continue
            value=props.get(tag)
            if value is not None:
                found.extend(same_origin(base,child.text) for child in value.findall(DAV+"href") if child.text)
        if len(found)!=1:
            raise AmbiguousPropertyHref("Сервер не вказав однозначну адресу календаря")
        return found[0]

    def discover(self):
        well=same_origin(self.url,"/.well-known/caldav")
        # Prefer an explicit collection path if well-known is unavailable.
        base,root=self.propfind(well,[DAV+"current-user-principal"],missing=True)
        tag=DAV+"current-user-principal"
        if root is None:
            base,root=self.propfind(self.url,[tag])
            principal=self.property_href(base,root,tag)
        else:
            unredirected=href_key(base).rstrip("/")==href_key(well).rstrip("/")
            fallback=unredirected and href_key(self.url).rstrip("/")!=href_key(well).rstrip("/")
            try:
                principal=self.property_href(base,root,tag,allow_missing=fallback)
            except AmbiguousPropertyHref:
                if not fallback:
                    raise
                base,root=self.propfind(self.url,[tag])
                principal=self.property_href(base,root,tag)
        base,root=self.propfind(principal,[CAL+"calendar-home-set"])
        home=self.property_href(base,root,CAL+"calendar-home-set")
        base,root=self.propfind(home,[DAV+"resourcetype",DAV+"displayname",
                                    CAL+"supported-calendar-component-set",APPLE+"calendar-color"],1)
        result={}
        seen=set()
        home_seen=False
        home_key=href_key(base).rstrip("/")
        prefix=home_key+"/"
        def forbidden_member(href):
            key=href_key(same_origin(base,href)).rstrip("/")
            return key.startswith(prefix) and key[len(prefix):] in _NON_CALENDAR_MEMBERS
        # Validate even non-calendar responses before returning a catalog.
        entries=list(properties(root,(DAV+"resourcetype",),forbidden_member))
        for href,props in entries:
            url=same_origin(base,href)
            key=href_key(url).rstrip("/")
            if key in seen:
                raise CalDAVError("Повторний ресурс у списку календарів; кеш збережено")
            seen.add(key)
            if key==home_key:
                if props is None:
                    raise CalDAVError("Неповний список календарів; кеш збережено")
                resource=props[DAV+"resourcetype"]
                if resource.find(DAV+"collection") is None:
                    raise CalDAVError("Некоректна колекція календарів; кеш збережено")
                home_seen=True
                continue
            # Depth 1 describes the home and its direct members only.
            if not key.startswith(prefix) or "/" in key[len(prefix):]:
                raise CalDAVError("Неоднозначний список календарів; кеш збережено")
            if props is None:  # explicit 404 or denied known non-calendar member
                continue
            resource=props[DAV+"resourcetype"]
            if resource.find(CAL+"calendar") is None:
                continue
            supported=props.get(CAL+"supported-calendar-component-set")
            if supported is not None:
                names=[c.get("name","") for c in supported]
                if (not names or any(c.tag!=CAL+"comp" for c in supported)
                        or any(not re.fullmatch(r"[A-Za-z0-9-]+",name) for name in names)):
                    raise CalDAVError("Неоднозначний тип подій календаря; кеш збережено")
                if not any(name.upper()=="VEVENT" for name in names):
                    continue
            ident=calendar_id(url)
            if ident in result:
                raise CalDAVError("Повторний календар у відповіді; кеш збережено")
            label=self.label_filter(props[DAV+"displayname"].text if DAV+"displayname" in props else None)
            color=props[APPLE+"calendar-color"].text if APPLE+"calendar-color" in props else None
            if not isinstance(color,str) or not re.fullmatch(r"#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?",color):
                color="#426275"
            result[ident]={"id":ident,"url":url,"name":label,"color":color[:7]}
            if len(result)>MAX_CALENDARS:
                raise CalDAVError("Забагато календарів на сервері")
        if not home_seen:
            raise CalDAVError("Немає запису колекції календарів; кеш збережено")
        return list(result.values())

    def report(self, url, start, end):
        root=ET.Element(CAL+"calendar-query")
        prop=ET.SubElement(root,DAV+"prop")
        ET.SubElement(prop,DAV+"getetag")
        ET.SubElement(prop,CAL+"calendar-data")
        flt=ET.SubElement(root,CAL+"filter")
        outer=ET.SubElement(flt,CAL+"comp-filter",name="VCALENDAR")
        inner=ET.SubElement(outer,CAL+"comp-filter",name="VEVENT")
        stamp=lambda value:datetime.fromtimestamp(value,timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        ET.SubElement(inner,CAL+"time-range",start=stamp(start),end=stamp(end))
        base,reply=self.request("REPORT",url,ET.tostring(root,encoding="utf-8"),1)
        results=[]
        seen=set()
        for href,props in properties(reply,(CAL+"calendar-data",)):
            resource=href_key(same_origin(base,href))
            if resource in seen:
                raise CalDAVError("Повторна відповідь для ресурсу CalDAV")
            seen.add(resource)
            if len(seen)>2048:
                raise CalDAVError("Забагато ресурсів календаря")
            # Do not silently erase the old cache on an incomplete REPORT.
            if props is None:
                # A missing member is positive evidence of removal. A 404
                # for the queried collection itself is not an empty calendar.
                prefix=href_key(base).rstrip("/")+"/"
                if not resource.startswith(prefix) or resource.rstrip("/")==href_key(base).rstrip("/"):
                    raise CalDAVError("Неповна відповідь календаря; кеш збережено")
                continue
            data=props[CAL+"calendar-data"]
            if data.text is None or not data.text.strip() or len(data):
                raise CalDAVError("Неповна відповідь календаря; кеш збережено")
            results.append(data.text)
        return results
