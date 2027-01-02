# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded local cache and network/CLI operations. No coordinate logging."""
from concurrent.futures import CancelledError
import http.client
import json
import math
import re
import struct
import zlib
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import threading
import time
import urllib.request
from mercator import coordinates

UA = "SKLO-PadOS-location/1.0 (+https://github.com/sklo-dev/SKLO-PadOS)"
GEO = "https://get.geojs.io/v1/ip/geo.json"
CLI = "/usr/local/bin/sklo-location"
WEEK = 7*86400
MAX_TILE = 1024*1024
TILE_EVICTED = object()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# At most two daemon transports, including a resolver stuck in libc DNS.
# The caller has a hard monotonic deadline; abandoned transports use no Qt.
TRANSPORTS = threading.BoundedSemaphore(2)
FETCH_TIMEOUT = 10
POLL_INTERVAL = 0.05


def wait_until(waiter, deadline, cancel):
    while True:
        if cancel is not None and cancel.is_set():
            raise CancelledError
        remaining=deadline-time.monotonic()
        if remaining<=0:
            raise TimeoutError
        timeout=remaining if cancel is None else min(remaining,POLL_INTERVAL)
        if waiter(timeout=timeout):
            return


def fetch(url, limit, opener=None, *, cancel=None):
    if not url.startswith("https://"):
        raise ValueError("HTTPS required")
    deadline=time.monotonic()+FETCH_TIMEOUT
    done=threading.Event()
    result=[]
    wait_until(TRANSPORTS.acquire,deadline,cancel)
    def transport():
        try:
            req=urllib.request.Request(url,headers={"User-Agent":UA})
            client=opener or urllib.request.build_opener(NoRedirect())
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise TimeoutError
            with client.open(req,timeout=remaining) as response:
                chunks=bytearray()
                while True:
                    remaining=deadline-time.monotonic()
                    if remaining<=0:
                        raise TimeoutError
                    # urllib's HTTPResponse owns the TLS socket here.
                    sock=getattr(getattr(getattr(response,"fp",None),"raw",None),"_sock",None)
                    if sock is not None:
                        sock.settimeout(remaining)
                    part=response.read1(min(65536,limit+1-len(chunks)))
                    if time.monotonic()>=deadline:
                        raise TimeoutError
                    if not part:
                        result.append((bytes(chunks),None))
                        return
                    chunks.extend(part)
                    if len(chunks)>limit:
                        raise ValueError("response size")
        except Exception as error:
            result.append((None,error))
        finally:
            TRANSPORTS.release()
            done.set()
    try:
        if cancel is not None and cancel.is_set():
            raise CancelledError
        threading.Thread(target=transport,daemon=True,name="location-http").start()
    except Exception:
        TRANSPORTS.release()
        raise
    wait_until(done.wait,deadline,cancel)
    if cancel is not None and cancel.is_set():
        raise CancelledError
    value,error=result[0]
    if error is not None:
        raise error
    return value


def parse_geo(data):
    obj=json.loads(data)
    if not isinstance(obj,dict):
        raise ValueError("geo")
    def number(key):
        value=obj[key]
        if type(value) not in (str,int,float):
            raise ValueError("geo")
        value=float(value)
        if not math.isfinite(value):
            raise ValueError("geo")
        return value
    lat,lon=coordinates(number("latitude"),number("longitude"))
    try:
        acc=number("accuracy")
        if not 0<=acc<=20040:  # km; no more than half Earth's circumference
            acc=None
    except (ValueError,TypeError,KeyError,OverflowError):
        acc=None
    return lat,lon,acc


def locate(fetcher=None, *, cancel=None):
    if fetcher is None:
        return parse_geo(fetch(GEO,65536,cancel=cancel))
    return parse_geo(fetcher(GEO,65536))


def run_cli(args, cancel):
    if cancel.is_set():
        raise CancelledError
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    with process.stdout, process.stderr:
        deadline=time.monotonic()+10
        try:
            while not cancel.is_set():
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise subprocess.TimeoutExpired(args,10)
                try:
                    out,err=process.communicate(timeout=min(remaining,POLL_INTERVAL))
                    return subprocess.CompletedProcess(args,process.returncode,out,err)
                except subprocess.TimeoutExpired:
                    continue
            if len(args)>1 and args[1] in ("set","clear"):
                # The window is already hidden. Let the local write finish
                # while draining its output, within Controller.close()'s budget.
                try:
                    process.communicate(timeout=0.4)
                except subprocess.TimeoutExpired:
                    process.terminate()
                    try:
                        process.wait(timeout=0.2)
                    except subprocess.TimeoutExpired:
                        pass
                except UnicodeError:
                    pass  # The child has already exited, and its output is discarded.
            raise CancelledError
        finally:
            if process.poll() is None:
                process.kill()
                try:
                    process.wait(timeout=0.2)
                except subprocess.TimeoutExpired:
                    pass  # Leave cleanup of a stalled child to Popen.


def cli(op, values=(), run=subprocess.run, *, cancel=None):
    args=[CLI,op]
    if op=="set":
        lat,lon,acc=values
        coordinates(lat,lon)
        if type(acc) is not int or not 1<=acc<=100000:
            raise ValueError("accuracy")
        args += ["--acc",str(acc),"--",format(lat,".12f"),format(lon,".12f")]
    elif op not in ("clear","show"):
        raise ValueError("operation")
    try:
        if cancel is None:
            result=run(args, capture_output=True,text=True,timeout=10,check=False,shell=False)
        else:
            result=run_cli(args,cancel)
    except FileNotFoundError:
        return False,"служба місця недоступна"
    except subprocess.TimeoutExpired:
        return False,"Час очікування служби вичерпано; стан запису невідомий"
    except (OSError,UnicodeError):
        return False,"Помилка служби місця"
    if result.returncode==0:
        if op=="show":
            try:
                obj=json.loads(result.stdout)
                if type(obj.get("lat")) not in (int,float) or type(obj.get("lon")) not in (int,float):
                    raise ValueError
                return True,coordinates(obj["lat"],obj["lon"])
            except (ValueError,TypeError,KeyError,AttributeError):
                return False,"ERR location"
        if result.stdout.strip()=="OK":
            return True,"OK"
        return False,"ERR protocol"
    if result.returncode==2:
        return False,"служба місця недоступна"
    err=result.stderr.strip()
    if re.fullmatch(r"ERR [A-Za-z_][A-Za-z_ -]{0,119}",err):
        return False,err
    return False,"ERR protocol"


def tile_key(key):
    if (len(key)!=3 or any(type(i) is not int for i in key)
            or not 5<=key[0]<=18 or not all(0<=i<2**key[0] for i in key[1:])):
        raise ValueError("tile")
    return key


class Cache:
    """Only numeric paths; private directories and atomic PNG files."""
    def __init__(self,root=None,limit=50*1024*1024,clock=time.time):
        self.root=Path(root) if root is not None else Path.home()/".cache/sklo-location/tiles"
        self.limit=limit
        self.clock=clock
        self.lock=threading.RLock()
        self.maintenance=threading.Lock()
        self.entries={}
        self.scan_changes=None
        self.total=0
        self.keep=set()
        self.closed=threading.Event()
        self.retry_after=0
        self.failures=0

    def path(self,key):
        z,x,y=tile_key(key)
        return self.root/str(z)/str(x)/(str(y)+".png")

    def private(self,path):
        path.mkdir(mode=0o700,exist_ok=True)
        s=path.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)!=0o700:
            raise OSError("cache directory")

    def ensure(self,path):
        self.root.parent.parent.mkdir(parents=True,exist_ok=True)
        for directory in (self.root.parent,self.root,path.parent.parent,path.parent):
            self.private(directory)

    def get(self,key):
        path=self.path(key)
        try:
            # Do not follow symlinks in application-owned directories.
            for d in (self.root.parent,self.root,path.parent.parent,path.parent):
                info=d.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
                    return None,False
            info=path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or not 0<info.st_size<=MAX_TILE:
                return None,False
            return path,self.clock()-info.st_mtime<WEEK
        except OSError:
            return None,False

    def put(self,key,data):
        if self.closed.is_set():
            return None
        self.validate(data)
        with self.lock:
            if self.closed.is_set():
                return None
            written=self._put(key,data)
            if written is None:
                return None
            path,mtime=written
            old=self.entries.get(path,(0,0))[1]
            self.entries[path]=(mtime,len(data))
            self.total+=len(data)-old
            if self.scan_changes is not None:
                self.scan_changes.add(path)
            # No directory traversal here; trim the in-memory index only.
            if self.total>self.limit:
                self.trim(self.keep | {key})
            return path if path in self.entries else None

    @staticmethod
    def validate(data):
        # Bounded structural/CRC validation, entirely independent of Qt.
        if (len(data)>MAX_TILE or len(data)<33 or data[:8]!=b"\x89PNG\r\n\x1a\n"
                or data[12:16]!=b"IHDR" or data[16:24]!=b"\x00\x00\x01\x00"*2):
            raise ValueError("tile image")
        offset=8
        ended=False
        while offset+12<=len(data):
            size=struct.unpack("!I",data[offset:offset+4])[0]
            chunk=data[offset+4:offset+8+size]
            if offset+12+size>len(data) or zlib.crc32(chunk)!=struct.unpack("!I",data[offset+8+size:offset+12+size])[0]:
                raise ValueError("tile image")
            offset+=size+12
            if chunk[:4]==b"IEND":
                ended=True
                break
        if not ended or offset!=len(data):
            raise ValueError("tile image")

    def _put(self,key,data):
        path=self.path(key)
        if self.closed.is_set():
            return None
        self.ensure(path)
        fd,tmp=tempfile.mkstemp(dir=path.parent,prefix=".tile-")
        try:
            with os.fdopen(fd,"wb") as stream:
                os.fchmod(stream.fileno(),0o600)
                if self.closed.is_set():
                    return None
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
                mtime=os.fstat(stream.fileno()).st_mtime
            if self.closed.is_set():
                return None
            os.replace(tmp,path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return path,mtime

    def prune(self,keep=()):
        """Explicit startup/reconciliation scan, never called per tile."""
        with self.maintenance:
            return self._prune(keep)

    def _prune(self,keep=()):
        with self.lock:
            self.scan_changes=set()
        try:
            entries=self._scan()
            with self.lock:
                if self.closed.is_set():
                    return self.total
                # Writes and evictions during the scan take precedence.
                for path in self.scan_changes:
                    if path in self.entries:
                        entries[path]=self.entries[path]
                    else:
                        entries.pop(path,None)
                self.entries=entries
                self.total=sum(size for _,size in entries.values())
                return self.trim(self.keep | set(keep))
        finally:
            with self.lock:
                self.scan_changes=None

    def _scan(self):
        entries={}
        try:
            for d in (self.root.parent,self.root):
                info=d.lstat()
                if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o700:
                    return entries
        except FileNotFoundError:
            return entries
        # Never traverse symlink directories or remove unrelated files.
        for directory,dirs,files in os.walk(self.root,followlinks=False):
            if self.closed.is_set():
                break
            dirs[:]=[d for d in dirs if d.isascii() and d.isdecimal()
                     and not (Path(directory)/d).is_symlink()]
            for name in files:
                if self.closed.is_set():
                    return entries
                p=Path(directory)/name
                try:
                    parts=p.relative_to(self.root).parts
                    if len(parts)!=3 or p.suffix!=".png":
                        continue
                    key=tuple(int(x) for x in (*parts[:2],p.stem))
                    if self.path(key)!=p:
                        continue
                    info=p.lstat()
                    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():
                        continue
                    entries[p]=(info.st_mtime,info.st_size)
                except (OSError,ValueError):
                    continue
        return entries

    def trim(self,keep=()):
        protected={self.path(k) for k in keep}
        with self.lock:
            if self.total<=self.limit or self.closed.is_set():
                return self.total
            entries=sorted(self.entries.items(),key=lambda e:(e[0] in protected,e[1][0]))
            for path,(_,size) in entries:
                if self.total<=self.limit or self.closed.is_set():
                    break
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                except OSError:
                    continue
                self.total-=size
                del self.entries[path]
                if self.scan_changes is not None:
                    self.scan_changes.add(path)
                for directory in (path.parent,path.parent.parent):
                    try:
                        directory.rmdir()
                    except OSError:
                        pass
            return self.total

    def close(self):
        self.closed.set()

    def reset_backoff(self):
        with self.lock:
            self.retry_after=0
            self.failures=0

    def load_tile(self,key,online,fetcher=None):
        for attempt in range(2):
            if self.closed.is_set():
                return None
            path=self.tile(key,online,fetcher)
            if path is None:
                return TILE_EVICTED if attempt else None
            try:
                return path.read_bytes()
            except FileNotFoundError:
                # The tile was evicted between lookup and read.
                continue
        return TILE_EVICTED

    def tile(self,key,online,fetcher=None):
        cached,fresh=self.get(key)
        with self.lock:
            backing_off=time.monotonic()<self.retry_after
        if fresh or not online or self.closed.is_set() or backing_off:
            return cached
        z,x,y=tile_key(key)
        url=f"https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        try:
            data=fetch(url,MAX_TILE,cancel=self.closed) if fetcher is None else fetcher(url,MAX_TILE)
            if self.closed.is_set():
                return cached
            path=self.put(key,data)
            with self.lock:
                self.failures=0
            return path
        except CancelledError:
            return cached
        except (OSError,ValueError,http.client.HTTPException) as error:
            with self.lock:
                self.failures+=1
                if getattr(error,"code",None)==429:
                    self.retry_after=time.monotonic()+60
                elif self.failures>=3:
                    self.retry_after=time.monotonic()+min(60,2**min(self.failures,6))
            return cached
