# SPDX-License-Identifier: GPL-2.0-or-later
"""One bounded, same-user, local directory request. No command execution."""
import os
import fcntl
from pathlib import Path
import re
import socket
import stat
import struct
import threading
import time
from urllib.parse import urlsplit, unquote

from files_backend import FilesError, FileStore

SOCKET = Path('/run/sklo-shell/files-open.sock')
LIMIT = 4096
TIMEOUT = 2


def path_argument(value):
    if any(ord(c)<32 or ord(c)==127 for c in value):
        raise FilesError('Некоректний шлях')
    if value.startswith('file:'):
        uri = urlsplit(value)
        if (uri.scheme != 'file' or uri.netloc not in ('', 'localhost') or uri.query
                or uri.fragment or re.search(r'%(?![0-9a-fA-F]{2})', uri.path)):
            raise FilesError('Потрібен локальний file:// URI')
        value = unquote(uri.path, errors='strict')
        if not value.startswith('/'):
            raise FilesError('Потрібен абсолютний шлях')
    elif '://' in value:
        raise FilesError('Потрібен локальний шлях')
    return normalize(value, relative=True)


def normalize(value, relative=False):
    if not value or any(ord(c)<32 or ord(c)==127 for c in value):
        raise FilesError('Некоректний шлях')
    p = Path(value)
    # Reject traversal before normalization: do not erase a symlink/.. pair.
    if '..' in p.parts or (not relative and not p.is_absolute()):
        raise FilesError('Потрібен шлях без переходу через ..')
    return str(p.absolute() if relative else p)


def request(value, address=SOCKET):
    payload = (path_argument(value)+'\n').encode('utf-8')
    if len(payload)>LIMIT:
        raise FilesError('Шлях завеликий')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
        conn.settimeout(TIMEOUT+2)
        conn.connect(str(address))
        conn.sendall(payload)
        conn.shutdown(socket.SHUT_WR)
        reply=bytearray()
        while len(reply)<4:
            chunk=conn.recv(4-len(reply))
            if not chunk: break
            reply.extend(chunk)
        if reply!=b'OK\n':
            raise FilesError('Оболонка відхилила відкриття теки')


class OpenServer:
    def __init__(self, callback, *, store=None, address=SOCKET, log=print):
        self.callback = callback
        self.store = store or FileStore(Path.home())
        self.address = Path(address)
        self.log = log
        self.closed = threading.Event()
        self.sock = None
        self.thread = None
        self.owned = None
        self.lockfd = None

    def start(self):
        st = self.address.parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or stat.S_IMODE(st.st_mode)!=0o700:
            raise FilesError('Небезпечна тека локального сокета')
        sock = socket.socket(socket.AF_UNIX,socket.SOCK_STREAM)
        try:
            self.lockfd=os.open(str(self.address)+'.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600)
            st=os.fstat(self.lockfd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_nlink!=1 or stat.S_IMODE(st.st_mode)!=0o600:
                raise FilesError('Небезпечний файл блокування локального каналу')
            fcntl.flock(self.lockfd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:
                sock.bind(str(self.address))
            except OSError:
                old = self.address.lstat()
                if not stat.S_ISSOCK(old.st_mode) or old.st_uid!=os.getuid():
                    raise
                # A stale socket after an abnormal exit; never remove a live one.
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as probe:
                    probe.settimeout(.2)
                    try: probe.connect(str(self.address))
                    except ConnectionRefusedError: pass
                    else: raise FilesError('Канал Файлів уже працює')
                if self.address.lstat()!=old:
                    raise FilesError('Локальний сокет змінився')
                self.address.unlink()
                sock.bind(str(self.address))
            self.owned = self.address.lstat()
            os.chmod(self.address,0o600)
            sock.listen(4)
            sock.settimeout(.2)
            self.sock = sock
            self.thread = threading.Thread(target=self._serve, name='files-open', daemon=True)
            self.thread.start()
        except BaseException:
            sock.close()
            self._remove()
            self._unlock()
            raise

    def _remove(self):
        if self.owned is not None:
            try:
                now=self.address.lstat()
                if (now.st_dev,now.st_ino)==(self.owned.st_dev,self.owned.st_ino):
                    self.address.unlink()
            except FileNotFoundError: pass
            self.owned=None

    def _unlock(self):
        if self.lockfd is not None:
            os.close(self.lockfd)
            self.lockfd=None

    def _serve(self):
        while not self.closed.is_set():
            try: conn,_ = self.sock.accept()
            except socket.timeout: continue
            except OSError: break
            with conn:
                try:
                    peer=conn.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i'))
                    if struct.unpack('3i',peer)[1]!=os.getuid():
                        raise FilesError('Чужий користувач')
                    deadline=time.monotonic()+TIMEOUT
                    data=bytearray()
                    while True:
                        remaining=deadline-time.monotonic()
                        if remaining<=0: raise FilesError('Час запиту вичерпано')
                        conn.settimeout(remaining)
                        part=conn.recv(LIMIT+1-len(data))
                        if not part: break
                        data.extend(part)
                        if len(data)>LIMIT: raise FilesError('Запит завеликий')
                    if not data.endswith(b'\n') or data.count(b'\n')!=1:
                        raise FilesError('Некоректний рядок')
                    path=normalize(data[:-1].decode('utf-8'))
                    with self.store.directory(path): pass
                    if self.closed.is_set() or not self.callback(path):
                        raise FilesError('Файли зараз недоступні')
                    conn.sendall(b'OK\n')
                except (OSError,ValueError,UnicodeError):
                    self.log('Файли: відхилено зовнішній запит відкриття теки')
                    try: conn.sendall(b'ERR\n')
                    except OSError: pass

    def stop(self):
        self.closed.set()
        if self.sock: self.sock.close()
        if self.thread: self.thread.join(.3)
        self._remove()
        self._unlock()
