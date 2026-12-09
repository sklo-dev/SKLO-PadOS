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
from pathlib import Path

MAX_COLS, MAX_ROWS, HISTORY = 160, 80, 500
MAX_INPUT = 65536
KEYS = {"Esc": b"\x1b", "Tab": b"\t", "Enter": b"\r", "Backspace": b"\x7f",
        "Delete": b"\x1b[3~", "Home": b"\x1b[H", "End": b"\x1b[F",
        "PageUp": b"\x1b[5~", "PageDown": b"\x1b[6~"}
ARROWS = {"↑": b"A", "↓": b"B", "→": b"C", "←": b"D"}


def key_bytes(key, ctrl=False, alt=False, application=False):
    if key in ARROWS:
        code = ARROWS[key]
        if ctrl or alt:
            return b"\x1b[1;" + str(1 + 4*bool(ctrl) + 2*bool(alt)).encode() + code
        return (b"\x1bO" if application else b"\x1b[") + code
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


def child_shell():
    # Separate interpreter, never fork a multithreaded Qt process with a
    # Python preexec_fn. Popen setsid() before exec; fd 0 is the PTY slave.
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
    os.tcsetpgrp(0, os.getpgrp())
    shell = os.environ.get("SHELL") or pwd.getpwuid(os.getuid()).pw_shell or "/bin/bash"
    if not os.path.isabs(shell) or not os.access(shell, os.X_OK):
        shell = "/bin/bash"
    os.execv(shell, [shell, "-i"])


class Pty:
    def __init__(self, cols, rows, home=None):
        self.fd, slave = os.openpty()
        try:
            resize_fd(slave, cols, rows)
            env = dict(os.environ, TERM="xterm-256color")
            env.pop("COLUMNS", None)
            env.pop("LINES", None)
            self.process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--child"],
                stdin=slave, stdout=slave, stderr=slave, close_fds=True,
                start_new_session=True, env=env, cwd=home or Path.home())
            os.set_blocking(self.fd, False)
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

    def resize(self, cols, rows):
        resize_fd(self.fd, cols, rows)

    def close(self):
        # Closing the master sends hangup to the foreground PTY group. Only
        # signal our direct child explicitly, never a PID read from output.
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        for sig, timeout in ((signal.SIGHUP, .35), (signal.SIGTERM, .35), (signal.SIGKILL, .35)):
            if self.process.poll() is not None:
                return
            self.process.send_signal(sig)
            try:
                self.process.wait(timeout=timeout)
                return
            except subprocess.TimeoutExpired:
                pass
        # Uninterruptible sleep: no blocking wait, report still alive.


ANSI = {"black":"#161616", "red":"#c44242", "green":"#408b46", "brown":"#b88a30",
        "blue":"#527acf", "magenta":"#ad59b0", "cyan":"#319aa5", "white":"#d5d5d5"}
HEX = re.compile(r"[0-9a-fA-F]{6}\Z")


def color(value):
    return ANSI.get(value, "#"+value if HEX.fullmatch(value) else "")


class ControlFilter:
    """Discard OSC/DCS/APC/PM/SOS, including clipboard/title commands.

    Incremental UTF-8 decoding avoids interpreting continuation bytes as C1.
    String control payloads never accumulate in the parser.
    """
    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.state = "normal"
        self.osc = False

    def feed(self, data):
        out = []
        for c in self.decoder.decode(data):
            if self.state == "string":
                if c == "\x9c" or (self.osc and c == "\x07"):
                    self.state = "normal"
                elif c == "\x1b":
                    self.state = "string-escape"
            elif self.state == "string-escape":
                if c == "\\" or c == "\x9c" or (self.osc and c == "\x07"):
                    self.state = "normal"
                elif c != "\x1b":
                    self.state = "string"
            elif self.state == "escape":
                if c in "]P_^X":
                    self.state, self.osc = "string", c == "]"
                elif c == "\x1b":
                    out.append("\x1b")
                else:
                    out.extend(("\x1b", c))
                    self.state = "normal"
            elif c == "\x1b":
                self.state = "escape"
            elif c in "\x9d\x90\x9f\x9e\x98":
                self.state, self.osc = "string", c == "\x9d"
            else:
                out.append(c)
        return "".join(out)


class Screen:
    def __init__(self, cols, rows, reply):
        import pyte
        class BoundedScreen(pyte.HistoryScreen):
            def write_process_input(self, data):
                reply(data.encode("utf-8"))
            def set_title(self, title):
                pass
            def set_icon_name(self, name):
                pass
            def save_cursor(self):
                if len(self.savepoints) < 16:
                    super().save_cursor()
        self.screen = BoundedScreen(cols, rows, history=HISTORY)
        self.stream = pyte.Stream(self.screen)
        self.filter = ControlFilter()
        self.offset = 0
        self.cache = []
        self.seq = 0

    def feed(self, data):
        self.bottom()
        self.stream.feed(self.filter.feed(data))

    def resize(self, cols, rows):
        self.bottom()
        self.screen.resize(lines=rows, columns=cols)
        self.cache = []

    def page(self, direction):
        s = self.screen
        self.offset = max(0, min(len(s.history.top), self.offset - direction * max(1, s.lines//2)))
        s.dirty.update(range(s.lines))

    def bottom(self):
        if self.offset:
            self.offset = 0
            self.screen.dirty.update(range(self.screen.lines))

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
            # Store styled runs, not thousands of QML objects per row.
            runs = []
            for x in range(s.columns):
                c = line[x]
                fg, bg = color(c.fg), color(c.bg)
                style = (fg, bg, bool(c.bold), bool(c.italics), bool(c.underscore),
                         bool(c.strikethrough), bool(c.reverse))
                data = c.data[:16]
                if runs and runs[-1][3:] == style:
                    start, width, text, *rest = runs[-1]
                    runs[-1] = (start, width+1, text+data, *rest)
                else:
                    runs.append((x, 1, data, *style))
            self.cache[y] = tuple(runs)
        s.dirty.clear()
        self.seq += 1
        return (self.seq, tuple(self.cache), min(s.columns-1, s.cursor.x), s.cursor.y,
                bool(s.cursor.hidden or self.offset), bool(self.offset))


class Session:
    """One worker owns PTY/parser; GUI only exchanges bounded snapshots."""
    def __init__(self, cols=80, rows=24, home=None):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.pending = bytearray()
        self.size = dimensions(cols, rows)
        self.pages = 0
        self.latest = None
        self.modes = (False, False)
        self.status = "Запуск…"
        self.alive = True
        self.thread = threading.Thread(target=self._run, args=(home,), daemon=True, name="sklo-pty")
        self.thread.start()

    def send(self, data):
        with self.lock:
            if not self.alive or self.stop.is_set() or len(self.pending)+len(data)>MAX_INPUT:
                return False
            self.pending.extend(data)
            self.pages = 0
            return True

    def resize(self, cols, rows):
        with self.lock:
            self.size = dimensions(cols, rows)

    def page(self, direction):
        with self.lock:
            self.pages = max(-8, min(8, self.pages + direction)) if direction else 0
            if not direction:
                self.pages = 99

    def state(self):
        with self.lock:
            return self.latest, self.alive, self.status, self.modes

    def close(self):
        self.stop.set()

    def _run(self, home):
        pty = None
        status = "Сеанс завершено"
        try:
            cols, rows = self.size
            screen = Screen(cols, rows, self.send)
            pty = Pty(cols, rows, home)
            with self.lock:
                self.status = ""
            last = 0
            changed = True
            while not self.stop.is_set():
                with self.lock:
                    size = self.size
                    pages, self.pages = self.pages, 0
                    data = bytes(self.pending[:8192])
                if size != (cols, rows):
                    cols, rows = size
                    screen.resize(cols, rows)
                    pty.resize(cols, rows)
                    changed = True
                if pages == 99 or data:
                    screen.bottom()
                    changed = True
                elif pages:
                    for _ in range(abs(pages)):
                        screen.page(-1 if pages < 0 else 1)
                    changed = True
                readable, writable, _ = select.select([pty.fd], [pty.fd] if data else [], [], .05)
                if writable:
                    n = pty.write(data)
                    with self.lock:
                        del self.pending[:n]
                if readable:
                    chunk = pty.read()
                    if chunk == b"":
                        break
                    if chunk:
                        screen.feed(chunk)
                        changed = True
                now = time.monotonic()
                if changed and now-last >= .05:
                    snap = screen.snapshot()
                    with self.lock:
                        self.latest = snap
                        self.modes = ((1 << 5) in screen.screen.mode, (2004 << 5) in screen.screen.mode)
                    changed, last = False, now
                if not readable and pty.process.poll() is not None:
                    break
            snap = screen.snapshot()
            with self.lock:
                self.latest = snap
        except ImportError:
            status = "Потрібен пакет python3-pyte"
        except Exception as exc:
            status = "Помилка термінала: " + type(exc).__name__
        finally:
            if pty:
                try:
                    pty.close()
                    if pty.process.poll() is None:
                        status = "Процес не підтвердив завершення"
                except OSError:
                    status = "Помилка завершення PTY"
            with self.lock:
                self.alive, self.status = False, status
                self.pending.clear()


if __name__ == "__main__" and sys.argv[1:] == ["--child"]:
    child_shell()
