# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure, bounded state for built-in programs; no Qt or privileged operations."""
from contextlib import contextmanager
from datetime import datetime, date, time as wall_time, timedelta, timezone
from decimal import Decimal, DecimalException, Subnormal, localcontext
import json
import os
from pathlib import Path
import re
import stat
import time
import uuid
from zoneinfo import ZoneInfo

TILES = (
    dict(name="Нотатки", color="#8A672C", icon="sklo-notes", app_id="sklo-notes"),
    dict(name="Калькулятор", color="#426275", icon="sklo-calculator", app_id="sklo-calculator"),
    dict(name="Годинник", color="#385D59", icon="sklo-clock", app_id="sklo-clock"),
)
BUILTIN_IDS = frozenset(t["app_id"] for t in TILES)
MAX_TEXT = 64 * 1024
MAX_NOTES = 256
MAX_ALARMS = 32
ID = re.compile(r"[0-9a-f]{32}\Z")
NOTE = re.compile(r"[0-9a-f]{32}\.txt\Z")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class ProgramError(ValueError):
    pass


def check_dir(fd, private=False):
    s = os.fstat(fd)
    mode = stat.S_IMODE(s.st_mode)
    if s.st_uid != os.getuid() or mode & 0o022 or (private and mode != 0o700):
        raise ProgramError("Небезпечні права теки")


@contextmanager
def directory(home, parts, create=False):
    """Walk relative to trusted home with directory FDs, never follow links."""
    fd = os.open(home, DIR_FLAGS)
    try:
        check_dir(fd)
        for i, part in enumerate(parts):
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = child
            check_dir(fd, i == len(parts) - 1 or part in ("Нотатки", "sklo-shell"))
        yield fd
    finally:
        os.close(fd)


def check_file(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1):
        raise ProgramError("Небезпечний файл")


def read_file(fd, name, maximum):
    with os.fdopen(os.open(name, FILE_FLAGS, dir_fd=fd), "rb") as stream:
        info = os.fstat(stream.fileno())
        check_file(info)
        data = stream.read(maximum + 1)
    if len(data) > maximum:
        raise ProgramError("Файл завеликий")
    return data, info


def atomic_write(fd, name, data):
    try:
        check_file(os.stat(name, dir_fd=fd, follow_symlinks=False))
    except FileNotFoundError:
        pass
    temporary = ".tmp-" + uuid.uuid4().hex
    handle = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=fd)
    try:
        with os.fdopen(handle, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, name, src_dir_fd=fd, dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temporary, dir_fd=fd)
        except FileNotFoundError:
            pass


class Notes:
    parts = ("Документи", "Нотатки")

    def __init__(self, home):
        self.home = Path(home)

    @staticmethod
    def name(ident):
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            raise ProgramError("Невідома нотатка")
        return ident + ".txt"

    def list(self, query=""):
        query = query[:256].casefold()
        rows = []
        with directory(self.home, self.parts, True) as fd:
            names = sorted(n for n in os.listdir(fd) if NOTE.fullmatch(n))
            if len(names) > MAX_NOTES:
                raise ProgramError("Забагато нотаток (межа 256)")
            for name in names:
                data, info = read_file(fd, name, MAX_TEXT)
                text = data.decode("utf-8")
                title = next((line.strip() for line in text.splitlines() if line.strip()), "Без назви")
                if query in title.casefold() or query in text.casefold():
                    rows.append((info.st_mtime_ns, dict(id=name[:-4], title=title[:100], preview=text[:150])))
        return [r for _, r in sorted(rows, key=lambda row: (-row[0], row[1]["id"]))]

    def load(self, ident):
        with directory(self.home, self.parts) as fd:
            return read_file(fd, self.name(ident), MAX_TEXT)[0].decode("utf-8")

    def create(self):
        ident = uuid.uuid4().hex
        with directory(self.home, self.parts, True) as fd:
            if sum(bool(NOTE.fullmatch(n)) for n in os.listdir(fd)) >= MAX_NOTES:
                raise ProgramError("Забагато нотаток (межа 256)")
            atomic_write(fd, self.name(ident), b"")
        return ident

    def save(self, ident, text):
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT:
            raise ProgramError("Нотатка завелика (64 КіБ)")
        with directory(self.home, self.parts) as fd:
            name = self.name(ident)
            check_file(os.stat(name, dir_fd=fd, follow_symlinks=False))
            atomic_write(fd, name, data)

    def trash(self, ident):
        name = self.name(ident)
        with directory(self.home, self.parts) as fd, directory(self.home, self.parts + (".Trash",), True) as trash:
            check_file(os.stat(name, dir_fd=fd, follow_symlinks=False))
            # Unique name; same filesystem, no copy/delete window.
            target = ident + "-" + uuid.uuid4().hex + ".txt"
            os.rename(name, target, src_dir_fd=fd, dst_dir_fd=trash)
            os.fsync(trash)
            os.fsync(fd)


# Recursive descent: ASCII decimal numbers; no Python grammar, eval, or functions.
TOKEN = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|[()+*/%\-]")


class Calculator:
    def __init__(self):
        self.history = []

    def evaluate(self, expression):
        if not isinstance(expression, str) or len(expression) > 160:
            raise ProgramError("Вираз завеликий")
        source = expression.translate(str.maketrans({"×": "*", "÷": "/", "−": "-", ",": "."}))
        tokens = []
        pos = 0
        while pos < len(source):
            if source[pos] in " \t":
                pos += 1
                continue
            match = TOKEN.match(source, pos)
            if not match:
                raise ProgramError("Неприпустимий символ")
            tokens.append(match.group())
            pos = match.end()
        if len(tokens) > 80:
            raise ProgramError("Вираз завеликий")
        self.tokens, self.index = tokens, 0
        try:
            with localcontext() as ctx:
                ctx.prec, ctx.Emax, ctx.Emin = 28, 99, -99
                ctx.traps[Subnormal] = True
                result = self.sum(0)
                if self.index != len(tokens):
                    raise ProgramError("Неповний вираз")
                if not result.is_finite() or (result and abs(result.adjusted()) > 60):
                    raise ProgramError("Переповнення")
                value = format(result.normalize(), "f") if result else "0"
        except DecimalException as error:
            if type(error).__name__ in ("DivisionByZero", "InvalidOperation"):
                raise ProgramError("Ділення на нуль або невизначений результат") from None
            raise ProgramError("Переповнення") from None
        self.history = ([dict(expression=expression, result=value)] + self.history)[:30]
        return value

    def peek(self):
        return self.tokens[self.index] if self.index < len(self.tokens) else ""

    def take(self):
        value = self.peek()
        self.index += 1
        return value

    def sum(self, depth):
        value = self.product(depth)
        while self.peek() in ("+", "-"):
            op = self.take()
            other = self.product(depth)
            value = value + other if op == "+" else value - other
        return value

    def product(self, depth):
        value = self.factor(depth)
        while self.peek() in ("*", "/"):
            op = self.take()
            other = self.factor(depth)
            value = value * other if op == "*" else value / other
        return value

    def factor(self, depth):
        if depth > 16:
            raise ProgramError("Забагато вкладень")
        token = self.take()
        if token in ("+", "-"):
            value = self.factor(depth + 1)
            return value if token == "+" else -value
        if token == "(":
            value = self.sum(depth + 1)
            if self.take() != ")":
                raise ProgramError("Закрийте дужку")
        elif token and (token[0].isdigit() or token[0] == "."):
            if len(token) > 100:
                raise ProgramError("Число завелике")
            value = Decimal(token)
        else:
            raise ProgramError("Неповний вираз")
        if self.peek() == "%":
            self.take()
            value /= 100
        return value


class Stopwatch:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = None
        self.total = 0.0
        self.laps = []

    def elapsed(self):
        return self.total + (max(0.0, self.clock() - self.started) if self.started is not None else 0.0)

    def toggle(self):
        if self.started is None:
            self.started = self.clock()
        else:
            self.total = self.elapsed()
            self.started = None

    def lap(self):
        if self.started is not None and len(self.laps) < 100:
            self.laps.append(self.elapsed())

    def reset(self):
        self.started, self.total, self.laps = None, 0.0, []


class Countdown:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.deadline = None
        self.left = 0.0

    def start(self, seconds):
        if type(seconds) is not int or not 1 <= seconds <= 86399:
            raise ProgramError("Виберіть тривалість від 1 с до 23:59:59")
        self.left = float(seconds)
        self.deadline = self.clock() + seconds

    def remaining(self):
        return self.left if self.deadline is None else max(0.0, self.deadline - self.clock())

    def toggle(self):
        if self.deadline is not None:
            self.left = self.remaining()
            self.deadline = None
        elif self.left > 0:
            self.deadline = self.clock() + self.left

    def cancel(self):
        self.deadline, self.left = None, 0.0

    def tick(self):
        if self.deadline is not None and self.remaining() <= 0:
            self.cancel()
            return True
        return False


def valid_alarm(row):
    if (type(row) is not dict or set(row) != {"id", "hour", "minute", "days", "enabled", "last"}
            or type(row["id"]) is not str or not ID.fullmatch(row["id"])
            or type(row["hour"]) is not int or not 0 <= row["hour"] < 24
            or type(row["minute"]) is not int or not 0 <= row["minute"] < 60
            or type(row["enabled"]) is not bool or type(row["days"]) is not list
            or not 1 <= len(row["days"]) <= 7
            or any(type(d) is not int or not 0 <= d <= 6 for d in row["days"])
            or len(set(row["days"])) != len(row["days"])
            or type(row["last"]) is not str):
        raise ProgramError("Некоректний будильник")
    if row["last"]:
        if date.fromisoformat(row["last"]).isoformat() != row["last"]:
            raise ProgramError("Некоректна дата спрацювання")
    return row


def next_alarm(row, after, zone):
    """Strictly after UTC epoch. Skip missing spring times; first fold only."""
    valid_alarm(row)
    if not row["enabled"]:
        return None
    start = datetime.fromtimestamp(after, zone).date()
    for i in range(15):
        day = start + timedelta(days=i)
        if day.weekday() not in row["days"] or day.isoformat() == row["last"]:
            continue
        naive = datetime.combine(day, wall_time(row["hour"], row["minute"]))
        candidate = naive.replace(tzinfo=zone, fold=0)
        stamp = candidate.timestamp()
        if datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == naive and stamp > after:
            return int(stamp)
    return None


def unique_pairs(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ProgramError("Повторний ключ")
        result[key] = val
    return result


class AlarmStore:
    parts = (".config", "sklo-shell")
    filename = "alarms.json"

    def __init__(self, home):
        self.home = Path(home)

    @staticmethod
    def validate(rows):
        if type(rows) is not list or len(rows) > MAX_ALARMS:
            raise ProgramError("Некоректний список будильників")
        for row in rows:
            valid_alarm(row)
        if len({r["id"] for r in rows}) != len(rows):
            raise ProgramError("Повторний будильник")
        return rows

    def load(self):
        try:
            with directory(self.home, self.parts) as fd:
                data = read_file(fd, self.filename, 32768)[0]
            return self.validate(json.loads(data, object_pairs_hook=unique_pairs))
        except FileNotFoundError:
            return []

    def save(self, rows):
        data = json.dumps(self.validate(rows), ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n"
        with directory(self.home, self.parts, True) as fd:
            atomic_write(fd, self.filename, data)


class WakeAdapter:
    """Future 023 boundary: list of (id, UTC epoch); never call root in 022a."""
    available = False

    def replace(self, entries):
        return False


class AlarmScheduler:
    def __init__(self, store, zone, wall=time.time, wake=None, monotonic=time.monotonic):
        self.store, self.zone, self.wall, self.monotonic = store, zone, wall, monotonic
        self.wake = wake or WakeAdapter()
        self.rows = store.load()
        self.previous = wall()
        self.previous_mono = monotonic()

    def replace(self, rows):
        self.store.save(rows)
        self.rows = rows
        self.previous = self.wall()
        self.previous_mono = self.monotonic()
        self.sync_wake()

    def sync_wake(self):
        now, zone = self.wall(), self.zone()
        if zone is None:
            return False
        entries = [(r["id"], next_alarm(r, now, zone)) for r in self.rows]
        return self.wake.replace([(i, stamp) for i, stamp in entries if stamp is not None])

    def tick(self):
        now, mono = self.wall(), self.monotonic()
        before, self.previous = self.previous, now
        mono_before, self.previous_mono = self.previous_mono, mono
        zone = self.zone()
        # Do not replay a missed alarm after suspend, a clock jump, or startup.
        if (zone is None or not 0 < now - before <= 30 or
                abs((now - before) - (mono - mono_before)) > 2):
            return []
        due, rows = [], []
        for row in self.rows:
            stamp = next_alarm(row, before, zone)
            if stamp is not None and stamp <= now:
                row = dict(row, last=datetime.fromtimestamp(stamp, zone).date().isoformat())
                due.append(row)
            rows.append(row)
        if due:
            self.store.save(rows)
            self.rows = rows
            self.sync_wake()
        return due


class LocalZone:
    """Use current /etc/localtime rules, not a fixed UTC offset."""
    def __init__(self, path="/etc/localtime"):
        self.path, self.key, self.zone = Path(path), None, None

    def __call__(self):
        try:
            s = self.path.stat()
            key = (s.st_dev, s.st_ino, s.st_mtime_ns, s.st_size)
            if key != self.key:
                with self.path.open("rb") as stream:
                    self.zone = ZoneInfo.from_file(stream)
                self.key = key
            return self.zone
        except (OSError, ValueError):
            self.key, self.zone = None, None
            return None
