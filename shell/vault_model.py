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
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt, QTimer, QMimeData, QByteArray, QCoreApplication, QEventLoop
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
    cardChanged = Signal()
    clipChanged = Signal()
    tickChanged = Signal()
    resetRequested = Signal()
    _done = Signal(object)
    _conflicts_done = Signal(object)

    def __init__(self, parent=None, *, home=None, screen_on=lambda: True, clock=boot_time,
                 monotonic=time.monotonic, clipboard=None, store=None, auth=None, screen_generation=lambda: None):
        super().__init__(parent)
        self.store = store if store is not None else VaultStore(home or Path.home())
        self._screen_on = screen_on
        self._read_generation = screen_generation
        self._screen_gen = None
        self._generation_missing = False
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
        self._card, self._card_reload = {}, None
        self._lock_seconds = 0
        self._clip_label = self._next_label = "Значення"
        self._clip_state = (False, 0, "")
        self._error = self._notice = ""
        self._clipboard_warning = ""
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
        self._conflict_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vault-conflicts")
        self._done.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._conflicts_done.connect(self._finish_conflicts,Qt.ConnectionType.QueuedConnection)
        self._conflict_summary=(0,0)
        self._conflict_job=None
        self._conflict_dirty=False
        self._timer = QTimer(self)
        self._timer.setInterval(200)
        self._timer.timeout.connect(self.check)
        self._clipboard = clipboard if clipboard is not None else QGuiApplication.clipboard()
        self._clip_marker = self._clip_digest = b""
        self._clip_deadline = 0.
        self._clip_retries = 0
        self._clip_clearing = False
        self._pending_copy = None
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
    def screenReady(self): return self._screen_ok and not self._generation_missing

    @Property(int, notify=changed)
    def cooldown(self): return self._cooldown

    @Property(bool, notify=changed)
    def canUnlock(self):
        return self._auth.ready and self._auth.pending is None and self._cooldown==0 and self.screenReady

    @Property(int, notify=changed)
    def idleMinutes(self): return self._idle

    @Property(str, notify=changed)
    def error(self): return self._error

    @Property(str, notify=changed)
    def notice(self): return self._notice

    @Property(str, notify=changed)
    def clipboardWarning(self): return self._clipboard_warning

    @Property(str,notify=changed)
    def conflicts(self):
        if self._conflict_summary is None:return "Не вдалося перевірити конфліктні копії"
        count,size=self._conflict_summary
        if not count:return ""
        return f"Конфліктні копії: {count} · {size} байт ({size/1048576:.2f} МіБ). Перевірте окремо; автоматично не видаляються."

    def _refresh_conflicts(self):
        if self._closed or not hasattr(self.store,"conflict_summary"):return
        if self._conflict_job is not None:
            self._conflict_dirty=True
            return
        self._conflict_job=self._conflict_worker.submit(self.store.conflict_summary)
        self._conflict_job.add_done_callback(self._deliver_conflicts)

    def _deliver_conflicts(self,future):
        if not self._closed:
            try:self._conflicts_done.emit(future)
            except RuntimeError:pass

    @Slot(object)
    def _finish_conflicts(self,future):
        if self._closed or future is not self._conflict_job:return
        self._conflict_job=None
        try:summary=future.result()
        except Exception:summary=None
        if summary!=self._conflict_summary:
            self._conflict_summary=summary
            self.changed.emit()
        if self._conflict_dirty:
            self._conflict_dirty=False
            self._refresh_conflicts()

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

    @Property("QVariantMap", notify=cardChanged)
    def card(self): return self._card

    @Property(int, notify=tickChanged)
    def lockSeconds(self): return self._lock_seconds

    @Property(bool, notify=clipChanged)
    def clipboardActive(self): return self._clip_state[0]

    @Property(int, notify=clipChanged)
    def clipboardSeconds(self): return self._clip_state[1]

    @Property(str, notify=clipChanged)
    def clipboardLabel(self): return self._clip_state[2]

    def _sync_clip(self):
        active = bool(self._clip_marker)
        left = self._clip_deadline - self._clock()
        seconds = max(0, min(30, math.ceil(left))) if active and not self._clip_retries and math.isfinite(left) else 0
        state = (active, seconds, self._clip_label if active else "")
        if state != self._clip_state:
            self._clip_state = state
            self.clipChanged.emit()

    def _sync_lock_seconds(self):
        seconds = max(0, math.ceil(self._idle*60 - (self._clock()-self._last_use))) if self._unlocked else 0
        if seconds != self._lock_seconds:
            self._lock_seconds = seconds
            self.tickChanged.emit()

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
            if type(value) is int and value>=0:
                self._auth.screen_generation_seen=True
                return value
            return None
        except Exception:
            return None

    def _screen_transition(self):
        value=self._generation_value()
        missing=value is None and self._auth.screen_generation_seen
        changed=missing!=self._generation_missing or (value is not None and value!=self._screen_gen)
        self._generation_missing=missing
        if value is not None:self._screen_gen=value
        now=self._clock()
        offset=now-self._monotonic()
        woke=offset-self._sleep_offset>.25
        self._sleep_offset=offset
        screen=self._read_screen()
        darkened=self._screen_ok and not screen
        screen_changed=screen!=self._screen_ok
        self._screen_ok=screen
        if changed or woke or darkened:
            if self._active:self.lock()
            self._restart_clip_cleanup()
        if screen_changed or changed:self.changed.emit()
        return changed or woke or not screen or missing

    def activate(self):
        if self._closed:
            return
        if self._clip_marker:
            self._screen_transition()
        value=self._generation_value()
        self._generation_missing=value is None and self._auth.screen_generation_seen
        if value is not None:self._screen_gen=value
        self._active, self._visible = True, True
        self._exists = self.store.exists()
        self._screen_ok = self._read_screen()
        self._sleep_offset = self._clock() - self._monotonic()
        self._error = ""
        self._notice=""
        self._last_use = self._clock()
        self._cooldown = max(0, math.ceil(self._auth.retry_at-self._clock()))
        self._timer.start()
        self._refresh_conflicts()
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
        self._sync_lock_seconds()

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
        self._pending_copy = None  # never publish a deferred secret after lock/hide/sleep
        self._last_use = self._clock()
        self._unlocked = False
        self._tab, self._query = "password", ""
        self._rows, self._codes, self._draft = [], {}, {}
        self._card, self._card_reload = {}, None
        self._last_codes = None
        self._error = ""
        self._notice=""
        self._sync_lock_seconds()
        if self._job is not None:
            self._job[1].cancel()
        if not self._closed:
            self._worker.submit(self.store.lock)
        self.resetRequested.emit()
        self.rowsChanged.emit()
        self.codesChanged.emit()
        self.draftChanged.emit()
        self.cardChanged.emit()
        self.changed.emit()

    @Slot()
    def check(self):
        if self._closed:
            return
        now = self._clock()
        self._screen_transition()
        if self._clip_marker and now >= self._clip_deadline:
            self._clear_clipboard()
        self._sync_clip()
        self._sync_lock_seconds()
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
        offset = self._sleep_offset
        def screen_valid():
            current=self._generation_value()
            return (self._read_screen() and current==expected
                    and (current is not None or not self._auth.screen_generation_seen)
                    and self._clock()-self._monotonic()-offset<=.25)
        def run():
            status, result, message = "error", None, ""
            if token is not None and not self._auth.reserve(token,self._clock()):
                return "error",None,AUTH_ERROR,False
            try:
                if not screen_valid():
                    self.store.lock()
                    raise VaultError("Екран змінився; розблокуйте повторно")
                result = fn(*args)
                if not screen_valid():
                    self.store.lock()
                    raise VaultError("Екран змінився; розблокуйте повторно")
                status = "ok"
                message, self.store.warning = self.store.warning, ""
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
        if not self._available or not self._active or not self._visible:return
        if self._screen_transition():return
        if self._unlocked or self._job is not None or not self.canUnlock:return
        if not password or len(password) > 256 or (not self._exists and password != confirm):
            self._error = "Перевірте головний пароль і його повторення"
            self.changed.emit()
            return
        self._unlock_token=self._auth.begin(self._clock())
        if self._unlock_token is None:return
        self._error = ""
        self._notice=""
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
        self._card, self._card_reload = {}, None
        self._last_codes = None
        self.rowsChanged.emit(); self.codesChanged.emit(); self.draftChanged.emit(); self.cardChanged.emit()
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

    @Slot(str, str, str)
    def setDraftKind(self, kind, title, note):
        """Лише для нового запису: Пароль чи Ключ, назва й нотатка зберігаються."""
        if (kind not in ("password", "key") or self._draft.get("id", "x")
                or self._draft.get("kind") not in ("password", "key") or not self._guard()):
            return
        self._draft = dict(self._draft, kind=kind, title=title[:65536], note=note[:65536],
                           login="", secret="", url="")
        self.draftChanged.emit()

    @Slot(str, str)
    def editEntry(self, kind, ident):
        if kind in GROUPS and self._guard():
            self.hideSecret()
            self._submit("detail", self.store.detail, ident, kind)

    @Slot(str, str)
    def viewEntry(self, kind, ident):
        if kind in ("password", "key") and self._guard():
            self._submit("card", self.store.card, ident, kind)

    @Slot()
    def revealSecret(self):
        if self._card and not self._draft and self._guard():
            self._submit("reveal", self.store.copy_value, self._card["kind"], self._card["id"], "secret")

    @Slot()
    def hideSecret(self):
        if "secret" in self._card:
            self._card = {k: v for k, v in self._card.items() if k != "secret"}
            self.cardChanged.emit()

    @Slot()
    def closeCard(self):
        self._card, self._card_reload = {}, None
        self._error = self._notice = ""
        self.cardChanged.emit(); self.changed.emit()
        self.touch()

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
            self._next_label = {"login": "Логін", "url": "Адреса", "code": "Код 2FA"}.get(
                field, "Ключ" if kind == "key" else "Пароль")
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

    @Slot()
    def emptyTrash(self):
        if self._tab == "trash" and self._guard():
            self._submit("delete", self.store.empty_trash)

    @Slot()
    def clearClipboardNow(self):
        # Захисна дія: доступна й на замкненому екрані. Чуже значення не чіпаємо.
        if self._closed:
            return
        self._pending_copy = None
        self._restart_clip_cleanup()
        self._sync_clip()

    def _mine(self):
        # True: own value, False: different value, None: cannot verify.
        if not self._clip_marker:return False
        try:
            if self._clipboard is None:return None
            data=self._clipboard.mimeData()
            if data is None:return None
            if not data.hasText():return False
            marker=bytes(data.data(MIME))
            if marker and marker!=self._clip_marker:return False
            return hmac.compare_digest(
                hashlib.sha256(self._clip_marker+data.text().encode("utf-8")).digest(),
                self._clip_digest)
        except Exception:
            return None

    def _forget_clip(self):
        # Called only after confirmed different/empty clipboard.
        self._clip_marker=self._clip_digest=b""
        self._clip_retries=0
        self._clip_timer.stop()
        self._clipboard_warning=""
        if self._notice in ("Скопійовано — очиститься за 30 с",
                            "Очищення попереднього значення перед копіюванням"):
            self._notice=""
        if not self._active:self._timer.stop()
        self._sync_clip()
        self.changed.emit()
        pending,self._pending_copy=self._pending_copy,None
        if pending is not None:
            text,generation=pending
            if generation==self._generation and self._guard():
                self._write_clip(text)
            elif self._unlocked:
                self._error="Нове значення не скопійовано; повторіть дію"
                self.changed.emit()

    def _clip_warning(self):
        if self._clipboard_warning!=CLIP_WARNING:
            self._clipboard_warning=CLIP_WARNING
            self.changed.emit()

    def _clipboard_changed(self):
        if not self._clip_marker or self._clip_clearing:return
        mine=self._mine()
        if mine is None:self._clip_warning()
        elif not mine:self._forget_clip()

    def _copy(self,text):
        if not isinstance(text,str) or not text:return
        if self._clip_marker:
            # One explicit copy grants one fresh series, not an automatic
            # retry loop. Retain the requested value only until this series
            # resolves; lock/hide/sleep invalidates it.
            self._pending_copy=(text,self._generation)
            self._notice="Очищення попереднього значення перед копіюванням"
            self._restart_clip_cleanup()
            self.changed.emit()
            return
        self._write_clip(text)

    def _write_clip(self,text):
        if self._clipboard is None:
            self._error="Нове значення не скопійовано: буфер недоступний"
            self.changed.emit()
            return
        self._clip_retries=0
        self._clip_marker=secrets.token_bytes(24)
        self._clip_digest=hashlib.sha256(self._clip_marker+text.encode("utf-8")).digest()
        self._clip_deadline=self._clock()+30
        self._clip_label=self._next_label
        mime=QMimeData()
        mime.setText(text)
        mime.setData(MIME,QByteArray(self._clip_marker))
        try:self._clipboard.setMimeData(mime)
        except Exception:
            self._clip_warning()
        mine=self._mine()
        if mine is not False and self._clip_marker:
            self._clip_timer.start(30000)
            self._timer.start()
            if mine:self._notice="Скопійовано — очиститься за 30 с"
            else:
                self._notice=""
                self._clip_warning()
        else:
            self._forget_clip()
            self._error="Нове значення не скопійовано: буфер не підтверджено"
        self._sync_clip()
        self.changed.emit()

    def _restart_clip_cleanup(self):
        if not self._clip_marker:return
        self._clip_retries=0
        self._clip_deadline=self._clock()
        self._clip_timer.stop()
        self._clear_clipboard()

    def _clear_clipboard(self):
        if not self._clip_marker or self._clip_clearing:return
        now=self._clock()
        if self._clip_retries and now<self._clip_deadline:return
        mine=self._mine()
        if mine is True:
            self._clip_clearing=True
            try:
                self._clipboard.clear()
                mine=self._mine()
                # Only Qt's in-process offscreen clipboard is known to have
                # no external owner. Null MIME on Wayland is NOT evidence.
                if (mine is None and QGuiApplication.platformName()=="offscreen"
                        and self._clipboard is QGuiApplication.clipboard()
                        and self._clipboard.mimeData() is None):
                    mine=False
            except Exception:mine=None
            finally:self._clip_clearing=False
        if mine is False:
            self._forget_clip()
            return
        self._clip_retries+=1
        self._clip_warning()
        if self._clip_retries<=3 and not self._closed:
            self._clip_deadline=now+3
            self._clip_timer.start(3000)
        else:
            self._clip_deadline=float("inf")
            self._clip_timer.stop()
            if self._pending_copy is not None:
                self._pending_copy=None
                self._notice=""
                self._error="Нове значення не скопійовано: попередній секрет у буфері не вдалося очистити"
                self.changed.emit()
            # Keep the existing screen poll while ownership is unresolved,
            # even outside Vault. No automatic clear retries after exhaustion.
            # A new observed screen/sleep event or explicit Copy starts a series.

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
        if kind in ("unlock","save","trash","restore","delete","idle"):
            self._refresh_conflicts()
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
            reload, self._card_reload = self._card_reload, None
            if reload and self._card:
                self._submit("card", self.store.card, *reload)
        elif kind == "card":
            self._card = value
            self.cardChanged.emit()
        elif kind == "reveal":
            if self._card and not self._draft:
                self._card = dict(self._card, secret=value)
                self.cardChanged.emit()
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
            if kind == "save" and self._card and self._draft.get("id") == self._card["id"]:
                self._card_reload = (self._card["id"], self._draft["kind"])
            elif kind == "trash" and self._card:
                self._card = {}
                self.cardChanged.emit()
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
        # No Qt timer after shutdown. One bounded fresh series; use short
        # pauses to leave time for KDBX shutdown within systemd's stop budget.
        for attempt in range(4):
            if not self._clip_marker:break
            if attempt:
                until=time.monotonic()+.1
                while time.monotonic()<until:
                    if QGuiApplication.instance() is not None:
                        QCoreApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents,50)
                    remaining=until-time.monotonic()
                    if remaining>0:time.sleep(min(.05,remaining))
            self._clip_retries=0
            self._clear_clipboard()
        if self._clip_marker:
            import sys
            print(CLIP_WARNING,file=sys.stderr)
        if self._clipboard is not None:
            try:
                self._clipboard.dataChanged.disconnect(self._clipboard_changed)
            except RuntimeError:
                pass
        self._worker.shutdown(wait=True, cancel_futures=False)
        self._conflict_worker.shutdown(wait=False, cancel_futures=True)
        self._job = None
