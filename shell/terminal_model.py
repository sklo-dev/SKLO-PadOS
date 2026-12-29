# SPDX-License-Identifier: GPL-2.0-or-later
"""Disposable Qt view; workers own PTYs and parser state."""
import time
from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Property, Signal, Slot, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from terminal_backend import SUPERVISOR_TIMEOUT, Session, dimensions, key_bytes, paste_bytes


class TerminalRows(QAbstractListModel):
    countChanged = Signal()
    Runs = Qt.ItemDataRole.UserRole + 1
    Text = Runs + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = ()

    def roleNames(self):
        return {self.Runs: b"runs", self.Text: b"plain"}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        row = self._rows[index.row()]
        if role == self.Runs:
            return self.runsAt(index.row())
        if role in (self.Text, Qt.ItemDataRole.DisplayRole):
            return "".join(run[2] for run in row).rstrip()
        return None

    @Property(int, notify=countChanged)
    def count(self):
        return len(self._rows)

    @Slot(int, result="QVariantList")
    def runsAt(self, row):
        if not 0 <= row < len(self._rows):
            return []
        return [[*run[:10], [list(glyph) for glyph in run[10]]] for run in self._rows[row]]

    def update(self, rows):
        if len(rows) != len(self._rows):
            self.beginResetModel()
            self._rows = rows
            self.endResetModel()
            self.countChanged.emit()
            return
        previous, self._rows = self._rows, rows
        start = None
        for i, row in enumerate(rows):
            if row is not previous[i] and row != previous[i]:
                if start is None:
                    start = i
            elif start is not None:
                self.dataChanged.emit(self.index(start, 0), self.index(i - 1, 0), [self.Runs, self.Text])
                start = None
        if start is not None:
            self.dataChanged.emit(self.index(start, 0), self.index(len(rows) - 1, 0), [self.Runs, self.Text])


class TerminalModel(QObject):
    changed = Signal()
    positionChanged = Signal()
    exitReady = Signal(bool)

    def __init__(self, parent=None, *, home=None, factory=Session):
        super().__init__(parent)
        self.home = home
        self.factory = factory
        self._rows = TerminalRows(self)
        self._sessions = []  # (monotonic label, Session)
        self._retiring = []
        self._counter = 0
        self._index = -1
        self._geometry = (80, 24)
        self._snapshot = None
        self._cursor = (-1, -1, True, False)
        self._tabs = []
        self._message = ""
        self._confirm = ""
        self._paste = None
        self._active = False
        self._hint_seen = False
        self._close_index = -1
        self._activity = {}  # label -> (name, busy) of the foreground process
        self._scan_at = 0.0
        self._running = ""
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self.poll)

    def current(self):
        return self._sessions[self._index][1] if 0 <= self._index < len(self._sessions) else None

    @Property(QObject, constant=True)
    def rows(self):
        return self._rows

    @Property("QVariantList", notify=changed)
    def tabs(self):
        return self._tabs

    @Property(int, notify=changed)
    def selected(self):
        return self._index

    @Property(str, notify=changed)
    def message(self):
        return self._message

    @Property(str, notify=changed)
    def confirmation(self):
        return self._confirm

    @Property(str, notify=changed)
    def closeLabel(self):
        if self._confirm == "tab" and 0 <= self._close_index < len(self._sessions):
            return str(self._sessions[self._close_index][0])
        return ""

    @Property(str, notify=changed)
    def runningLabel(self):
        """Назви вкладок, заради яких питаємо підтвердження («1: ping»)."""
        return self._running if self._confirm in ("tab", "exit") else ""

    def _title(self, number):
        name = self._activity.get(number, ("", False))[0]
        return f"{number}: {name}" if name else str(number)

    @staticmethod
    def _needs_confirmation(session):
        if not session.state()[1]:
            return False
        check = getattr(session, "running", None)
        return True if check is None else bool(check())

    def _scan_activity(self):
        # Раз на секунду: назва процесу переднього плану без пробудження робочих потоків.
        now = time.monotonic()
        if now < self._scan_at:
            return
        self._scan_at = now + 1
        for number, session in self._sessions:
            read = getattr(session, "activity", None)
            info = read() if read else None
            if info:
                self._activity[number] = (info[0], info[1])

    @Property(int, notify=positionChanged)
    def cursorX(self):
        return self._cursor[0]

    @Property(int, notify=positionChanged)
    def cursorY(self):
        return self._cursor[1]

    @Property(bool, notify=positionChanged)
    def cursorHidden(self):
        return self._cursor[2]

    @Property(bool, notify=positionChanged)
    def historyView(self):
        return self._cursor[3]

    @Property(bool, notify=changed)
    def canAdd(self):
        return self._active and len(self._sessions)+len(self._retiring) < 4 and not self._confirm

    @Slot(result=bool)
    def takeHint(self):
        if self._hint_seen:
            return False
        self._hint_seen = True
        return True

    def activate(self):
        self._active = True
        self._message = ""
        self._timer.start()
        self.poll()
        if not self._sessions:
            self.add()

    def deactivate(self):
        was_active = self._active
        self._active = False
        for _, session in self._sessions:
            session.close()
            self._retiring.append(session)
        self._sessions.clear()
        self._activity.clear()
        self._scan_at = 0.0
        self._index = -1
        self._tabs = []
        self._close_index = -1
        self._confirm = ""
        self._paste = None
        self._snapshot = None
        self._rows.update(())
        self._cursor = (-1, -1, True, False)
        self.positionChanged.emit()
        self.poll()
        if was_active:
            self.changed.emit()

    def stop(self):
        self.deactivate()
        self._timer.stop()
        # Only at shell shutdown: bounded aggregate wait, not on page/tab close.
        deadline = time.monotonic() + SUPERVISOR_TIMEOUT + .2
        for session in self._retiring:
            session.thread.join(max(0, deadline - time.monotonic()))

    @Slot()
    def poll(self):
        old = len(self._retiring)
        self._retiring = [s for s in self._retiring if s.thread.is_alive()]
        if not self._active:
            if not self._retiring:
                self._timer.stop()
            return
        self._scan_activity()
        tabs = []
        for number, session in self._sessions:
            _, alive, status, _ = session.state()
            name, busy = self._activity.get(number, ("", False))
            tabs.append({"label": str(number), "alive": alive, "status": status,
                         "name": name, "busy": alive and busy})
        if tabs != self._tabs or old != len(self._retiring):
            self._tabs = tabs
            self.changed.emit()
        session = self.current()
        if session is not None:
            snap, _, status, _ = session.state()
            if snap is not None and snap is not self._snapshot:
                self._snapshot = snap
                self._rows.update(snap[1])
                cursor = tuple(snap[2:6])
                if cursor != self._cursor:
                    self._cursor = cursor
                    self.positionChanged.emit()
            if status and status != self._message:
                self._message = status
                self.changed.emit()
            elif not status and self._message == "Запуск…":
                self._message = ""
                self.changed.emit()

    def select(self, index):
        self._index = index
        self._message = ""
        self._snapshot = None
        self._rows.update(())
        self._cursor = (-1, -1, True, False)
        self.positionChanged.emit()
        session = self.current()
        if session:
            session.resize(*self._geometry)
        self.poll()
        self.changed.emit()

    @Slot()
    def add(self):
        if not self.canAdd:
            return
        try:
            session = self.factory(*self._geometry, home=self.home)
        except (OSError, RuntimeError):
            self._message = "Не вдалося створити сеанс"
            self.changed.emit()
            return
        self._counter += 1
        self._sessions.append((self._counter, session))
        self._scan_at = 0.0
        self.select(len(self._sessions)-1)

    @Slot(int)
    def choose(self, index):
        if not self._confirm and 0 <= index < len(self._sessions) and index != self._index:
            self.select(index)

    @Slot(int, int)
    def resize(self, cols, rows):
        size = dimensions(cols, rows)
        if size != self._geometry:
            self._geometry = size
            if self.current():
                self.current().resize(*size)

    def _send(self, data):
        session = self.current()
        if not data or not session or not session.send(data):
            self._message = "Ввід недоступний або черга заповнена"
            self.changed.emit()
            return False
        if self._message:
            self._message = ""
            self.changed.emit()
        return True

    @Slot(str, bool, bool, result=bool)
    def key(self, key, ctrl, alt):
        session = self.current()
        if self._confirm or not session:
            return False
        _, _, _, modes = session.state()
        data = key_bytes(key, ctrl, alt, modes[0])
        return bool(data) and self._send(data)

    @Slot(int)
    def page(self, direction):
        if not self._confirm and self.current() and direction in (-1, 0, 1):
            self.current().page(direction)

    @Slot()
    def clearScreen(self):
        clear = getattr(self.current(), "clear", None)
        if not self._confirm and clear:
            clear()

    @Slot(int, int)
    def copyRows(self, first, last):
        first, last = sorted((first, last))
        if self._confirm or not 0 <= first <= last < self._rows.rowCount():
            return
        text = "\n".join(self._rows.data(self._rows.index(i, 0), TerminalRows.Text)
                         for i in range(first, last+1))
        QGuiApplication.clipboard().setText(text)
        self._message = "Текст скопійовано"
        self.changed.emit()

    @Slot()
    def requestPaste(self):
        session = self.current()
        if self._confirm or not session:
            return
        _, alive, _, modes = session.state()
        if not alive:
            return
        text = QGuiApplication.clipboard().text()
        try:
            paste_bytes(text, modes[1])
        except (ValueError, UnicodeError) as error:
            self._message = str(error)
            self.changed.emit()
            return
        if not text:
            return
        # All clipboard input (even single-line) needs confirmation because
        # a shell or full-screen program can interpret it immediately.
        self._paste = text
        self._confirm = "paste"
        self.changed.emit()

    @Slot()
    def requestClose(self):
        self.requestCloseTab(self._index)

    @Slot(int)
    def requestCloseTab(self, index):
        if self._confirm or not 0 <= index < len(self._sessions):
            return
        number, session = self._sessions[index]
        if self._needs_confirmation(session):
            self._scan_at = 0.0
            self._scan_activity()
            self._running = self._title(number)
            self._close_index = index
            self._confirm = "tab"
            self.changed.emit()
        else:
            self._remove(index)

    def _remove(self, index):
        if not 0 <= index < len(self._sessions):
            return
        number, session = self._sessions.pop(index)
        self._activity.pop(number, None)
        session.close()
        self._retiring.append(session)
        if index == self._index:
            self.select(min(index, len(self._sessions)-1))
        else:
            if index < self._index:
                self._index -= 1
            self.poll()
            self.changed.emit()

    def prepareExit(self):
        running = [number for number, s in self._sessions if self._needs_confirmation(s)]
        if running:
            self._scan_at = 0.0
            self._scan_activity()
            self._running = ", ".join(self._title(number) for number in running)
            self._paste = None
            self._close_index = -1
            self._confirm = "exit"
            self.changed.emit()
            return False
        return True

    @Slot()
    def cancel(self):
        was_exit = self._confirm == "exit"
        self._close_index = -1
        self._confirm = ""
        self._paste = None
        self.changed.emit()
        if was_exit:
            self.exitReady.emit(False)

    @Slot()
    def accept(self):
        action, self._confirm = self._confirm, ""
        index, self._close_index = self._close_index, -1
        if action == "exit":
            self._paste = None
            self.changed.emit()
            self.exitReady.emit(True)
        elif action == "tab":
            self._remove(index)
        elif action == "paste" and self.current() and self._paste is not None:
            text, self._paste = self._paste, None
            try:
                self._send(paste_bytes(text, self.current().state()[3][1]))
            except (ValueError, UnicodeError) as error:
                self._message = str(error)
        self._paste = None
        self.changed.emit()
