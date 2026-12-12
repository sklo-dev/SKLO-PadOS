# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-only state, serialized KDBX worker, no secret notifications."""
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import hashlib
import hmac
import math
import secrets
import time
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QTimer, QMimeData, QByteArray
from PySide6.QtGui import QGuiApplication
from vault_store import VaultStore, VaultError, WrongPassword, GROUPS, KEY_TYPES, generate_password, password_strength
from vault_auth import UnlockThrottle, ERROR as AUTH_ERROR

MIME = "application/x-sklo-vault-copy"
CLIP_WARNING = "Не вдалося проконтролювати буфер: вставте щось інше, щоб прибрати пароль"


def boot_time():
    return time.clock_gettime(time.CLOCK_BOOTTIME)


class VaultModel(QObject):
    changed = Signal()
    rowsChanged = Signal()
    codesChanged = Signal()
    draftChanged = Signal()
    resetRequested = Signal()
    _done = Signal(object)

    def __init__(self, parent=None, *, home=None, screen_on=lambda: True, clock=boot_time,
                 monotonic=time.monotonic, clipboard=None, store=None, auth=None, screen_generation=lambda: None):
        super().__init__(parent)
        self.store = store if store is not None else VaultStore(home or Path.home())
        self._screen_on = screen_on
        self._read_generation = screen_generation
        self._screen_gen = None
        self._clock, self._monotonic = clock, monotonic
        self._sleep_offset = clock() - monotonic()
        self._screen_ok = True
        self._active = self._visible = self._unlocked = self._closed = False
        self._exists = False
        self._available = all(importlib.util.find_spec(n) is not None for n in ("pykeepass", "pyotp"))
        if store is not None:
            self._available = True
        self._tab, self._query = "password", ""
        self._rows, self._codes, self._draft = [], {}, {}
        self._error = self._notice = ""
        self._idle = 5
        self._last_use = clock()
        self._last_codes = None
        self._auth=auth if auth is not None else UnlockThrottle(home if home is not None else (Path.home() if store is None else None),clock=clock)
        self._unlock_token=None
        self._cooldown = 0
        self._auth_state = (False, "", False)
        self._generation = 0
        self._job = None
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vault")
        self._done.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.check)
        self._clipboard = clipboard if clipboard is not None else QGuiApplication.clipboard()
        self._clip_marker = self._clip_digest = b""
        self._clip_deadline = 0.
        self._clip_timer = QTimer(self)
        self._clip_timer.setSingleShot(True)
        self._clip_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._clip_timer.timeout.connect(self._clear_clipboard)
        if self._clipboard is not None:
            self._clipboard.dataChanged.connect(self._clipboard_changed)

    @Property(bool, constant=True)
    def available(self): return self._available

    @Property(bool, notify=changed)
    def exists(self): return self._exists

    @Property(bool, notify=changed)
    def unlocked(self): return self._unlocked

    @Property(bool, notify=changed)
    def busy(self): return self._job is not None

    @Property(bool, notify=changed)
    def screenReady(self): return self._screen_ok

    @Property(int, notify=changed)
    def cooldown(self): return self._cooldown

    @Property(bool, notify=changed)
    def canUnlock(self):
        return self._auth.ready and not self._auth.error and self._auth.pending is None and self._cooldown==0

    @Property(int, notify=changed)
    def idleMinutes(self): return self._idle

    @Property(str, notify=changed)
    def error(self): return self._error

    @Property(str, notify=changed)
    def notice(self): return self._notice

    @Property(str, notify=changed)
    def tab(self): return self._tab

    @Property(str, notify=changed)
    def query(self): return self._query

    @Property("QVariantList", notify=rowsChanged)
    def rows(self): return self._rows

    @Property("QVariantMap", notify=codesChanged)
    def codes(self): return self._codes

    @Property("QVariantMap", notify=draftChanged)
    def draft(self): return self._draft

    @Property("QStringList", constant=True)
    def keyTypes(self): return list(KEY_TYPES)

    def _read_screen(self):
        try:
            return self._screen_on() is True
        except Exception:
            return False

    def _generation_value(self):
        try:
            value = self._read_generation()
            return value if type(value) is int and value >= 0 else None
        except Exception:
            return None

    def _generation_changed(self):
        value = self._generation_value()
        if value is None:
            return False  # retain last known value through transient absence
        changed = value != self._screen_gen
        self._screen_gen = value
        return changed

    def _screen_transition(self):
        if not self._generation_changed():
            return False
        if self._active:
            self.lock()
        self._clear_clipboard()
        return True

    def activate(self):
        if self._closed:
            return
        if self._clip_marker:
            self._screen_transition()
        value=self._generation_value()
        if value is not None:self._screen_gen=value
        self._active, self._visible = True, True
        self._exists = self.store.exists()
        self._screen_ok = self._read_screen()
        self._sleep_offset = self._clock() - self._monotonic()
        self._error = ""
        if self._notice != CLIP_WARNING:self._notice=""
        self._last_use = self._clock()
        self._cooldown = max(0, math.ceil(self._auth.retry_at-self._clock()))
        self._timer.start()
        self.changed.emit()

    def deactivate(self):
        self._active = self._visible = False
        self.lock()
        if not self._clip_marker:
            self._timer.stop()

    @Slot(bool)
    def setVisible(self, visible):
        self._visible = bool(visible) and self._active
        if not self._visible and self._active:
            self.lock()
        elif self._unlocked:
            self._last_codes = None

    @Slot()
    def touch(self):
        if self._closed or not self._active or not self._visible:
            return
        if self._screen_transition():return
        now = self._clock()
        if self._unlocked and (now - self._last_use >= self._idle*60
                              or now - self._monotonic() - self._sleep_offset > .25
                              or not self._read_screen()):
            self.lock()
            return
        self._last_use = now

    @Slot(str, result=int)
    def strength(self, value):
        return password_strength(value[:256])

    @Slot(int, bool, bool, bool, bool, result=str)
    def generate(self, length, lower, upper, digits, symbols):
        if not self._guard():
            return ""
        try:
            return generate_password(length, lower, upper, digits, symbols)
        except VaultError as error:
            self._error = str(error)
            self.changed.emit()
            return ""

    @Slot()
    def lock(self):
        # Invalidate all queued results before clearing GUI state. A running
        # transaction finishes atomically; its result can no longer unlock UI.
        self._generation += 1
        self._last_use = self._clock()
        self._unlocked = False
        self._tab, self._query = "password", ""
        self._rows, self._codes, self._draft = [], {}, {}
        self._last_codes = None
        self._error = ""
        if self._notice != CLIP_WARNING:self._notice=""
        if self._job is not None:
            self._job[1].cancel()
        if not self._closed:
            self._worker.submit(self.store.lock)
        self.resetRequested.emit()
        self.rowsChanged.emit()
        self.codesChanged.emit()
        self.draftChanged.emit()
        self.changed.emit()

    @Slot()
    def check(self):
        if self._closed:
            return
        now = self._clock()
        offset = now - self._monotonic()
        woke = offset - self._sleep_offset > .25
        self._sleep_offset = offset
        screen = self._read_screen()
        changed_generation = self._screen_transition()
        if not changed_generation and (woke or (self._screen_ok and not screen)):
            if self._active:
                self.lock()
            self._clear_clipboard()
        if screen != self._screen_ok:
            self._screen_ok = screen
            self.changed.emit()
        if self._clip_marker and now >= self._clip_deadline:
            self._clear_clipboard()
        cooldown = max(0, math.ceil(self._auth.retry_at - now))
        auth_state=(self._auth.ready,self._auth.error,self._auth.pending is not None)
        if auth_state != self._auth_state:
            self._auth_state=auth_state
            if self._auth.error:self._error=self._auth.error
            self.changed.emit()
        if cooldown != self._cooldown:
            self._cooldown = cooldown
            self.changed.emit()
        if self._active and self._visible and now - self._last_use >= self._idle*60:
            self.lock()
            return
        if (self._unlocked and self._visible and self._screen_ok and self._tab == "totp"
                and not self._query and not self._draft and self._job is None):
            sec = int(time.time())
            if sec != self._last_codes:
                self._last_codes = sec
                self._submit("codes", self.store.codes, sec)

    def _submit(self, kind, fn, *args):
        if self._closed or self._job is not None:
            return False
        generation = self._generation
        token = self._unlock_token if kind=="unlock" else None
        expected = self._screen_gen
        def run():
            status, result, message = "error", None, ""
            if token is not None and not self._auth.reserve(token,self._clock()):
                return "error",None,AUTH_ERROR,False
            try:
                current=self._generation_value()
                if not self._read_screen() or (current is not None and current!=expected):
                    raise VaultError("Екран змінився; розблокуйте повторно")
                result = fn(*args)
                status, message = "ok", self.store.warning
            except WrongPassword:
                status, message = "password", "Невірний пароль або пошкоджений заголовок"
            except VaultError as error:
                message = str(error)
            except Exception:
                self.store.lock()
                message = "Паролі й ключі: не вдалося виконати операцію"
            if token is not None and not self._auth.record(token,self._clock(),status):
                self.store.lock()
                return "error",None,AUTH_ERROR,False
            return status,result,message,self.store.db is not None
        future = self._worker.submit(run)
        self._job = (kind, future, generation)
        future.add_done_callback(self._deliver)
        self.changed.emit()
        return True

    def _deliver(self, future):
        try:
            self._done.emit(future)
        except RuntimeError:
            pass

    @Slot(str, str)
    def unlock(self, password, confirm):
        if (not self._available or not self._active or not self._visible or not self._read_screen()
                or self._unlocked or self._job is not None or self._clock() < self._auth.retry_at):
            return
        if self._auth.error:
            self._error=self._auth.error;self.changed.emit();return
        if self._screen_transition():return
        if not password or len(password) > 256 or (not self._exists and password != confirm):
            self._error = "Перевірте головний пароль і його повторення"
            self.changed.emit()
            return
        self._unlock_token=self._auth.begin(self._clock())
        if self._unlock_token is None:return
        self._error = ""
        if self._notice != CLIP_WARNING:self._notice=""
        self._last_use=self._clock()
        creating = not self._exists
        def open_db(value):
            if creating:
                self.store.create(value)
            else:
                self.store.unlock(value)
            return self.store.load_idle()
        if not self._submit("unlock", open_db, password):
            self._auth.finish(self._unlock_token,self._clock(),"error")
            self._unlock_token=None

    def _guard(self):
        if self._screen_transition():return False
        if not (self._unlocked and self._active and self._visible and self._read_screen()
                and self._clock()-self._last_use < self._idle*60
                and self._clock()-self._monotonic()-self._sleep_offset <= .25):
            self.lock()
            return False
        if self._job is not None:
            return False
        self.touch()
        return self._unlocked

    def _refresh(self):
        if self._unlocked and self._visible:
            self._submit("rows", self.store.rows, self._tab, self._query)

    @Slot(str)
    def selectTab(self, tab):
        if tab not in (*GROUPS, "trash") or not self._guard():
            return
        self._tab = tab
        self._query = ""
        self._rows, self._codes, self._draft = [], {}, {}
        self._last_codes = None
        self.rowsChanged.emit(); self.codesChanged.emit(); self.draftChanged.emit()
        self._refresh()

    @Slot(str)
    def search(self, query):
        if not self._guard():
            return
        self._query = query[:256]
        self._codes = {}
        self._last_codes = None
        self.codesChanged.emit()
        self._refresh()

    @Slot(str)
    def newEntry(self, kind):
        if kind not in GROUPS or not self._guard():
            return
        self._error = self._notice = ""
        self._draft = dict(id="", kind=kind, title="", login="", secret="", note="", url="",
                           keyType=KEY_TYPES[-1], issuer="", account="", digits=6, period=30, algorithm="SHA1")
        self._codes = {}
        self.codesChanged.emit(); self.draftChanged.emit(); self.changed.emit()

    @Slot(str, str)
    def editEntry(self, kind, ident):
        if kind in GROUPS and self._guard():
            self._submit("detail", self.store.detail, ident, kind)

    @Slot()
    def cancelEditor(self):
        self.resetRequested.emit()
        self._draft = {}
        self._error = self._notice = ""
        self._last_codes = None
        self.draftChanged.emit(); self.changed.emit()
        self.touch()

    @Slot("QVariantMap")
    def saveEntry(self, fields):
        if not self._draft or not self._guard():
            return
        kind = self._draft["kind"]
        values = dict(fields)
        # Editor's identity and type are controller-owned.
        values["id"] = self._draft["id"]
        self._submit("save", self.store.save_entry, kind, values)

    @Slot(int)
    def setIdleMinutes(self, minutes):
        if self._guard():
            self._submit("idle", self.store.save_idle, minutes)

    @Slot(str, str, str)
    def copy(self, kind, ident, field):
        if kind in GROUPS and self._guard():
            self._submit("copy", self.store.copy_value, kind, ident, field)

    @Slot(str, str)
    def moveToTrash(self, kind, ident):
        if kind in GROUPS and self._guard():
            self._submit("trash", self.store.trash, kind, ident)

    @Slot(str)
    def restore(self, ident):
        if self._tab == "trash" and self._guard():
            self._submit("restore", self.store.restore, ident)

    @Slot(str)
    def deleteForever(self, ident):
        if self._tab == "trash" and self._guard():
            self._submit("delete", self.store.delete, ident)

    def _mine(self):
        # True: own value, False: different value, None: cannot verify.
        if not self._clip_marker:return False
        try:
            if self._clipboard is None:return None
            data=self._clipboard.mimeData()
            if data is None:return None
            if not data.hasText():return None
            marker=bytes(data.data(MIME))
            if marker and marker!=self._clip_marker:return False
            return hmac.compare_digest(
                hashlib.sha256(self._clip_marker+data.text().encode("utf-8")).digest(),
                self._clip_digest)
        except Exception:
            return None

    def _forget_clip(self):
        self._clip_marker=self._clip_digest=b""
        self._clip_timer.stop()
        if not self._active:self._timer.stop()

    def _clip_warning(self):
        self._notice=CLIP_WARNING
        self.changed.emit()

    def _clipboard_changed(self):
        if not self._clip_marker:return
        mine=self._mine()
        if mine is None:
            self._clip_warning()
        elif not mine:
            self._forget_clip()
            if self._notice in ("Скопійовано — очиститься за 30 с",CLIP_WARNING):
                self._notice=""
                self.changed.emit()

    def _copy(self,text):
        if not isinstance(text,str) or not text:return
        if self._clipboard is None:
            self._clip_warning();return
        self._clip_marker=secrets.token_bytes(24)
        self._clip_digest=hashlib.sha256(self._clip_marker+text.encode("utf-8")).digest()
        self._clip_deadline=self._clock()+30
        mime=QMimeData()
        mime.setText(text)
        mime.setData(MIME,QByteArray(self._clip_marker))
        try:self._clipboard.setMimeData(mime)
        except Exception:
            self._clip_warning()
        mine=self._mine()
        if mine is not False and self._clip_marker:
            self._clip_timer.start(30000)
            self._notice="Скопійовано — очиститься за 30 с" if mine else CLIP_WARNING
        else:
            self._forget_clip()
            self._clip_warning()

    def _clear_clipboard(self):
        if not self._clip_marker:return
        mine=self._mine()
        self._forget_clip()
        if mine is True:
            try:self._clipboard.clear()
            except Exception:
                self._clip_warning();return
        elif mine is None:
            self._clip_warning();return
        if self._notice in ("Скопійовано — очиститься за 30 с",CLIP_WARNING):
            self._notice=""
            self.changed.emit()

    @Slot(object)
    def _finish(self, future):
        if self._job is None or self._job[1] is not future:
            return
        kind, _, generation = self._job
        self._job = None
        if self._closed:
            return
        if future.cancelled():
            if kind=="unlock":
                self._auth.finish(self._unlock_token,self._clock(),"error")
                self._unlock_token=None
            self._exists = self.store.exists()
            self.changed.emit()
            return
        status, value, message, store_open = future.result()
        if kind=="unlock":
            # Count even after hiding the page; Calendar and Vault share this gate.
            self._auth.finish(self._unlock_token,self._clock(),status)
            self._unlock_token=None
            self._cooldown=max(0,math.ceil(self._auth.retry_at-self._clock()))
        if self._screen_transition():
            self._exists=self.store.exists()
            self.changed.emit()
            return
        if generation != self._generation:
            self._exists = self.store.exists()
            self.changed.emit()
            return
        # Recheck after a slow KDF/write: a sleeping/hidden screen must not
        # become unlocked on a late worker result.
        if not self._active or not self._visible or not self._read_screen() or (
                self._clock()-self._monotonic()-self._sleep_offset > .25) or (
                self._unlocked and self._clock()-self._last_use >= self._idle*60):
            self.lock()
            return
        if status != "ok":
            if kind != "unlock" and not store_open:
                self.lock()
            self._error = message
            self._exists = self.store.exists()
            self.changed.emit()
            return
        if kind not in ("rows", "codes"):
            self._error = ""
        if message:
            self._notice = message
        if kind == "unlock":
            self._unlocked = self._exists = True
            self._cooldown = 0
            self._idle = value
            self._last_use = self._clock()
            self._refresh()
        elif kind == "rows":
            self._rows = value
            self.rowsChanged.emit()
        elif kind == "codes":
            if self._tab == "totp" and not self._query and not self._draft:
                self._codes = value
                self.codesChanged.emit()
        elif kind == "detail":
            self._draft = value
            self._codes = {}
            self.codesChanged.emit(); self.draftChanged.emit()
        elif kind == "copy":
            self._copy(value)
        elif kind == "idle":
            self._idle = value
            self._notice = "Час блокування збережено"
        else:
            if self._draft:
                self.resetRequested.emit()
            self._draft = {}
            self._last_codes = None
            self.draftChanged.emit()
            if not message:
                self._notice = "Збережено"
            self._refresh()
        self.changed.emit()

    @Slot()
    def stop(self):
        if self._closed:
            return
        self._active = self._visible = False
        self.lock()
        self._closed = True
        self._timer.stop()
        self._clear_clipboard()
        if self._clipboard is not None:
            try:
                self._clipboard.dataChanged.disconnect(self._clipboard_changed)
            except RuntimeError:
                pass
        self._worker.shutdown(wait=True, cancel_futures=False)
        self._job = None
