# SPDX-License-Identifier: GPL-2.0-or-later
"""029b: bounded, private IPC and explicit external-keyboard policy."""
from collections import deque
from dataclasses import dataclass
import fcntl
import json
import os
import re
from pathlib import Path
import socket
import stat
import struct
import time

from PySide6.QtCore import QFileSystemWatcher, QObject, Property, QProcess, QProcessEnvironment, QTimer, Signal, Slot
from PySide6.QtNetwork import QLocalServer, QLocalSocket

MAX_LINE = 4096
MAX_QUEUED = 16  # waiting commands, plus at most one in flight
QUEUE_SETTLE_MS = 50
MAX_U32 = 2**32 - 1
SOCKET_NAME = "sklo-keyboard.sock"
HELPER = "/opt/sklo-shell/keyboard-helper/sklo-keyboard-helper"
TOUCH_DIR = Path("/run/sklo-powerkey")
# (a) Correlation: activation - touch. Chrome focuses a field after the
# finger is lifted, while the stamp is the moment of touching. Measured on the
# tablet: shows at 8-390 ms, wrong refusals at 407-496 ms on heavy pages,
# page autofocus after navigation from 1286 ms.
TOUCH_WINDOW_NS = 500_000_000
# (b) Freshness of the evidence: now - activation, including IPC, the shared
# executor queue and GET_TREE (request_external_input uses 300 ms).
CHECK_WINDOW_NS = 400_000_000
# (c) A tap into a field that already has focus gives no new IM activation.
# Wait for the page to take focus away (tap outside the field), then show.
TAP_SETTLE_MS = 350
TAP_WINDOW_NS = 1_300_000_000  # tap, settling and GET_TREE together
# "touch" and "tap" map the same contact to BOOTTIME separately; on the tablet
# the two stamps differ by several milliseconds.
SAME_CONTACT_NS = 50_000_000


def boot_ns():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


@dataclass(frozen=True)
class TouchIntent:
    stamp: int
    # Reserved for a future, independently verified logical-coordinate source.
    # The 029g root publisher deliberately writes only the timestamp.
    point: tuple | None = None


@dataclass(frozen=True)
class TapIntent(TouchIntent):
    """Completed still tap while the field already had focus."""


def read_tap(directory=TOUCH_DIR, owner=0):
    touch = read_touch(directory, owner, "tap")
    return None if touch is None else TapIntent(touch.stamp)


def read_touch(directory=TOUCH_DIR, owner=0, name="touch"):
    """Read the single root-owned latest event; never follow links or wait."""
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
    try:
        fd = os.open(directory, flags | os.O_DIRECTORY)
        try:
            st = os.fstat(fd)
            if st.st_uid != owner or stat.S_IMODE(st.st_mode) != 0o755:
                return None
            handle = os.open(name, flags, dir_fd=fd)
            with os.fdopen(handle, "rb") as stream:
                st = os.fstat(stream.fileno())
                if (not stat.S_ISREG(st.st_mode) or st.st_uid != owner
                        or st.st_nlink != 1 or stat.S_IMODE(st.st_mode) != 0o644):
                    return None
                raw = stream.read(32)
        finally:
            os.close(fd)
        if not re.fullmatch(rb"(?:0|[1-9][0-9]{0,18})\n", raw):
            return None
        return TouchIntent(int(raw))
    except (OSError, ValueError):
        return None


def point_in_rect(point, rect):
    if (not isinstance(point, tuple) or len(point) != 2 or
            not isinstance(rect, tuple) or len(rect) != 4 or
            not all(type(v) is int for v in (*point, *rect))):
        return False
    x, y = point
    left, top, width, height = rect
    return width > 0 and height > 0 and left <= x < left + width and top <= y < top + height


def touch_refusal(touch, expected, observed, activated, now, floor, exclusions=()):
    """Bound the evidence in the same BOOTTIME domain, including worker delay.
    Return only a fixed reason code; never log the stamp or identity."""
    if expected is None or observed is None or observed[0] != expected:
        return "focus"
    if not isinstance(touch, TouchIntent) or type(touch.stamp) is not int:
        return "touch-missing"
    if touch.stamp <= floor:
        return "touch-floor"
    if not touch.stamp <= activated <= now:
        return "touch-order"
    if activated - touch.stamp > TOUCH_WINDOW_NS:
        return "touch-expired"
    if now - activated > CHECK_WINDOW_NS:
        return "check-expired"
    if touch.point is not None and (not point_in_rect(touch.point, observed[1]) or
                                   any(point_in_rect(touch.point, r) for r in exclusions)):
        return "touch-point"
    return None


def tap_refusal(tap, expected, observed, activated, now, floor):
    if expected is None or observed is None or observed[0] != expected:
        return "focus"
    if tap.stamp <= floor:
        return "touch-floor"
    if not activated < tap.stamp <= now:
        return "touch-order"
    return "tap-expired" if now - tap.stamp > TAP_WINDOW_NS else None


def touch_allows_show(touch, expected, observed, activated, now, floor, exclusions=()):
    return touch_refusal(touch, expected, observed, activated, now, floor, exclusions) is None
PURPOSE = {0: "text", 1: "text", 2: "integer", 3: "number", 4: "number",
           5: "url", 6: "email", 7: "text", 8: "password", 9: "pin",
           10: "date", 11: "time", 12: "datetime", 13: "terminal"}
SPECIAL = frozenset(("Enter", "Backspace", "Esc", "Tab", "←", "→", "↑", "↓",
                     "Home", "End", "PageUp", "PageDown", "Insert", "Delete",
                     *(f"F{i}" for i in range(1, 13))))


def uint32(value):
    return type(value) is int and 0 <= value <= MAX_U32


def unique_pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def decode_message(raw):
    if not raw or len(raw) + 1 > MAX_LINE or any(b < 32 or b > 126 for b in raw):
        raise ValueError("invalid frame")
    obj = json.loads(raw, object_pairs_hook=unique_pairs)
    if type(obj) is not dict or type(obj.get("v")) is not int or obj["v"] != 3:
        raise ValueError("invalid version")
    kind = obj.get("type")
    if kind == "ready" and set(obj) == {"v", "type"}:
        return obj
    if (kind in ("check", "accepted", "rejected") and set(obj) == {"v", "type", "ticket"}
            and uint32(obj["ticket"]) and obj["ticket"]):
        return obj
    fields = {
            "v", "type", "serial", "epoch", "active", "purpose", "hint",
            "surrounding", "length", "cursor", "anchor"}
    if kind != "state" or set(obj) not in (fields, fields | {"activation_ns"}):
        raise ValueError("invalid message")
    if (not all(uint32(obj[k]) for k in ("serial", "epoch", "purpose", "hint",
                                        "length", "cursor", "anchor"))
            or type(obj["active"]) is not bool or type(obj["surrounding"]) is not bool
            or not 0 <= obj["cursor"] <= obj["length"] <= 4000
            or not 0 <= obj["anchor"] <= obj["length"]):
        raise ValueError("invalid state")
    activated = obj.get("activation_ns", 0)
    if type(activated) is not int or not 0 <= activated < 2**63 or (activated and not obj["active"]):
        raise ValueError("invalid activation time")
    sensitive = obj["purpose"] in (8, 9) or bool(obj["hint"] & 0xc0)
    if (sensitive or not obj["active"] or not obj["surrounding"]) and (
            obj["surrounding"] or any(obj[k] for k in ("length", "cursor", "anchor"))):
        raise ValueError("unexpected surrounding metadata")
    return obj


def layout_purpose(purpose, hint):
    if hint & 0xc0 and purpose != 9:
        return "password"
    return PURPOSE.get(purpose, "text")


def focus_fields(generation, identity):
    if not uint32(generation) or not generation:
        raise ValueError("invalid generation")
    if identity is None:
        return dict(generation=generation, con=0, pid=0, app="")
    con, app, pid, _window = identity
    pid = 0 if pid is None else pid
    if not uint32(con) or not con or not uint32(pid) or not isinstance(app, str):
        raise ValueError("invalid focus")
    if len(app.encode("utf-8")) > 256 or not all(c.isprintable() for c in app):
        raise ValueError("invalid application identity")
    return dict(generation=generation, con=con, pid=pid, app=app.encode("utf-8").hex())


def frame(obj):
    line = json.dumps(obj, separators=(",", ":")).encode("ascii") + b"\n"
    if len(line) > MAX_LINE:
        raise ValueError("oversized command")
    return line


def command_header(op, ticket, epoch, serial, active, generation, identity):
    if (not uint32(ticket) or not ticket or not uint32(epoch) or not uint32(serial)
            or type(active) is not bool or identity is None):
        raise ValueError("invalid command context")
    return dict(v=3, op=op, ticket=ticket, epoch=epoch, serial=serial, active=int(active),
                **focus_fields(generation, identity))


def encode_command(epoch, action, value, ctrl=False, alt=False, *,
                   ticket, serial, active, generation, identity, repeat=1):
    if type(repeat) is not int or not 1 <= repeat <= 32 or (repeat != 1 and action != "cursor"):
        raise ValueError("invalid repeat")
    if action == "cursor" and (value not in ("←", "→", "↑", "↓") or ctrl or alt):
        raise ValueError("invalid cursor command")
    if type(value) is not str:
        raise ValueError("invalid command")
    mods = int(bool(ctrl)) | (int(bool(alt)) << 1)
    if action == "text":
        if not 1 <= len(value) <= 16 or not all(c.isprintable() for c in value):
            raise ValueError("invalid text")
        op = "text"
    else:
        if action in ("enter", "backspace"):
            value = {"enter": "Enter", "backspace": "Backspace"}[action]
        elif action not in ("special", "cursor"):
            raise ValueError("invalid action")
        if value not in SPECIAL:
            raise ValueError("invalid key")
        op = "key"
    return frame(dict(command_header(op, ticket, epoch, serial, active, generation, identity),
                      hex=value.encode("utf-8").hex(), mods=mods,
                      **({"repeat": repeat} if action == "cursor" else {})))


class ExternalKeyboard(QObject):
    changed = Signal()
    inputBusyChanged = Signal()
    contextChanged = Signal()
    activationRequested = Signal(object)
    tapRequested = Signal(object)
    authorizationRequested = Signal(object)

    def __init__(self, parent=None, *, runtime="/run/sklo-shell", argv=(HELPER,),
                 log=lambda _msg: None, retry_ms=2000, touch_reader=read_touch, clock=boot_ns,
                 tap_reader=read_tap, tap_dir=TOUCH_DIR):
        super().__init__(parent)
        self.runtime = Path(runtime)
        self.path = self.runtime / SOCKET_NAME
        self.argv = tuple(argv)
        self.log = log
        self.retry_ms = retry_ms
        self.touch_reader, self._boot_clock = touch_reader, clock
        self._tap_reader, self._tap_dir = tap_reader, str(tap_dir)
        self._activated = 0
        self._tap = None  # (epoch, TapIntent) waiting for the page to settle
        self._tap_seen = 0
        self._tap_watch = QFileSystemWatcher(self)
        self._tap_watch.directoryChanged.connect(self._tap_changed)
        self._tap_settle = QTimer(self)
        self._tap_settle.setSingleShot(True)
        self._tap_settle.timeout.connect(self._tap_settled)
        self._touch_floor = self._boot_clock()
        self._refusal_log = {}
        self._lock = None
        self._running = False
        self._conflict = False
        self._allowed = False
        self._visible = False
        self._ready_seen = False
        self._state = None
        self._target = None
        self._generation = 0
        self._ticket = 0
        self._pending = None
        self._queue = deque()
        self._input_busy = False
        self._inactive_blocked = False
        self._fallback = "text"
        self._text_language, self._terminal_language = "uk", "en"
        self._buf = bytearray()
        self._socket = None
        self._started_at = 0.0
        self._failures = 0
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.setMaxPendingConnections(2)
        self._server.newConnection.connect(self._accept)
        self._process = QProcess(self)
        self._process.setProgram(self.argv[0])
        self._process.setArguments([*self.argv[1:], str(self.path)])
        env = QProcessEnvironment.systemEnvironment()
        env.remove("WAYLAND_DEBUG")
        self._process.setProcessEnvironment(env)
        self._process.setStandardOutputFile(QProcess.nullDevice())
        self._process.setStandardErrorFile(QProcess.nullDevice())
        self._process.finished.connect(self._finished)
        self._process.errorOccurred.connect(self._process_error)
        self._retry = QTimer(self)
        self._retry.setSingleShot(True)
        self._retry.timeout.connect(self._spawn)
        self._watchdog = QTimer(self)
        self._watchdog.setSingleShot(True)
        self._watchdog.timeout.connect(self._startup_timeout)
        self._input_deadline = QTimer(self)
        self._input_deadline.setSingleShot(True)
        self._input_deadline.timeout.connect(self.hide)
        self._drain_timer = QTimer(self)
        self._drain_timer.setSingleShot(True)
        self._drain_timer.timeout.connect(self._drain_queue)
        self._busy_timer = QTimer(self)
        self._busy_timer.setSingleShot(True)
        self._busy_timer.timeout.connect(self._clear_busy)

    @Property(bool, notify=changed)
    def visible(self):
        return self._visible

    @Property(bool, notify=inputBusyChanged)
    def inputBusy(self):
        return self._input_busy

    def _show_busy(self):
        self._busy_timer.start(600)
        if not self._input_busy:
            self._input_busy = True
            self.inputBusyChanged.emit()

    def _clear_busy(self):
        self._busy_timer.stop()
        if self._input_busy:
            self._input_busy = False
            self.inputBusyChanged.emit()

    @Property(bool, notify=changed)
    def ready(self):
        return self._ready_seen and self._state is not None

    @Property(str, notify=changed)
    def purpose(self):
        if self._state and self._state["active"]:
            return layout_purpose(self._state["purpose"], self._state["hint"])
        return self._fallback

    @Property(str, notify=changed)
    def textLanguage(self):
        return self._text_language

    @Property(str, notify=changed)
    def terminalLanguage(self):
        return self._terminal_language

    @Slot(str, bool)
    def setLanguage(self, language, terminal):
        if language not in ("uk", "en", "de", "ru"):
            return
        if terminal:
            self._terminal_language = language
        else:
            self._text_language = language
        self.changed.emit()

    def start(self):
        if self._running:
            return True
        try:
            st = self.runtime.lstat()
            if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid()
                    or stat.S_IMODE(st.st_mode) != 0o700):
                raise OSError("unsafe runtime directory")
            self._lock = os.open(self.runtime / "sklo-keyboard.lock",
                                 os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            st = os.fstat(self._lock)
            if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                    or stat.S_IMODE(st.st_mode) != 0o600):
                raise OSError("unsafe lock")
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            try:
                st = self.path.lstat()
            except FileNotFoundError:
                pass
            else:
                if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid():
                    raise OSError("unsafe socket")
                # The previous owner of our lock is gone. Never remove an
                # arbitrary file or a socket belonging to another user.
                probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                try:
                    probe.settimeout(.05)
                    probe.connect(str(self.path))
                except ConnectionRefusedError:
                    self.path.unlink()
                else:
                    raise OSError("live socket")
                finally:
                    probe.close()
            if not self._server.listen(str(self.path)):
                raise OSError("listen failed")
            os.chmod(self.path, 0o600)
        except OSError:
            self._server.close()
            if self._lock is not None:
                os.close(self._lock)
                self._lock = None
            self.log("Системна клавіатура: безпечний IPC недоступний")
            return False
        self._running = True
        self.suppress_touch()
        self._conflict = False
        self._failures = 0
        self._spawn()
        return True

    def _spawn(self):
        if not self._running or self._conflict or self._process.state() != QProcess.ProcessState.NotRunning:
            return
        self._started_at = time.monotonic()
        self._watchdog.start(5000)
        self._process.start()

    def _startup_timeout(self):
        if not self.ready and self._running:
            self.log("Системна клавіатура: час запуску вичерпано")
            self._abort_connection()
            if self._process.state() != QProcess.ProcessState.NotRunning:
                self._process.kill()
            else:
                self._schedule()

    def _schedule(self):
        self._watchdog.stop()
        if not self._running or self._conflict or self._retry.isActive():
            return
        if time.monotonic() - self._started_at >= 30:
            self._failures = 0
        self._failures += 1
        self._retry.start(min(30000, self.retry_ms * 2**min(self._failures - 1, 4)))

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.log("Системна клавіатура: помічник не запустився")
            self._abort_connection()
            self._schedule()

    def _finished(self, code, _status):
        self._watchdog.stop()
        self._abort_connection()
        if not self._running:
            return
        if code == 42:
            self._conflict = True
            self.log("Системна клавіатура: input-method зайнятий або seat зник; повтори зупинено")
        else:
            self.log("Системна клавіатура: помічник завершився")
            self._schedule()

    def _accept(self):
        while self._server.hasPendingConnections():
            conn = self._server.nextPendingConnection()
            accepted = False
            if self._running and self._socket is None:
                try:
                    with socket.socket(fileno=os.dup(int(conn.socketDescriptor()))) as peer:
                        pid, uid, _gid = struct.unpack("3i", peer.getsockopt(socket.SOL_SOCKET,
                                                                             socket.SO_PEERCRED, 12))
                        accepted = uid == os.getuid() and pid == self._process.processId() and pid > 0
                except (OSError, ValueError, OverflowError):
                    pass
            if not accepted:
                conn.abort()
                conn.deleteLater()
                continue
            self._socket = conn
            conn.setReadBufferSize(MAX_LINE)
            conn.readyRead.connect(self._read)
            conn.disconnected.connect(self._disconnected)
            self._read()

    def _abort_connection(self):
        conn, self._socket = self._socket, None
        if conn is not None:
            conn.readyRead.disconnect(self._read)
            conn.disconnected.disconnect(self._disconnected)
            conn.abort()
            conn.deleteLater()
        self._buf.clear()
        self._ready_seen = False
        self._state = None
        self._target = None
        self._clear_pending()
        self._visible = False
        self.suppress_touch()
        self.contextChanged.emit()
        self.changed.emit()

    def _disconnected(self):
        self._abort_connection()
        # A normal helper exit (including 42) may close its fd before Qt
        # delivers finished. Let that event determine the exit reason.
        if self._running and self._process.state() != QProcess.ProcessState.NotRunning:
            self._watchdog.start(5000)

    def _fault(self):
        self.log("Системна клавіатура: порушення IPC")
        self._abort_connection()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()

    def _read(self):
        if self._socket is None:
            return
        data = bytes(self._socket.readAll())
        self._buf.extend(data)
        while b"\n" in self._buf:
            raw, _, rest = self._buf.partition(b"\n")
            self._buf = bytearray(rest)
            try:
                self._apply(decode_message(raw))
            except (ValueError, TypeError, UnicodeError, RecursionError):
                self._fault()
                return
        if len(self._buf) >= MAX_LINE:
            self._fault()

    def _apply(self, obj):
        kind = obj["type"]
        if kind == "ready":
            if self._ready_seen:
                raise ValueError("duplicate ready")
            self._ready_seen = True
            return
        if not self._ready_seen:
            raise ValueError("state before ready")
        if kind in ("check", "accepted", "rejected"):
            pending = self._pending
            if pending is None or obj["ticket"] != pending[0]:
                return
            if kind == "check":
                if self._pending_valid(pending):
                    self.authorizationRequested.emit(pending)
                else:
                    self.hide()
            elif kind == "accepted":
                if not self._pending_valid(pending):
                    self.hide()
                    return
                self._finish_pending()
                # Give already arriving IM done/state feedback a chance to
                # update serial before encoding the next command. This is
                # pacing, not a delivery guarantee or a retry.
                if self._queue_allowed():
                    # Active IM feedback (surrounding_text+done, e.g. Chrome)
                    # may arrive asynchronously, also after a cursor series.
                    # Wait for the next state, which restarts the drain at
                    # once, or for clients that send none, 50 ms.
                    # Inactive fallback has no such feedback to await.
                    self._drain_timer.start(QUEUE_SETTLE_MS if self._state["active"] else 0)
            else:
                self.suppress_touch()
                self.hide()
            return
        old = self._state
        if old is not None and obj["serial"] != ((old["serial"] + 1) & MAX_U32):
            raise ValueError("serial gap")
        if old is not None and obj["epoch"] not in (old["epoch"], (old["epoch"] + 1) & MAX_U32):
            raise ValueError("epoch gap")
        new_context = old is None or old["epoch"] != obj["epoch"] or old["active"] != obj["active"]
        policy_changed = old is not None and (old["purpose"], old["hint"]) != (obj["purpose"], obj["hint"])
        if new_context or policy_changed:
            self.hide()
            if not self._ready_seen or self._socket is None:
                return
        elif self._pending is not None:
            # A serial advance while a ticket is unconfirmed invalidates
            # that ticket. Its execution is uncertain: never replay it or
            # carry its successors across the invalidation.
            self._clear_pending()
            self._show_busy()
        self._state = obj
        if self._drain_timer.isActive() and self._pending is None:
            # Fresh serial in the same context; drain after the read batch,
            # never in the middle of processing incoming IPC frames.
            self._drain_timer.start(0)
        if obj["active"]:
            self._inactive_blocked = self.purpose in ("password", "pin", "terminal")
        self._watchdog.stop()
        if new_context:
            # Never carry a keyboard into an unverified new IM context.
            # Missing BOOTTIME evidence means manual mode only.
            activated = obj.get("activation_ns", 0)
            self._activated = activated if obj["active"] else 0
            self._tap = None
            if self._activated and not self._tap_watch.directories():
                self._tap_watch.addPath(self._tap_dir)  # recreated with its service
            self._visible = False
            self.contextChanged.emit()
        if policy_changed and not new_context:
            self.contextChanged.emit()
        self.changed.emit()
        if new_context and obj["active"]:
            if not self._allowed:
                self.report_refusal("auto", "blocked")
            elif not activated:
                self.report_refusal("auto", "activation")
            else:
                self.activationRequested.emit((obj["epoch"], activated))

    def _tap_wanted(self):
        return (self._allowed and self.ready and self._activated > 0
                and self._state["active"] and not self._visible)

    @Slot()
    def _tap_changed(self):
        if not self._tap_wanted():
            return
        tap = self._tap_reader()
        if tap is None or tap.stamp <= max(self._tap_seen, self._activated, self._touch_floor):
            return
        self._tap_seen = tap.stamp
        self._tap = (self._state["epoch"], tap)
        self._tap_settle.start(TAP_SETTLE_MS)

    @Slot()
    def _tap_settled(self):
        pending, self._tap = self._tap, None
        if pending is None or not self._tap_wanted() or self._state["epoch"] != pending[0]:
            return
        touch = self.touch_reader()
        if touch is not None and touch.stamp > pending[1].stamp + SAME_CONTACT_NS:
            return  # already scrolling or tapping elsewhere
        self.tapRequested.emit(pending)

    def report_refusal(self, mode, reason):
        # Only constant reason codes from the policy; no IPC data, titles,
        # identities or input. Bound both rate and the number of log keys.
        key = (mode, reason)
        now = self._boot_clock()
        previous = self._refusal_log.get(key)
        if previous is None or now - previous >= 5_000_000_000:
            self._refusal_log[key] = now
            self.log(f"Системна клавіатура: {mode} {reason}")

    def report_measure(self, decision, touch_ns, check_ns):
        # Calibration only: one decision word and two durations in whole
        # milliseconds. No text, identity or coordinates; rate-limited like
        # refusals, separately for each decision word.
        key = ("auto", decision)
        now = self._boot_clock()
        previous = self._refusal_log.get(key)
        if previous is None or now - previous >= 5_000_000_000:
            self._refusal_log[key] = now
            self.log(f"Системна клавіатура: auto {decision} "
                     f"touch={touch_ns // 1_000_000}ms check={check_ns // 1_000_000}ms")

    @Slot()
    def suppress_touch(self):
        # Menu hide, overlays, helper restart: do not reuse an old tap.
        self._touch_floor = max(self._touch_floor, self._boot_clock())

    def show_automatic(self, epoch, activated, touch, expected, observed, focus_since):
        if not self._allowed:
            reason = "blocked"
        elif not self.ready:
            reason = "not-ready"
        elif self._state["epoch"] != epoch or not self._state["active"]:
            reason = "context"
        elif self._visible:
            reason = "visible"
        else:
            now = self._boot_clock()
            floor = max(self._touch_floor, focus_since)
            if isinstance(touch, TapIntent):
                reason = tap_refusal(touch, expected, observed, self._activated, now, floor)
                if reason is None:
                    self.report_measure("tap-show", now - touch.stamp, 0)
                    return self.show_manual(expected, mode="auto")
                self.report_refusal("auto", reason)
                return False
            reason = touch_refusal(touch, expected, observed, activated, now, floor)
            if reason is None:
                self._touch_floor = touch.stamp  # consume this event only once
                shown = self.show_manual(expected, mode="auto")
                if shown:
                    self.report_measure("show", activated - touch.stamp, now - activated)
                return shown
            if reason in ("touch-expired", "check-expired"):
                # touch_refusal has verified the types and the ordering
                # stamp <= activated <= now before these two reasons.
                self.report_measure(reason, activated - touch.stamp, now - activated)
                return False
        self.report_refusal("auto", reason)
        return False

    def set_allowed(self, allowed):
        allowed = bool(allowed)
        if allowed != self._allowed:
            self.suppress_touch()
        self._allowed = allowed
        if not self._allowed:
            self.hide()

    def set_fallback(self, app_id):
        value = "terminal" if app_id == "qterminal" else "text"
        if value != self._fallback:
            self.hide()
            self._fallback = value
            self.contextChanged.emit()
            self.changed.emit()

    def _write_frame(self, line):
        # QLocalSocket.write queues asynchronously; never waitForBytesWritten.
        if (self._socket is None or self._socket.bytesToWrite() + len(line) > MAX_LINE
                or self._socket.write(line) != len(line)):
            self._fault()
            return False
        return True

    def _finish_pending(self):
        self._pending = None
        self._input_deadline.stop()

    def _clear_pending(self):
        self._finish_pending()
        self._drain_timer.stop()
        self._queue.clear()
        self._clear_busy()

    def _queue_context(self):
        return (self._state["epoch"], self._state["active"],
                self._state["purpose"], self._state["hint"],
                self._generation, self._target)

    def _queue_allowed(self):
        return self.purpose not in ("password", "pin", "terminal")

    def _drain_queue(self):
        if self._pending is not None or not self._queue:
            return
        if (not self._visible or not self._allowed or not self.ready
                or self._target is None or self._restricted_inactive()
                or not self._queue_allowed()):
            self._clear_pending()
            return
        context, action, value, ctrl, alt, repeat, _serial = self._queue.popleft()
        # A plain serial advance inside the same epoch/context is ordinary
        # input-method feedback: keep the queued series. Each one is still
        # dispatched with the current serial and needs its own check,
        # fresh GET_TREE and allow. Any context change clears the queue.
        if context != self._queue_context():
            self._clear_pending()
            return
        if not self._dispatch(action, value, ctrl, alt, repeat):
            self._clear_pending()
            if self._visible:
                self._show_busy()

    def _change_target(self, identity):
        self._clear_pending()
        self._generation += 1
        self._target = None
        try:
            line = frame(dict(v=3, op="focus", **focus_fields(self._generation, identity)))
        except (ValueError, UnicodeError):
            self._fault()
            return False
        if not self._write_frame(line):
            return False
        self._target = identity
        return True

    def _restricted_inactive(self):
        return not self._state["active"] and (self._inactive_blocked or
                                               self.purpose in ("password", "pin", "terminal"))

    def show_manual(self, identity, *, mode="menu"):
        if not self._allowed:
            reason = "blocked"
        elif not self.ready:
            reason = "not-ready"
        elif identity is None:
            reason = "no-focus"
        elif self._restricted_inactive():
            reason = "restricted-inactive"
        else:
            reason = None
        if reason is not None:
            self.report_refusal(mode, reason)
            self.hide()
            return False
        if not self._change_target(identity):
            self.report_refusal(mode, "ipc")
            return False
        self.suppress_touch()
        self._visible = True
        self.changed.emit()
        return True

    @Slot()
    def toggle(self):
        # Opening requires a verified target from WindowObserver.
        if self._visible:
            self.suppress_touch()
            self.hide()

    @Slot()
    def hide(self):
        was_visible = self._visible
        if was_visible:
            # The tap on the panel's own hide button is not a request
            # to reopen it on a later IM activation.
            self.suppress_touch()
        had_target = self._target is not None
        self._visible = False
        self._clear_pending()
        if had_target:
            self._change_target(None)
        if was_visible:
            self.contextChanged.emit()
            self.changed.emit()

    def _pending_valid(self, pending):
        return (self._pending == pending and self._visible and self._allowed and self.ready
                and self._target is not None and not self._restricted_inactive()
                and pending[1:] == (self._state["epoch"], self._state["serial"],
                                    self._state["active"], self._generation, self._target))

    def authorize(self, pending, checked_ns):
        if (not self._pending_valid(pending) or not 0 < checked_ns < 2**63
                or not 0 <= self._boot_clock() - checked_ns <= 100_000_000):
            return False
        ticket, epoch, serial, active, generation, identity = pending
        return self._write_frame(frame(dict(command_header("allow", ticket, epoch, serial, active,
                                                           generation, identity), checked_ns=checked_ns)))

    def _command(self, ticket, action, value, ctrl, alt, repeat):
        pending = (ticket, self._state["epoch"], self._state["serial"],
                   self._state["active"], self._generation, self._target)
        line = encode_command(pending[1], action, value, ctrl, alt, ticket=pending[0],
                              serial=pending[2], active=pending[3],
                              generation=pending[4], identity=pending[5], repeat=repeat)
        return pending, line

    def _dispatch(self, action, value, ctrl, alt, repeat):
        try:
            pending, line = self._command(self._ticket + 1, action, value, ctrl, alt, repeat)
        except (ValueError, UnicodeError):
            return False
        self._ticket = pending[0]
        self._pending = pending
        self._input_deadline.start(500)
        return self._write_frame(line)

    @Slot(str, str, bool, bool, result=bool)
    @Slot(str, str, bool, bool, int, result=bool)
    def send(self, action, value, ctrl=False, alt=False, repeat=1):
        if not self._visible:
            return False
        # Each panel command consumes its own tap, even if queued or
        # refused. In particular Enter can cause a page to autofocus.
        self.suppress_touch()
        if not self._allowed or not self.ready or self._target is None:
            return False
        if self._restricted_inactive():
            self.hide()
            return False
        if self.purpose in ("password", "pin") and value in ("↑", "↓") and action in ("cursor", "special"):
            return False
        if (ctrl or alt) and self.purpose != "terminal":
            return False
        # Validate before retaining any payload; each actual dispatch gets
        # a new ticket and current serial, not a stale encoded frame.
        try:
            self._command(self._ticket + 1, action, value, ctrl, alt, repeat)
        except (ValueError, UnicodeError):
            return False
        if self._pending is not None or self._queue or self._drain_timer.isActive():
            context, serial = self._queue_context(), self._state["serial"]
            if action == "cursor" and self._queue:
                last = self._queue[-1]
                if (last[:3] == (context, action, value) and last[-1] == serial
                        and last[-2] + repeat <= 32):
                    self._queue[-1] = (*last[:-2], last[-2] + repeat, serial)
                    return True
            if not self._queue_allowed() or len(self._queue) >= MAX_QUEUED:
                self._show_busy()
                return False
            self._queue.append((context, action, value, ctrl, alt, repeat, serial))
            return True
        return self._dispatch(action, value, ctrl, alt, repeat)

    @Slot()
    def stop(self):
        self._running = False
        self._retry.stop()
        self._watchdog.stop()
        self._abort_connection()
        if self._process.state() != QProcess.ProcessState.NotRunning:
            self._process.kill()
            self._process.waitForFinished(500)
        self._server.close()
        if self._lock is not None:
            os.close(self._lock)
            self._lock = None
