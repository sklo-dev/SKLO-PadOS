# SPDX-License-Identifier: GPL-2.0-or-later
"""Bounded PTY transport and pyte screen, no Qt. Linux only."""
import codecs
import errno
import fcntl
import os
import pwd
import re
import select
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
from itertools import groupby
from pathlib import Path

MAX_COLS, MAX_ROWS, HISTORY = 160, 80, 500
MAX_INPUT = 65536
READ_SIZE, READ_BUDGET, READ_INTERVAL = 4096, 8192, .020
FRAME_INTERVAL = .050
CONTROL_LIMIT, CONTROL_TIMEOUT = 4096, .500
SHUTDOWN_INTERVAL = .250
SUPERVISOR_TIMEOUT = 1.5
KEYS = {"Esc": b"\x1b", "Tab": b"\t", "Enter": b"\r", "Backspace": b"\x7f",
        "Delete": b"\x1b[3~", "Home": b"\x1b[H", "End": b"\x1b[F",
        "PageUp": b"\x1b[5~", "PageDown": b"\x1b[6~", "Insert": b"\x1b[2~"}
# xterm-256color: SS3 F1–F4, CSI tilde F5–F12.
FUNCTION_KEYS = {f"F{i}": b"\x1bO" + bytes([ord("P")+i-1]) for i in range(1,5)}
FUNCTION_KEYS.update({f"F{i}": b"\x1b[" + str(n).encode() + b"~"
                      for i,n in enumerate((15,17,18,19,20,21,23,24),5)})
ARROWS = {"↑": b"A", "↓": b"B", "→": b"C", "←": b"D"}


def key_bytes(key, ctrl=False, alt=False, application=False):
    if key in ("\n", "\r", "\r\n"):
        key = "Enter"
    if key in ARROWS:
        code = ARROWS[key]
        if ctrl or alt:
            return b"\x1b[1;" + str(1 + 4*bool(ctrl) + 2*bool(alt)).encode() + code
        return (b"\x1bO" if application else b"\x1b[") + code
    if key in ("Home","End") or key in FUNCTION_KEYS or key in ("Insert","Delete","PageUp","PageDown"):
        data = FUNCTION_KEYS[key] if key in FUNCTION_KEYS else KEYS[key]
        if ctrl or alt:
            modifier=str(1 + 4*bool(ctrl) + 2*bool(alt)).encode()
            if data.endswith(b"~"):
                return data[:-1] + b";" + modifier + b"~"
            return b"\x1b[1;" + modifier + data[-1:]
        if application and key in ("Home","End"):
            return b"\x1bO" + data[-1:]
        return data
    if key in KEYS:
        data = KEYS[key]
    elif isinstance(key, str) and 0 < len(key) <= 64 and key.isprintable():
        if ctrl:
            if len(key) != 1 or len(key.upper()) != 1 or key.upper() not in "@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_? ":
                return b""
            data = bytes([127 if key == "?" else ord(key.upper()) & 31])
        else:
            data = key.encode("utf-8")
    else:
        return b""
    return (b"\x1b" if alt else b"") + data


def paste_bytes(text, bracketed=False):
    if not isinstance(text, str) or len(text) > MAX_INPUT:
        raise ValueError("Буфер завеликий")
    # Never paste ESC/control commands from untrusted clipboard. Multiline is
    # allowed only after explicit UI confirmation; the shell may execute it.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if any((ord(c) < 32 and c not in "\n\t") or 127 <= ord(c) <= 159 for c in text):
        raise ValueError("Буфер містить керівні символи")
    data = text.encode("utf-8")
    if bracketed:
        data = b"\x1b[200~" + data + b"\x1b[201~"
    if len(data) > MAX_INPUT:
        raise ValueError("Буфер завеликий")
    return data


def dimensions(cols, rows):
    return max(10, min(MAX_COLS, int(cols))), max(4, min(MAX_ROWS, int(rows)))


def resize_fd(fd, cols, rows):
    cols, rows = dimensions(cols, rows)
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


def shell_path():
    shell = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell or "/bin/bash"
    if not os.path.isabs(shell) or not os.path.isfile(shell) or not os.access(shell, os.X_OK):
        shell = "/bin/bash"
    return shell


def child_shell():
    # Ігноровані сигнали успадковуються через exec: без цього ^C у вкладці міг би не діяти.
    for number in (signal.SIGINT, signal.SIGQUIT, signal.SIGTSTP, signal.SIGTTIN, signal.SIGTTOU):
        signal.signal(number, signal.SIG_DFL)
    os.setsid()
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    os.tcsetpgrp(0, os.getpgrp())
    shell = shell_path()
    os.execv(shell, [shell, "-i"])


def process_name(pid):
    """Kernel short name (at most 15 bytes); chosen by the process, so untrusted."""
    try:
        with open(f"/proc/{pid}/comm", "rb") as stream:
            name = stream.read(64).decode("utf-8", "replace")
    except OSError:
        return ""
    return "".join(c for c in name if c.isprintable())[:15]


def report_inaccessible(pid, reported):
    if pid not in reported:
        reported.add(pid)
        print(f"Термінал: немає доступу до процесу {pid} під час завершення сеансу", file=sys.stderr)


def session_members(sid, reported):
    with os.scandir("/proc") as entries:
        for entry in entries:
            if entry.name.isdecimal():
                pid = int(entry.name)
                try:
                    if os.getsid(pid) == sid:
                        yield pid
                except ProcessLookupError:
                    pass
                except PermissionError:
                    report_inaccessible(pid, reported)


def signal_member(pid, sid, sig, reported):
    """Return whether this signal attempt is finished for the current stage."""
    try:
        fd = os.pidfd_open(pid)
        try:
            # Recheck after opening the pidfd. A recycled PID must not receive
            # the signal, even if a job exits between discovery and delivery.
            if os.getsid(pid) != sid:
                return False
            signal.pidfd_send_signal(fd, sig)
        finally:
            os.close(fd)
    except ProcessLookupError:
        pass
    except PermissionError:
        report_inaccessible(pid, reported)
    return True


def supervise(slave, shutdown):
    # This interpreter is single-threaded. As a Linux child subreaper, it
    # adopts and reaps shell jobs that lose their parent during shutdown.
    import ctypes

    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        raise OSError(ctypes.get_errno(), "prctl")
    shell = os.fork()
    if shell == 0:
        try:
            os.close(shutdown)
            for fd in (0, 1, 2):
                os.dup2(slave, fd)
            os.close(slave)
            child_shell()
        finally:
            os._exit(127)
    os.close(slave)
    fd = os.pidfd_open(shell)
    try:
        select.select([shutdown, fd], [], [])
        reported = set()
        # Keep the leader unreaped while scanning so its session ID cannot
        # be reused. Each stage reaches all process groups in that session.
        for sig in (signal.SIGHUP, signal.SIGTERM, signal.SIGKILL):
            deadline = time.monotonic() + SHUTDOWN_INTERVAL
            attempted = set()
            while True:
                children = set(session_members(shell, reported)) - {shell}
                attempted.intersection_update(children | {shell})
                for pid in tuple(children):
                    try:
                        reaped, _ = os.waitpid(pid, os.WNOHANG)
                    except ChildProcessError:
                        continue
                    if reaped:
                        children.remove(pid)
                        attempted.discard(pid)
                if not children and select.select([fd], [], [], 0)[0]:
                    os.waitpid(shell, 0)
                    return 0
                for pid in (children | {shell}) - attempted:
                    if signal_member(pid, shell, sig, reported):
                        attempted.add(pid)
                if time.monotonic() >= deadline:
                    break
                time.sleep(.015)
        # The shell may have exited while an uninterruptible job remained.
        os.waitpid(shell, os.WNOHANG)
        return 1
    finally:
        os.close(fd)
        os.close(shutdown)


class Pty:
    def __init__(self, cols, rows, home=None):
        self.fd, slave = os.openpty()
        try:
            resize_fd(slave, cols, rows)
            os.set_blocking(self.fd, False)
            env = {key: value for key, value in os.environ.items()
                   if not key.startswith(("QT_", "QML_", "SKLO_")) and key not in ("COLUMNS", "LINES")}
            env["TERM"] = "xterm-256color"
            shutdown, self.shutdown = os.pipe()
            try:
                self.process = subprocess.Popen(
                    [sys.executable, "-B", str(Path(__file__).resolve()), "--supervise", str(slave), str(shutdown)],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    pass_fds=(slave, shutdown), start_new_session=True, env=env, cwd=home or Path.home())
            except BaseException:
                os.close(self.shutdown)
                raise
            finally:
                os.close(shutdown)
        except BaseException:
            os.close(self.fd)
            raise
        finally:
            os.close(slave)

    def read(self, size=8192):
        try:
            return os.read(self.fd, size)
        except BlockingIOError:
            return None
        except OSError as exc:
            if exc.errno == errno.EIO:
                return b""  # Linux slave closed
            raise

    def write(self, data):
        try:
            return os.write(self.fd, data)
        except BlockingIOError:
            return 0
        except OSError as exc:
            if exc.errno == errno.EIO:
                return None
            raise

    def resize(self, cols, rows):
        resize_fd(self.fd, cols, rows)

    def close(self):
        if self.fd is None:
            return self.process.poll() == 0
        fd, self.fd = self.fd, None
        try:
            # The kernel can hang up the controlling terminal even if the
            # supervisor lacks permission to signal a foreground process.
            os.close(fd)
        finally:
            os.close(self.shutdown)
        try:
            return self.process.wait(timeout=SUPERVISOR_TIMEOUT) == 0
        except subprocess.TimeoutExpired:
            # Leave cleanup to the supervisor. Retain its wait even after
            # the tab and PTY are gone so a late exit gets reaped.
            threading.Thread(target=self.process.wait, daemon=True, name="sklo-pty-reap").start()
            return False


ANSI_NAMES = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "white")
ANSI = frozenset(ANSI_NAMES)
HEX = re.compile(r"[0-9a-fA-F]{6}\Z")
SIMPLE_RUN = re.compile(r"[ -~\u0400-\u0482\u048a-\u052f]+\Z")


def color(value):
    if value in ANSI or value.startswith("bright-") and value[7:] in ANSI:
        return value
    return "#" + value if HEX.fullmatch(value) else ""


class ControlFilter:
    """Discard OSC/DCS/APC/PM/SOS, including clipboard and title commands."""
    STRINGS = "\x9d\x90\x9f\x9e\x98"
    SPECIAL = re.compile(r"[\x1b\x90\x98\x9c-\x9f\udc80-\udcff]")
    RAW_BYTE = re.compile(r"[\udc80-\udcff]")

    def __init__(self):
        # Surrogate escapes distinguish isolated C1 bytes from valid UTF-8
        # continuation bytes, even when a multibyte character spans reads.
        self.decoder = codecs.getincrementaldecoder("utf-8")("surrogateescape")
        self.state = "normal"
        self.osc = False
        self.length = 0
        self.deadline = None

    def reset(self):
        self.state = "normal"
        self.deadline = None

    def expire(self, now):
        if self.deadline is not None and now >= self.deadline:
            self.reset()

    def start_string(self, osc, now):
        self.state, self.osc = "string", osc
        self.length = 0
        self.deadline = now + CONTROL_TIMEOUT

    @staticmethod
    def raw_byte(match):
        byte = ord(match[0]) - 0xdc00
        return chr(byte) if byte in (0x90, 0x98, 0x9c, 0x9d, 0x9e, 0x9f) else "\ufffd"

    def feed(self, data, now=None):
        now = time.monotonic() if now is None else now
        self.expire(now)
        decoded = self.decoder.decode(data)
        if self.state == "normal" and not self.SPECIAL.search(decoded):
            return decoded
        out = []
        for c in self.RAW_BYTE.sub(self.raw_byte, decoded):
            if self.deadline is not None:
                self.length += 1
                if self.state == "string-escape" and c == "c":
                    self.reset()
                    out.append("\x1bc")  # RIS also resets the terminal itself.
                elif (c in "\x18\x1a\x9c" or (self.osc and c == "\x07")
                      or (self.state == "string-escape" and c == "\\")
                      or self.length >= CONTROL_LIMIT):
                    self.reset()
                else:
                    self.state = "string-escape" if c == "\x1b" else "string"
            elif self.state == "escape":
                if c in "]P_^X":
                    self.start_string(c == "]", now)
                elif c != "\x1b":
                    out.extend(("\x1b", c))
                    self.state = "normal"
            elif c == "\x1b":
                self.state = "escape"
            elif c in self.STRINGS:
                self.start_string(c == "\x9d", now)
            elif c != "\x9c":
                out.append(c)
        return "".join(out)


class Screen:
    def __init__(self, cols, rows, reply):
        import pyte
        from pyte import modes
        from pyte.screens import Cursor

        class BoundedScreen(pyte.HistoryScreen):
            alternate = False
            other_buffer = None
            saved_cursor_modes = None

            def write_process_input(self, data):
                reply(data.encode("utf-8"))

            def set_title(self, title):
                pass

            def set_icon_name(self, name):
                pass

            def save_cursor(self):
                if len(self.savepoints) < 16:
                    super().save_cursor()

            def reset(self):
                if self.alternate:
                    self.swap_buffer()
                self.alternate = False
                self.other_buffer = None
                self.saved_cursor_modes = None
                self.savepoints.clear()
                super().reset()

            def swap_buffer(self):
                if self.other_buffer is None:
                    blank = self.buffer.copy()
                    blank.clear()
                    self.other_buffer = (blank, Cursor(0, 0), [], None,
                                         self.g0_charset, self.g1_charset, self.charset)
                state = (self.buffer, self.cursor, self.savepoints, self.margins,
                         self.g0_charset, self.g1_charset, self.charset)
                (self.buffer, self.cursor, self.savepoints, self.margins,
                 self.g0_charset, self.g1_charset, self.charset) = self.other_buffer
                self.other_buffer = state
                self.dirty.update(range(self.lines))

            def set_mode(self, *values, **kwargs):
                for value in values:
                    if kwargs.get("private") and value in (47, 1047, 1049):
                        if not self.alternate:
                            if value == 1049:
                                self.other_buffer = None
                            self.swap_buffer()
                            self.alternate = True
                            if value == 1049:
                                self.saved_cursor_modes = self.mode & {modes.DECOM, modes.DECAWM}
                    else:
                        super().set_mode(value, **kwargs)

            def reset_mode(self, *values, **kwargs):
                for value in values:
                    if kwargs.get("private") and value in (47, 1047, 1049):
                        if self.alternate:
                            self.swap_buffer()
                            self.alternate = False
                            if value in (1047, 1049):
                                self.other_buffer = None
                            if self.saved_cursor_modes is not None:
                                self.mode.difference_update((modes.DECOM, modes.DECAWM))
                                self.mode.update(self.saved_cursor_modes)
                                self.saved_cursor_modes = None
                    else:
                        super().reset_mode(value, **kwargs)

            def resize(self, lines=None, columns=None):
                if self.other_buffer is not None:
                    old_lines, old_columns = self.lines, self.columns
                    self.swap_buffer()
                    self.resize_buffer(lines, columns)
                    self.lines, self.columns = old_lines, old_columns
                    self.swap_buffer()
                self.resize_buffer(lines, columns)

            def resize_buffer(self, lines, columns):
                # pyte uses save_cursor internally when shrinking the screen.
                # Give it a temporary stack so the cap on DECSC can't pop a savepoint.
                saved, self.savepoints = self.savepoints, []
                super().resize(lines, columns)
                self.savepoints = saved
                self.ensure_hbounds()
                self.ensure_vbounds()

            def index(self):
                if self.alternate:
                    pyte.Screen.index(self)
                else:
                    super().index()

            def reverse_index(self):
                if self.alternate:
                    pyte.Screen.reverse_index(self)
                else:
                    super().reverse_index()

            def erase_in_display(self, how=0, private=False):
                pyte.Screen.erase_in_display(self, how, private)
                if how == 3 and not self.alternate:
                    self._reset_history()

            def select_graphic_rendition(self, *attrs, private=False):
                # Private CSI ... m is an xterm query, not an SGR update.
                if private:
                    return
                if not attrs:
                    super().select_graphic_rendition()
                    return
                # Preserve the distinction pyte 0.8 collapses for SGR 90–107
                # and route indexed colors 0–15 through the same theme palette.
                index = 0
                while index < len(attrs):
                    code = attrs[index]
                    end = index + 1
                    if 90 <= code <= 97 or 100 <= code <= 107:
                        role = "fg" if code < 100 else "bg"
                        name = "bright-" + ANSI_NAMES[code % 10]
                        self.cursor.attrs = self.cursor.attrs._replace(**{role: name})
                    elif code in (38, 48) and end < len(attrs):
                        kind = attrs[end]
                        end = min(len(attrs), end + {5: 2, 2: 4}.get(kind, 1))
                        if kind == 5 and index + 2 < end and attrs[index + 2] < 16:
                            number = attrs[index + 2]
                            name = ("bright-" if number >= 8 else "") + ANSI_NAMES[number % 8]
                            role = "fg" if code == 38 else "bg"
                            self.cursor.attrs = self.cursor.attrs._replace(**{role: name})
                        else:
                            super().select_graphic_rendition(*attrs[index:end])
                    else:
                        super().select_graphic_rendition(code)
                    index = end

        self.wcwidth = pyte.screens.wcwidth
        self.screen = BoundedScreen(cols, rows, history=HISTORY)
        self.stream = pyte.Stream(self.screen)
        self.filter = ControlFilter()
        self.offset = 0
        self.cache = []
        self.seq = 0

    def feed(self, data):
        decoded = self.filter.feed(data)
        if decoded:
            self.bottom()
            self.stream.feed(decoded)
        return bool(decoded)

    def resize(self, cols, rows):
        self.bottom()
        self.screen.resize(lines=rows, columns=cols)
        self.cache = []

    def page(self, direction):
        s = self.screen
        if s.alternate:
            return False
        offset = max(0, min(len(s.history.top), self.offset - direction * max(1, s.lines//2)))
        if offset == self.offset:
            return False
        self.offset = offset
        s.dirty.update(range(s.lines))
        return True

    def clear(self):
        """Forget output and scrollback, keeping the cursor line; nothing is sent to the PTY."""
        s = self.screen
        if s.alternate:
            return False
        self.bottom()
        line = s.buffer.get(s.cursor.y)
        s.buffer.clear()
        if line is not None:
            s.buffer[0] = line
        s.cursor.y = 0
        s.history.top.clear()
        s.history.bottom.clear()
        s.dirty.update(range(s.lines))
        return True

    def bottom(self):
        if self.offset:
            self.offset = 0
            self.screen.dirty.update(range(self.screen.lines))
            return True
        return False

    def snapshot(self):
        s = self.screen
        if len(self.cache) != s.lines:
            self.cache = [None] * s.lines
            s.dirty.update(range(s.lines))
        history = list(s.history.top) if self.offset else []
        for y in tuple(s.dirty):
            if not 0 <= y < s.lines:
                continue
            index = y - self.offset
            line = history[len(history)+index] if index < 0 else s.buffer[index]
            # Ordinary Latin and Cyrillic use the same run representation.
            # Complex glyphs keep their cell offsets across wide-glyph stubs.
            runs = []
            start = 0
            for style, chars in groupby((line[x] for x in range(s.columns)), key=lambda c: c[1:]):
                fg, bg, *attrs = style
                cells = [c.data[:16] for c in chars]
                text = "".join(cells)
                glyphs = ()
                if len(text) != len(cells) or (not text.isascii() and not SIMPLE_RUN.fullmatch(text)):
                    glyphs = tuple((x, data, max(1, self.wcwidth(data[0])))
                                   for x, data in enumerate(cells) if data and data != " ")
                runs.append((start, len(cells), text, color(fg), color(bg), *attrs, glyphs))
                start += len(cells)
            row = tuple(runs)
            if row != self.cache[y]:
                self.cache[y] = row
        s.dirty.clear()
        self.seq += 1
        return (self.seq, tuple(self.cache), min(s.columns-1, s.cursor.x), s.cursor.y,
                bool(s.cursor.hidden or self.offset), bool(self.offset))


class Session:
    """One worker owns PTY/parser; GUI only exchanges bounded snapshots."""
    def __init__(self, cols=80, rows=24, home=None):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.wake_read, self.wake_write = os.pipe2(os.O_NONBLOCK | os.O_CLOEXEC)
        self.pending = bytearray()
        self.size = dimensions(cols, rows)
        self.pages = 0
        self.go_bottom = False
        self.clear_screen = False
        self.fd = None  # PTY master, only while the worker keeps it open.
        self.latest = None
        self.modes = (False, False)
        self.status = "Запуск…"
        self.alive = True
        self.thread = threading.Thread(target=self._run, args=(home,), daemon=True, name="sklo-pty")
        try:
            self.thread.start()
        except BaseException:
            os.close(self.wake_read)
            os.close(self.wake_write)
            raise

    def wake(self):
        # Called under the lock shared with descriptor cleanup. A full
        # pipe already guarantees that the worker will wake up.
        if self.wake_write is not None:
            try:
                os.write(self.wake_write, b"\0")
            except BlockingIOError:
                pass

    def send(self, data):
        with self.lock:
            if not self.alive or self.stop.is_set() or len(self.pending) + len(data) > MAX_INPUT:
                return False
            self.pending.extend(data)
            self.pages = 0
            self.go_bottom = True
            self.wake()
            return True

    def resize(self, cols, rows):
        with self.lock:
            self.size = dimensions(cols, rows)
            self.wake()

    def page(self, direction):
        with self.lock:
            if direction:
                self.pages = max(-8, min(8, self.pages + direction))
            else:
                self.pages = 0
                self.go_bottom = True
            self.wake()

    def clear(self):
        with self.lock:
            self.clear_screen = True
            self.wake()

    def activity(self):
        """(name, busy, session id) of the foreground group, or None if unknown."""
        with self.lock:
            if self.fd is None:
                return None
            try:
                group = os.tcgetpgrp(self.fd)
            except OSError:
                return None
        if group <= 0:
            return None
        try:
            leader = os.getsid(group)
        except OSError:
            return None
        name = process_name(group)
        busy = group != leader or name not in (os.path.basename(shell_path())[:15], "bash")
        return name, busy, leader

    def running(self):
        """Whether closing would end anything besides an idle shell. Unsure means yes."""
        info = self.activity()
        if info is None:
            return True
        _, busy, leader = info
        if busy:
            return True
        try:
            return any(pid != leader for pid in session_members(leader, set()))
        except OSError:
            return True

    def state(self):
        with self.lock:
            return self.latest, self.alive, self.status, self.modes

    def close(self):
        with self.lock:
            self.stop.set()
            self.wake()

    def publish(self, screen):
        snap = screen.snapshot()
        modes = screen.screen.mode
        with self.lock:
            self.latest = snap
            self.modes = ((1 << 5) in modes, (2004 << 5) in modes)

    def _run(self, home):
        pty = None
        status = "Сеанс завершено"
        try:
            if self.stop.is_set():
                return
            cols, rows = self.size
            screen = Screen(cols, rows, self.send)
            pty = Pty(cols, rows, home)
            with self.lock:
                self.status = ""
                self.fd = pty.fd
            next_frame = next_read = burst_expires = 0.0
            burst_size = 0
            changed = True
            while not self.stop.is_set():
                with self.lock:
                    size = self.size
                    pages, self.pages = self.pages, 0
                    go_bottom, self.go_bottom = self.go_bottom, False
                    clear, self.clear_screen = self.clear_screen, False
                    data = bytes(self.pending[:READ_SIZE])
                if size != (cols, rows):
                    cols, rows = size
                    screen.resize(cols, rows)
                    pty.resize(cols, rows)
                    changed = True
                if clear:
                    changed = screen.clear() or changed
                if go_bottom:
                    changed = screen.bottom() or changed
                if pages:
                    changed = screen.page(pages) or changed
                now = time.monotonic()
                screen.filter.expire(now)
                if changed and now >= next_frame:
                    self.publish(screen)
                    next_frame = time.monotonic() + FRAME_INTERVAL
                    changed = False

                # Deliberately leave PTY backpressure in place until the
                # next read slot. Input and other requests can wake us meanwhile.
                now = time.monotonic()
                read_fds = [self.wake_read]
                deadlines = []
                if now >= next_read:
                    read_fds.append(pty.fd)
                else:
                    deadlines.append(next_read)
                if changed:
                    deadlines.append(next_frame)
                if screen.filter.deadline is not None:
                    deadlines.append(screen.filter.deadline)
                timeout = max(0, min(deadlines) - now) if deadlines else None
                readable, writable, _ = select.select(read_fds, [pty.fd] if data else [], [], timeout)
                if self.wake_read in readable:
                    os.read(self.wake_read, 8192)
                if self.stop.is_set():
                    break
                if writable:
                    written = pty.write(data)
                    if written is None:
                        break
                    with self.lock:
                        del self.pending[:written]
                if pty.fd in readable:
                    if time.monotonic() >= burst_expires:
                        burst_size = 0
                    chunk = pty.read(min(READ_SIZE, READ_BUDGET - burst_size))
                    if chunk == b"":
                        break
                    if chunk:
                        changed = screen.feed(chunk) or changed
                        burst_size += len(chunk)
                        burst_expires = time.monotonic() + READ_INTERVAL
                        if burst_size >= READ_BUDGET:
                            next_read = burst_expires
                            burst_size = 0

            if changed:
                self.publish(screen)
        except ImportError:
            status = "Потрібен пакет python3-pyte"
        except Exception as exc:
            status = "Помилка термінала: " + type(exc).__name__
        finally:
            with self.lock:
                self.fd = None  # before close: activity() must not see a reused descriptor
            if pty:
                try:
                    if not pty.close():
                        status = "Процеси сеансу не підтвердили завершення"
                except OSError:
                    status = "Помилка завершення PTY"
            with self.lock:
                self.alive, self.status = False, status
                self.pending.clear()
                os.close(self.wake_read)
                os.close(self.wake_write)
                self.wake_write = None


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--supervise":
    sys.exit(supervise(int(sys.argv[2]), int(sys.argv[3])))
