# SPDX-License-Identifier: GPL-2.0-or-later
"""Pure, bounded state for built-in programs; no Qt or privileged operations."""
from contextlib import contextmanager
from datetime import datetime, date, time as wall_time, timedelta, timezone
from decimal import Decimal, DecimalException, Subnormal, localcontext
import errno
import ctypes
import grp
import json
import os
from pathlib import Path
import pwd
import re
import stat
import subprocess
import time
import uuid
from zoneinfo import ZoneInfo
from time_client import WakeAdapter, occurrence_id
from alarm_ring import DEFAULT_MELODY, MELODIES, SNOOZE_MINUTES

TILES = (
    dict(name="Нотатки", color="#8A672C", icon="sklo-notes", app_id="sklo-notes"),
    dict(name="Калькулятор", color="#426275", icon="sklo-calculator", app_id="sklo-calculator"),
    dict(name="Конвертер", color="#1C3942", icon="sklo-converter", app_id="sklo-converter"),
    dict(name="Секундомір", color="#345663", icon="sklo-stopwatch", app_id="sklo-stopwatch"),
    dict(name="Таймер", color="#53636A", icon="sklo-timer", app_id="sklo-timer"),
    dict(name="Будильник", color="#895247", icon="sklo-alarm", app_id="sklo-alarm"),
    dict(name="Календар", color="#F6F4EF", icon="sklo-calendar", app_id="sklo-calendar"),
    dict(name="Нагадування", color="#F6F4EF", icon="sklo-reminders", app_id="sklo-reminders"),
    dict(name="Злиття", color="#2A6D67", icon="sklo-merge", app_id="sklo-merge"),
    dict(name="Сапер", color="#1B313D", icon="sklo-mines", app_id="sklo-mines"),
    dict(name="Пасьянс", color="#1B5E63", icon="sklo-cards", app_id="sklo-cards"),
    dict(name="Змійка", color="#14303A", icon="sklo-snake", app_id="sklo-snake"),
    dict(name="Сканер", color="#345663", icon="sklo-scanner", app_id="sklo-scanner"),
    dict(name="Паролі й ключі", color="#1C3942", icon="sklo-vault", app_id="sklo-vault"),
    dict(name="Файли", color="#327AA7", icon="folder", app_id="sklo-files"),
    dict(name="Перегляд", color="#1C3942", icon="sklo-viewer", app_id="sklo-viewer"),
    dict(name="Термінал", color="#313C48", icon="prompt", app_id="sklo-terminal"),
)
BUILTIN_IDS = frozenset(t["app_id"] for t in TILES)
# 058: retired external applications are only migration inputs.
LEGACY_FILE_APPS = {"pcmanfm-qt":"sklo-files", "qterminal":"sklo-terminal"}
# Чотири ігри замість спільної «Ігри»: app_id -> вид партії в games.json.
GAME_APPS = {"sklo-merge":"merge", "sklo-mines":"mines",
             "sklo-cards":"cards", "sklo-snake":"snake"}
# Старе закріплення чи запис нещодавніх займає те саме місце плиткою «Злиття».
LEGACY_GAME_APPS = {"sklo-games": "sklo-merge"}
LEGACY_APPS = {**LEGACY_FILE_APPS, **LEGACY_GAME_APPS}


def migrate_app_ids(ids, allowed):
    """Keep actual pin/history order, never add an unpinned application."""
    return list(dict.fromkeys(target for old in ids
        if (target := (old if old in allowed else LEGACY_APPS.get(old,old))) in allowed))

CLOCK_IDS = frozenset({"sklo-stopwatch", "sklo-timer", "sklo-alarm"})
RETIRED_IDS = frozenset({"sklo-clock", "sklo-games"})
MAX_TEXT = 64 * 1024
MAX_NOTES = 256
MAX_TRASH = 64
TRASH_DAY_NS = 86400 * 1000000000
TRASH_RETENTION_NS = 30 * TRASH_DAY_NS
TRASH_PURGE_MARKER = ".auto-purge"
TRASH_JUMP_NS = 45 * TRASH_DAY_NS
TRASH_CLOCK_SKEW_NS = 600 * 1000000000
TRASH_DATE_WARNING = "Перевірте дату: автоматичне очищення призупинено"
MAX_ALARMS = 32
ID = re.compile(r"[0-9a-f]{32}\Z")
NOTE = re.compile(r"[0-9a-f]{32}\.txt\Z")
TRASH_NOTE = re.compile(r"[0-9a-f]{32}-(?:([0-9]{1,20})-)?[0-9a-f]{32}\.txt\Z")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
FILE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC


class ProgramError(ValueError):
    pass


class UnsafeLink(ProgramError):
    pass


def is_private_group(uid, gid):
    try:
        return gid == pwd.getpwuid(uid).pw_gid and not grp.getgrgid(gid).gr_mem
    except (KeyError, OSError):
        return False


def check_dir(fd, private=False):
    s = os.fstat(fd)
    mode = stat.S_IMODE(s.st_mode)
    uid = os.getuid()
    if s.st_uid != uid or mode & stat.S_IWOTH or (private and mode != 0o700):
        raise ProgramError("Небезпечні права теки")
    if mode & stat.S_IWGRP and not is_private_group(uid, s.st_gid):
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
    if stat.S_ISLNK(info.st_mode) or (stat.S_ISREG(info.st_mode) and info.st_nlink != 1):
        raise UnsafeLink("Небезпечне посилання на файл")
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o600):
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


def boot_identity():
    try:
        value=Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        return value if re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}",value) else None
    except (OSError,ValueError):
        return None


def boot_ns():
    try:return time.clock_gettime_ns(time.CLOCK_BOOTTIME)
    except (OSError,AttributeError):return None


def ntp_synchronized():
    try:
        result=subprocess.run(["/usr/bin/timedatectl","show","-p","NTPSynchronized","--value"],
                              stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              timeout=2,check=False,text=True,env=dict(os.environ,LC_ALL="C"))
        return result.returncode==0 and result.stdout.strip()=="yes"
    except (OSError,ValueError,subprocess.TimeoutExpired):
        return False


class Notes:
    parts = ("Документи", "Нотатки")

    def __init__(self, home):
        self.home = Path(home)
        self.warning = ""
        self._summaries = {}
        self._query = ""
        self._purge_warning = ''
        self._purge_trusted = False
        self._trash_snapshot = {}

    @staticmethod
    def name(ident):
        if not isinstance(ident, str) or not ID.fullmatch(ident):
            raise ProgramError("Невідома нотатка")
        return ident + ".txt"

    def list(self, query=""):
        query = query[:256].casefold()
        summaries = {}
        skipped = 0
        with directory(self.home, self.parts, True) as fd:
            names = sorted(n for n in os.listdir(fd) if NOTE.fullmatch(n))
            if len(names) > MAX_NOTES:
                raise ProgramError("Забагато нотаток (межа 256)")
            for name in names:
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    check_file(info)
                    cached = self._summaries.get(name)
                    if cached and cached[0] == self._file_key(info) and (not query or query == self._query):
                        key, row, matches = cached
                        summaries[name] = (key, row, not query or matches)
                    else:
                        data, info = read_file(fd, name, MAX_TEXT)
                        summaries[name] = self._summary(name, info, data.decode("utf-8"), query)
                except UnsafeLink:
                    raise
                except (OSError, ValueError) as error:
                    if isinstance(error, OSError) and error.errno == errno.ELOOP:
                        raise UnsafeLink("Небезпечне посилання на файл") from error
                    skipped += 1
        self._summaries, self._query = summaries, query
        self.warning = f"Пропущено пошкоджених або недоступних нотаток: {skipped}" if skipped else ""
        ordered = sorted(summaries.values(), key=lambda entry: (-entry[0][0], entry[1]["id"]))
        return [row for _, row, matches in ordered if matches]

    @staticmethod
    def _file_key(info):
        return info.st_mtime_ns, info.st_ctime_ns, info.st_dev, info.st_ino, info.st_size

    def _summary(self, name, info, text, query):
        title = next((line.strip() for line in text.splitlines() if line.strip()), "Без назви")
        row = dict(id=name[:-4], title=title[:100], preview=text[:150], updated=info.st_mtime_ns // 1000000)
        matches = query in title.casefold() or query in text.casefold()
        return self._file_key(info), row, matches

    def trash_count(self):
        """Кількість файлів у «Нещодавно видалених» (без читання вмісту)."""
        try:
            with directory(self.home, self.parts + (".Trash",)) as fd:
                return sum(name.endswith(".txt") for name in os.listdir(fd))
        except (OSError, ValueError):
            return 0

    def listing(self, query):
        warning=self.purge_expired()
        rows = self.list(query)
        return rows, " · ".join(filter(None,(self.warning,warning)))

    def load(self, ident):
        with directory(self.home, self.parts) as fd:
            return read_file(fd, self.name(ident), MAX_TEXT)[0].decode("utf-8")

    def create(self):
        ident = uuid.uuid4().hex
        with directory(self.home, self.parts, True) as fd:
            if sum(bool(NOTE.fullmatch(n)) for n in os.listdir(fd)) >= MAX_NOTES:
                raise ProgramError("Забагато нотаток (межа 256)")
            self._write(fd, self.name(ident), "", b"")
        return ident

    def save(self, ident, text):
        data = text.encode("utf-8")
        if len(data) > MAX_TEXT:
            raise ProgramError("Нотатка завелика (64 КіБ)")
        with directory(self.home, self.parts) as fd:
            name = self.name(ident)
            check_file(os.stat(name, dir_fd=fd, follow_symlinks=False))
            self._write(fd, name, text, data)

    def _write(self, fd, name, text, data):
        atomic_write(fd, name, data)
        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
        check_file(info)
        self._summaries[name] = self._summary(name, info, text, self._query)

    @staticmethod
    def _trash_entries(fd):
        entries = []
        for name in os.listdir(fd):
            match = TRASH_NOTE.fullmatch(name)
            if match:
                try:
                    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                check_file(info)
                deleted_at = int(match[1]) if match[1] else info.st_ctime_ns
                entries.append((deleted_at, name))
        return sorted(entries)

    @staticmethod
    def _remove_trash(fd, entries):
        for _, name in entries:
            try:
                os.unlink(name, dir_fd=fd)
            except FileNotFoundError:
                continue
        os.fsync(fd)

    @staticmethod
    def _purge_marker(fd):
        try:
            raw,_=read_file(fd,TRASH_PURGE_MARKER,256)
        except FileNotFoundError:
            return None,False,None,None,False
        match=re.fullmatch(rb"([1-9][0-9]{0,19})( hold(?: alarm)?)?(?: ([0-9a-f-]{36}) ([0-9]{1,20}))?\n",raw)
        if not match:raise ProgramError("Некоректна мітка очищення")
        return (int(match[1]),bool(match[2]),
                match[3].decode("ascii") if match[3] else None,
                int(match[4]) if match[4] else None,
                match[2]==b" hold alarm")

    @staticmethod
    def _clock_alarm(now,boot,ident,previous,old_id,old_boot):
        if previous is None:return False
        # A backwards wall clock is evidence even across a reboot. Across
        # different boots, elapsed BOOTTIME cannot be compared at all.
        if now<previous:return True
        if old_id is None or old_boot is None or old_id!=ident:return False
        return (now-previous>TRASH_JUMP_NS
                or abs((now-previous)-(boot-old_boot))>TRASH_CLOCK_SKEW_NS)

    @staticmethod
    def _clock_baseline(boot,ident,previous,old_id,old_boot):
        return (previous is not None and old_id is not None and old_id==ident
                and old_boot is not None and boot>=old_boot)

    def _trusted_trash_stamp(self,fd):
        if not ntp_synchronized():return 0
        now,boot,ident=time.time_ns(),boot_ns(),boot_identity()
        if now<=0 or boot is None or ident is None:return 0
        try:previous,hold,old_id,old_boot,_=self._purge_marker(fd)
        except (OSError,ValueError):return 0
        if (hold or not self._clock_baseline(boot,ident,previous,old_id,old_boot)
                or self._clock_alarm(now,boot,ident,previous,old_id,old_boot)):return 0
        return now

    def trash(self, ident):
        name = self.name(ident)
        with directory(self.home, self.parts) as fd, directory(self.home, self.parts + (".Trash",), True) as trash:
            check_file(os.stat(name, dir_fd=fd, follow_symlinks=False))
            entries = self._trash_entries(trash)
            if len(entries)>=MAX_TRASH:
                raise ProgramError('Кошик нотаток заповнено; звільніть місце вручну')
            # Unique name; same filesystem, no copy/delete window.
            stamp=self._trusted_trash_stamp(trash)
            target = f"{ident}-{max(0,stamp)}-{uuid.uuid4().hex}.txt"
            os.rename(name, target, src_dir_fd=fd, dst_dir_fd=trash)
            self._summaries.pop(name, None)
            try:
                os.fsync(trash)
                os.fsync(fd)
            except OSError:
                return "Нотатку переміщено, але не вдалося завершити запис кошика"
        return ""

    @staticmethod
    def trash_name(name):
        if not isinstance(name,str) or not TRASH_NOTE.fullmatch(name):
            raise ProgramError("Невідома видалена нотатка")
        return name

    def purge_expired(self):
        """Unknown deletion dates start at first trusted observation."""
        # A silent pause is not evidence that the dates are reliable.
        self._purge_trusted=False
        try:
            with directory(self.home,self.parts+(".Trash",)) as fd:
                if not ntp_synchronized():return ""
                now=time.time_ns()
                boot,ident=boot_ns(),boot_identity()
                if now<=0 or boot is None or ident is None:return ""
                previous,hold,old_id,old_boot,alarm=self._purge_marker(fd)
                def mark(wait,clock_alarm=False):
                    state=" hold alarm" if clock_alarm else " hold" if wait else ""
                    atomic_write(fd,TRASH_PURGE_MARKER,
                                 f"{now}{state} {ident} {boot}\n".encode())
                # Persist a real alarm separately from a normal hold, so the
                # warning survives app restarts without making reboot alarming.
                if self._clock_alarm(now,boot,ident,previous,old_id,old_boot):
                    mark(True,True)
                    return TRASH_DATE_WARNING
                if not self._clock_baseline(boot,ident,previous,old_id,old_boot):
                    mark(True)
                    return ""
                daily_due=now-previous>=TRASH_DAY_NS and boot-old_boot>=TRASH_DAY_NS
                if hold and not daily_due:return TRASH_DATE_WARNING if alarm else ""
                entries=self._trash_entries(fd)
                # Release a verified hold before assigning unknown dates.
                if daily_due:mark(False)
                for stamp,name in entries:
                    if TRASH_NOTE.fullmatch(name)[1]=="0":
                        target=f"{name[:32]}-{now}-{name[-36:]}"
                        self._rename_noreplace(fd,name,fd,target)
                        os.fsync(fd)
                if daily_due:
                    expired=[(stamp,name) for stamp,name in entries if TRASH_NOTE.fullmatch(name)[1]
                             and 0<stamp<now-TRASH_RETENTION_NS]
                    if expired:self._remove_trash(fd,expired)
                self._purge_trusted=True
        except FileNotFoundError:return ""
        except (OSError,ValueError):
            return "Не вдалося автоматично очистити кошик нотаток"
        return ""

    def trash_listing(self):
        warning=self.purge_expired()
        self._purge_warning=warning
        self._trash_snapshot={}
        now=time.time_ns()
        try:
            with directory(self.home,self.parts+(".Trash",)) as fd:
                entries=self._trash_entries(fd)
                if len(entries)>MAX_TRASH:
                    raise ProgramError("Забагато видалених нотаток")
                rows=[]
                for deleted,name in reversed(entries):
                    try:
                        data,info=read_file(fd,name,MAX_TEXT)
                        row=self._summary(name,info,data.decode("utf-8"),"")[1]
                        self._trash_snapshot[name]=self._file_key(info)
                    except FileNotFoundError:continue
                    except UnsafeLink:raise
                    except (OSError,ValueError):
                        row=dict(title="Недоступна нотатка",preview="Не вдалося прочитати вміст")
                    reliable=self._purge_trusted and not warning and TRASH_NOTE.fullmatch(name)[1] is not None and 0<deleted<=now
                    remaining=max(0,(deleted+TRASH_RETENTION_NS-now+TRASH_DAY_NS-1)//TRASH_DAY_NS) if reliable else None
                    row.update(id=name,deletedAt=deleted//1000000,daysLeft=remaining if remaining is not None else -1)
                    rows.append(row)
                return rows
        except FileNotFoundError:
            return []

    @staticmethod
    def _rename_noreplace(source_fd,source,dest_fd,dest):
        # Linux/glibc: one same-filesystem, no-clobber rename. Do not fall
        # back to overwriting rename or a partly written destination.
        try:
            rename=ctypes.CDLL(None,use_errno=True).renameat2
        except AttributeError:
            raise ProgramError("Безпечне відновлення не підтримується") from None
        rename.argtypes=(ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint)
        rename.restype=ctypes.c_int
        if rename(source_fd,os.fsencode(source),dest_fd,os.fsencode(dest),1)!=0:
            code=ctypes.get_errno()
            raise OSError(code,os.strerror(code))

    def restore_trash(self,name):
        name=self.trash_name(name)
        with directory(self.home,self.parts) as fd, directory(self.home,self.parts+(".Trash",)) as trash:
            data,info=read_file(trash,name,MAX_TEXT)
            data.decode("utf-8")
            if sum(bool(NOTE.fullmatch(n)) for n in os.listdir(fd))>=MAX_NOTES:
                raise ProgramError("Забагато нотаток (межа 256)")
            ident=name[:32]
            for _ in range(8):
                dest=self.name(ident)
                current=os.stat(name,dir_fd=trash,follow_symlinks=False)
                check_file(current)
                if self._file_key(current)!=self._file_key(info):
                    raise ProgramError("Видалена нотатка змінилася")
                try:
                    self._rename_noreplace(trash,name,fd,dest)
                    break
                except FileExistsError:ident=uuid.uuid4().hex
            else:raise ProgramError("Не вдалося вибрати назву нотатки")
            self._summaries.pop(dest,None)
            try:
                os.fsync(fd)
                os.fsync(trash)
            except OSError:
                return "Нотатку відновлено, але не вдалося завершити запис кошика"
            return ""

    def delete_trash(self,name):
        name=self.trash_name(name)
        with directory(self.home,self.parts+(".Trash",)) as fd:
            check_file(os.stat(name,dir_fd=fd,follow_symlinks=False))
            os.unlink(name,dir_fd=fd)
            try:os.fsync(fd)
            except OSError:return "Нотатку видалено, але не вдалося завершити запис кошика"
        return ""

    def clear_trash(self,confirmed):
        try:
            with directory(self.home,self.parts+(".Trash",)) as fd:
                for _,name in self._trash_entries(fd):
                    if name not in confirmed:continue
                    try:
                        info=os.stat(name,dir_fd=fd,follow_symlinks=False)
                        check_file(info)
                        if self._file_key(info)==confirmed[name]:os.unlink(name,dir_fd=fd)
                    except FileNotFoundError:continue
                os.fsync(fd)
                if self._trash_entries(fd):return "Нові або змінені нотатки залишилися в кошику"
        except FileNotFoundError:pass
        return ""


# Recursive descent: ASCII decimal numbers; no Python grammar, eval, or functions.
TOKEN = re.compile(r"(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)|[()+*/%\-]")


class Calculator:
    def __init__(self):
        self.history = []

    def preview(self, expression):
        """Результат незавершеного вводу без запису в історію; "" — ще нема чого показати."""
        try:
            value = self.evaluate(expression, remember=False)
        except ProgramError:
            return ""
        return "" if value == expression else value

    def evaluate(self, expression, remember=True):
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
                if not result.is_finite() or (result and result.adjusted() > 60):
                    raise ProgramError("Переповнення")
                if result and result.adjusted() < -60:
                    raise ProgramError("Занадто мале число")
                value = format(result.normalize(), "f") if result else "0"
        except Subnormal:
            raise ProgramError("Занадто мале число") from None
        except DecimalException as error:
            if type(error).__name__ in ("DivisionByZero", "InvalidOperation"):
                raise ProgramError("Ділення на нуль або невизначений результат") from None
            raise ProgramError("Переповнення") from None
        if remember:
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


def boottime():
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


class Countdown:
    def __init__(self, clock=boottime):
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

    def extend(self, seconds):
        """Add time to an active or paused countdown, within the start limit."""
        if self.remaining() <= 0:
            return 0
        added = min(seconds, max(0, 86399 - self.remaining()))
        if self.deadline is not None:
            self.deadline += added
        else:
            self.left += added
        return added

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
    required = {"id", "hour", "minute", "days", "enabled", "last"}
    optional = {"title", "melody", "snooze_minutes", "alarm_volume", "snooze_until", "snooze_count"}
    if (type(row) is not dict or not required <= row.keys() or row.keys()-required-optional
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
    title=row.get("title","Будильник")
    if (type(title) is not str or not title.strip() or len(title)>80 or not title.isprintable()
            or type(row.get("melody",DEFAULT_MELODY)) is not str or row.get("melody",DEFAULT_MELODY) not in (*MELODIES,"beep")
            or type(row.get("snooze_minutes",9)) is not int or row.get("snooze_minutes",9) not in SNOOZE_MINUTES
            or type(row.get("alarm_volume",80)) is not int or not 20<=row.get("alarm_volume",80)<=100
            or type(row.get("snooze_until",0)) is not int or not 0<=row.get("snooze_until",0)<=4102444799
            or type(row.get("snooze_count",0)) is not int or not 0<=row.get("snooze_count",0)<=999):
        raise ProgramError("Некоректні параметри будильника")
    return row


def next_regular_alarm(row, after, zone):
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


def next_alarm(row, after, zone):
    regular=next_regular_alarm(row,after,zone)
    snooze=row.get("snooze_until",0)
    if row["enabled"] and snooze>after:
        return min(snooze,regular) if regular is not None else snooze
    return regular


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

    @staticmethod
    def validate_session(rings,delivered):
        if (type(delivered) is not list or len(delivered)>4096
                or any(type(x) is not str or not re.fullmatch(r"a-[0-9a-f]{30}",x) for x in delivered)
                or len(set(delivered))!=len(delivered)
                or type(rings) is not list or len(rings)>128):
            raise ProgramError("Некоректний стан спрацювань")
        known=set(delivered);ids=set()
        for item in rings:
            fields={"row","occurrence","utc","started_utc","ring_time"}
            if type(item) is not dict or set(item) not in (fields,fields|{"boot_id","started_boottime_ns"}):
                raise ProgramError("Некоректний активний дзвінок")
            row=valid_alarm(item["row"])
            if "boot_id" in item and (item["boot_id"] is not None and (type(item["boot_id"]) is not str or not re.fullmatch(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}",item["boot_id"])) or type(item["started_boottime_ns"]) is not int or item["started_boottime_ns"]<0):
                raise ProgramError("Некоректний час активного дзвінка")
            if (type(item["occurrence"]) is not str or item["occurrence"] in ids or type(item["utc"]) is not int or not 0<item["utc"]<=4102444799
                    or type(item["started_utc"]) not in (int,float)
                    or not 0<item["started_utc"]<=4102444799
                    or type(item["ring_time"]) is not str
                    or not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]",item["ring_time"])
                    or item["occurrence"]!=occurrence_id("a",row["id"],item["utc"])
                    or item["occurrence"] not in known):
                raise ProgramError("Некоректний активний дзвінок")
            ids.add(item["occurrence"])
        return rings,delivered

    def load_session(self):
        try:
            with directory(self.home,self.parts) as fd:
                data=read_file(fd,self.filename,256*1024)[0]
            value=json.loads(data,object_pairs_hook=unique_pairs)
            if type(value) is list:return self.validate(value),[],[]
            if type(value) is not dict or set(value)!={"version","rows","rings","delivered"} or type(value["version"]) is not int or value["version"]!=2:
                raise ProgramError("Некоректне сховище будильників")
            rows=self.validate(value["rows"])
            rings,delivered=self.validate_session(value["rings"],value["delivered"])
            return rows,rings,delivered
        except FileNotFoundError:
            return [],[],[]

    def load(self):
        return self.load_session()[0]

    def save(self, rows, *, rings=None, delivered=None):
        rows=self.validate(rows)
        if rings is None and delivered is None:
            _,rings,delivered=self.load_session()
        rings,delivered=self.validate_session(rings,delivered)
        value=dict(version=2,rows=rows,rings=rings,delivered=delivered)
        data=json.dumps(value,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")+b"\n"
        if len(data)>256*1024:raise ProgramError("Сховище будильників завелике")
        with directory(self.home,self.parts,True) as fd:
            atomic_write(fd,self.filename,data)


class NoWake:
    available = False
    def replace(self, entries):
        return False


def alarm_occurrences(rows, after, zone, count=3, delivered=()):
    result=[]
    if zone is None: return result
    for row in rows:
        cursor=after
        for _ in range(count):
            stamp=next_alarm(row,cursor,zone)
            if stamp is None: break
            key=occurrence_id("a",row["id"],stamp)
            if key not in delivered:result.append((key,stamp))
            cursor=stamp
    return result


class AlarmScheduler:
    def __init__(self, store, zone, wall=time.time, wake=None, monotonic=time.monotonic, resume_clock=None):
        self.zone, self.wall, self.monotonic = zone, wall, monotonic
        self.wake = wake or NoWake()
        self.resume_clock = resume_clock
        self.previous_boot = resume_clock() if resume_clock else None
        self.startup = resume_clock is not None
        self.rows,self.saved_rings,self.delivered=store.load_session()
        self.fired={}
        self._edit_floor={}
        self.previous_zone=self.zone()
        self.previous = wall()
        self.previous_mono = monotonic()

    def replace(self, rows):
        """Apply a saved configuration."""
        old={r["id"]:r for r in self.rows}
        now=self.wall()
        floors={}
        for row in rows:
            before=old.get(row["id"])
            if before is None or any(row[k]!=before[k] for k in ("hour","minute","days","enabled")):
                floors[row["id"]]=now
            elif row["id"] in self._edit_floor:
                floors[row["id"]]=self._edit_floor[row["id"]]
        self._edit_floor=floors
        self.rows=rows
        self.sync_wake()

    def sync_wake(self):
        now, zone = self.wall(), self.zone()
        if zone is None:
            return False
        return self.wake.replace(alarm_occurrences(self.rows,now,zone,delivered=set(self.delivered)))

    def tick(self):
        now, mono = self.wall(), self.monotonic()
        before, self.previous = self.previous, now
        mono_before, self.previous_mono = self.previous_mono, mono
        zone = self.zone()
        # Re-scan at most 120s after resume, clock jump or zone change.
        # The persisted occurrence ledger prevents replay on backward jumps.
        due=[]
        self.fired={}
        zone_changed=zone is not self.previous_zone
        self.previous_zone=zone
        elapsed=now-before
        reference=mono-mono_before
        if self.resume_clock is not None:
            boot=self.resume_clock()
            reference=boot-self.previous_boot
            self.previous_boot=boot
        jumped=elapsed<0 or abs(elapsed-reference)>5 or zone_changed
        startup,self.startup=self.startup,False
        if startup or jumped:
            before=now-120
        elif elapsed>0:
            before=max(before,now-120)
        else:
            return due
        if zone is None:return due
        known=set(self.delivered)
        rows=[]
        for row in self.rows:
            floor=self._edit_floor.get(row["id"])
            start=before
            if floor is not None:
                # A later jump may re-scan the preceding 120 s even after a
                # normal tick. Keep the edit boundary throughout that window.
                start=now if floor>now else max(before,floor)
                if floor<=now-120:self._edit_floor.pop(row["id"],None)
            regular=next_regular_alarm(row,start,zone)
            snooze=row.get("snooze_until",0)
            candidates=[]
            if regular is not None and regular<=now:candidates.append((regular,True))
            if row["enabled"] and start<snooze<=now:candidates.append((snooze,False))
            fresh=[]
            for stamp,is_regular in candidates:
                key=occurrence_id("a",row["id"],stamp)
                if key not in known:
                    known.add(key)
                    self.delivered.append(key)
                    fresh.append((stamp,is_regular))
            if fresh:
                if any(is_regular for _,is_regular in fresh):
                    row=dict(row,last=datetime.fromtimestamp(regular,zone).date().isoformat())
                    if "snooze_count" in row:
                        row=dict(row,snooze_count=0,snooze_until=0)
                elif snooze:
                    row=dict(row,snooze_until=0)
                stamp,_=max(fresh)
                self.fired[row["id"]]=stamp
                due.append(row)
            rows.append(row)
        self.rows=rows
        self.delivered=self.delivered[-4096:]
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
