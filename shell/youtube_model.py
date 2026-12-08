# SPDX-License-Identifier: GPL-2.0-or-later
"""Lazy Qt bridge. The worker exclusively owns the API session and secrets."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import shutil
import stat
import subprocess
from threading import Event

from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from youtube_backend import (Quota, SecretStore, Session, YoutubeError, credentials,
                             watch_url)

LINKS = {
    'cloud': 'https://console.cloud.google.com/',
    'personal': 'https://support.google.com/cloud/answer/15549945',
    'terms': 'https://www.youtube.com/t/terms',
    'privacy': 'https://policies.google.com/privacy',
    'permissions': 'https://security.google.com/settings/security/permissions',
    'brand': 'https://developers.google.com/youtube/terms/branding-guidelines',
}


def browser(url):
    # No shell, no OAuth tokens in arguments, no logging. xdg-open is the system browser.
    command = shutil.which('xdg-open')
    if not command:
        return False
    try:
        subprocess.Popen([command, url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def brand_source(home):
    path = Path(home) / '.local/share/sklo-youtube/youtube-logo.png'
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            header = stream.read(24)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o022 or not 24 <= info.st_size <= 512 * 1024
                or header[:8] != b'\x89PNG\r\n\x1a\n' or header[12:16] != b'IHDR'
                or not all(1 <= int.from_bytes(header[i:i+4], 'big') <= 2048 for i in (16,20))):
            return ''
        if path.resolve(strict=True) != path:
            return ''
        return path.as_uri()
    except (OSError, ValueError, RuntimeError):
        return ''


class YoutubeModel(QObject):
    changed = Signal()
    _done = Signal(object)

    def __init__(self, parent=None, *, home=None, store=None, session_factory=Session,
                 open_browser=browser, open_url=None, fixture=False):
        super().__init__(parent)
        self.home = Path.home() if home is None else Path(home)
        self.store = store if store is not None else SecretStore()
        self.session_factory = session_factory
        self.open_browser = open_browser
        self.open_url = open_url or (lambda url: QDesktopServices.openUrl(QUrl(url)))
        self.fixture = fixture
        self.quota = Quota()
        self._session = None
        self._worker = None
        self._job = None
        self._cancel = Event()
        self._generation = 0
        self._active = False
        self._stopped = False
        self._reset()
        self._done.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._verify = QTimer(self)
        self._verify.setInterval(300000)
        self._verify.timeout.connect(self._recheck)

    def _reset(self):
        self._rows, self._next, self._account = [], '', ''
        self._kind, self._ident, self._heading = 'subscriptions', '', 'Підписки'
        self._error, self._brand = '', ''
        self._accepted, self._checked = False, False

    def activate(self):
        self._generation += 1
        self._active = True
        self._reset()
        self._brand = brand_source(self.home)
        self._cancel = Event()
        self._session = self.session_factory(self.store, self.quota)
        self.changed.emit()

    def deactivate(self):
        self._generation += 1
        self._active = False
        self._cancel.set()
        self._verify.stop()
        # Do not mutate a session still owned by an in-flight worker.
        self._session = None
        self._reset()
        if self._worker is not None and self._job is None:
            self._worker.shutdown(wait=False)
            self._worker = None
        self.changed.emit()

    def stop(self):
        self.deactivate()
        self._stopped = True
        if self._worker is not None:
            self._worker.shutdown(wait=False, cancel_futures=True)
            self._worker = None

    @Property(bool, notify=changed)
    def busy(self): return self._job is not None
    @Property(bool, notify=changed)
    def accepted(self): return self._accepted
    @Property(bool, notify=changed)
    def checked(self): return self._checked
    @Property(str, notify=changed)
    def account(self): return self._account
    @Property(str, notify=changed)
    def error(self): return self._error
    @Property(str, notify=changed)
    def brand(self): return self._brand
    @Property(str, notify=changed)
    def kind(self): return self._kind
    @Property(str, notify=changed)
    def heading(self): return self._heading
    @Property('QVariantList', notify=changed)
    def rows(self): return self._rows
    @Property(bool, notify=changed)
    def more(self): return bool(self._next)
    @Property(str, notify=changed)
    def quotaLabel(self): return f'Оцінка цього сеансу: API {self.quota.units}/10000 · пошук {self.quota.search}/100'

    def _submit(self, kind, work):
        if self._stopped or not self._active or self._job is not None or self.fixture:
            return False
        if self._worker is None:
            self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='youtube')
        self._error = ''
        self._cancel = Event()
        session, cancel = self._session, self._cancel
        future = self._worker.submit(work, session, cancel)
        self._job = (kind, self._generation, future)
        future.add_done_callback(self._done.emit)
        self.changed.emit()
        return True

    @Slot(object)
    def _finish(self, future):
        if self._job is None or self._job[2] is not future:
            return
        kind, generation, _ = self._job
        self._job = None
        if self._stopped or not self._active or generation != self._generation:
            if self._worker is not None:
                self._worker.shutdown(wait=False)
                self._worker = None
            self.changed.emit()
            return
        try:
            result = future.result()
            if kind in ('load', 'connect'):
                self._checked = True
                self._account = result
                if result:
                    self._verify.start()
            elif kind == 'verify':
                if result != self._account:
                    raise YoutubeError('Канал змінився; закрийте й відкрийте програму')
            elif kind == 'disconnect':
                self._account, self._rows, self._next = '', [], ''
                self._checked = True
                self._error = result
                self._verify.stop()
            elif kind == 'browse':
                self._rows, self._next = result
        except YoutubeError as exc:
            self._error = str(exc)
            self._rows, self._next = [], ''
            if kind in ('load', 'connect', 'verify', 'disconnect'):
                self._session.clear()
                self._account = ''
                self._checked = False
                self._verify.stop()
        except Exception:
            self._session.clear()
            self._error = 'Не вдалося виконати дію YouTube; перевірте підключення та налаштування'
            self._rows, self._next, self._account, self._checked = [], '', '', False
            self._verify.stop()
        self.changed.emit()
        if kind in ('load', 'connect') and self._account:
            self.tab('subscriptions', '')

    @Slot()
    def acceptPrivacy(self):
        if self.busy or not self._active:
            return
        self._brand = brand_source(self.home)
        if not self._brand and not self.fixture:
            self._error = 'Спочатку додайте офіційний локальний логотип згідно з README'
            self.changed.emit()
            return
        self._accepted = True
        self.changed.emit()
        self._submit('load', lambda s,c: s.identity(c) if s.load() else '')

    @Slot(str, str)
    def connectAccount(self, ident, secret):
        if not self._accepted or not self._checked or self._account or self.busy:
            return
        try:
            client = credentials(ident.strip(), secret.strip())
        except YoutubeError as error:
            self._error = str(error)
            self.changed.emit()
            return
        def run(session, cancel):
            session.connect(client, self.open_browser, cancel)
            return session.identity(cancel)
        self._submit('connect', run)

    @Slot()
    def cancel(self):
        self._cancel.set()

    @Slot()
    def disconnectAccount(self):
        # Allow deletion even if privacy has not been accepted for this session.
        if self.busy:
            return
        self._rows, self._next, self._account = [], '', ''
        self._verify.stop()
        self._submit('disconnect', lambda s,c: s.disconnect())

    def _recheck(self):
        if self._account and not self.busy:
            self._submit('verify', lambda s,c: s.identity(c, recheck=True))

    @Slot(str, str)
    def tab(self, kind, ident):
        if not self._account or self.busy or kind not in ('subscriptions','playlists','search'):
            return
        self._kind, self._ident = kind, ident
        self._heading = {'subscriptions':'Підписки','playlists':'Мої плейлисти','search':'Пошук'}[kind]
        self._rows, self._next = [], ''
        if kind != 'search' or ident.strip():
            self._browse('')
        else:
            self.changed.emit()

    def _browse(self, token):
        kind, ident = self._kind, self._ident
        self._submit('browse', lambda s,c: s.browse(kind, ident, token, c))

    @Slot()
    def nextPage(self):
        if self._account and self._next and not self.busy:
            self._browse(self._next)

    @Slot()
    def recent(self):
        if not self._account or self.busy or self._kind != 'subscriptions':
            return
        channels = list(self._rows)
        self._kind, self._heading, self._rows, self._next = 'recent', 'Нові відео · перші 10 каналів цієї сторінки', [], ''
        self._submit('browse', lambda s,c: (s.recent(channels,c), ''))

    @Slot(str, str)
    def select(self, kind, ident):
        if not self._account or self.busy:
            return
        entry = next((r for r in self._rows if r['id'] == ident and r['kind'] == kind), None)
        if entry is None:
            return
        if kind == 'video':
            if not self.open_url(watch_url(ident)):
                self._error = 'Не вдалося відкрити штатний плеєр YouTube'
                self.changed.emit()
        elif kind in ('channel', 'playlist'):
            self._kind, self._ident, self._heading = kind, ident, entry['title']
            self._rows, self._next = [], ''
            self._browse('')

    @Slot(result=bool)
    def back(self):
        if self.busy:
            self.cancel()
            return True
        if self._kind in ('channel','recent'):
            self.tab('subscriptions','')
            return True
        if self._kind == 'playlist':
            self.tab('playlists','')
            return True
        return False

    @Slot(str)
    def link(self, ident):
        if ident in LINKS and not self.fixture:
            self.open_url(LINKS[ident])
