# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt bridge; QML pages are disposable, only bounded session data survives."""
from pathlib import Path
import math
import shutil
import sys
import uuid
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QProcess
from builtin_programs import (Notes, Calculator, Stopwatch, Countdown, AlarmStore,
                              AlarmScheduler, LocalZone, ProgramError, MAX_ALARMS,
                              BUILTIN_IDS)


class ProgramsModel(QObject):
    changed = Signal()
    noteChanged = Signal()
    clockChanged = Signal()
    alarmsChanged = Signal()

    def __init__(self, parent=None, *, home=None, notify=None, sound=True,
                 monotonic=None, wall=None, zone=None):
        super().__init__(parent)
        home = Path.home() if home is None else Path(home)
        self.notes = Notes(home)
        self.calc = Calculator()
        self.watch = Stopwatch(**({"clock": monotonic} if monotonic else {}))
        self.countdown = Countdown(**({"clock": monotonic} if monotonic else {}))
        self.store = AlarmStore(home)
        self.scheduler = None
        self.alarm_error = ""
        self._error = ""
        try:
            self.scheduler = AlarmScheduler(self.store, zone or LocalZone(), **({"wall": wall} if wall else {}),
                                            **({"monotonic": monotonic} if monotonic else {}))
        except (OSError, ValueError, UnicodeError, RecursionError):
            self.alarm_error = "Будильники недоступні: перевірте alarms.json"
        self.notify = notify
        self.sound_enabled = sound
        self.sound = QProcess(self)
        self.sound.setStandardOutputFile(QProcess.nullDevice())
        self.sound.setStandardErrorFile(QProcess.nullDevice())
        self.sound_limit = QTimer(self)
        self.sound_limit.setSingleShot(True)
        self.sound_limit.timeout.connect(self.sound.kill)
        self.sound.finished.connect(lambda *_: self.sound_limit.stop())
        self._alert = ""
        self._app = ""
        self._notes, self._query, self._selected, self._text = [], "", "", ""
        self._dirty = False
        self._expression = ""
        self._result = ""
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(500)
        self._autosave.timeout.connect(self.flush)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.tick)
        self._timer.start()
        self._display = QTimer(self)
        self._display.setInterval(100)
        self._display.timeout.connect(self.clockChanged.emit)
        self._zone_available = self.alarmsAvailable
        self.stopped = False

    def failure(self, error):
        self._error = str(error) if isinstance(error, ProgramError) else "Не вдалося виконати дію; перевірте дані й права"
        self.changed.emit()
        return False

    @Slot(str, result=bool)
    def open(self, app_id):
        if app_id not in BUILTIN_IDS:
            return False
        if app_id == self._app:
            return True
        if not self.close():
            return False
        self._app = app_id
        self._error = ""
        if app_id == "sklo-notes":
            self.refresh_notes()
        self.update_display()
        self.changed.emit()
        return True

    @Slot(result=bool)
    def close(self):
        if not self.flush():
            return False
        self._app = ""
        self._selected, self._text, self._query, self._notes = "", "", "", []
        self._error = ""
        self.update_display()
        self.noteChanged.emit()
        self.changed.emit()
        return True

    @Property(str, notify=changed)
    def error(self):
        return self._error or (self.alarm_error if self._app == "sklo-clock" else "")

    @Property("QVariantList", notify=changed)
    def noteRows(self):
        return self._notes

    @Property(str, notify=noteChanged)
    def selectedNote(self):
        return self._selected

    @Property(str, notify=noteChanged)
    def noteText(self):
        return self._text

    def refresh_notes(self):
        try:
            self._notes = self.notes.list(self._query)
        except (OSError, ValueError, UnicodeError) as error:
            self.failure(error)
            return False
        self.changed.emit()
        return True

    @Slot(str)
    def searchNotes(self, query):
        self._query = query[:256]
        self._error = ""
        self.refresh_notes()

    @Slot(str, result=bool)
    def selectNote(self, ident):
        if ident == self._selected:
            return True
        if not self.flush():
            return False
        try:
            text = self.notes.load(ident)
        except (OSError, ValueError, UnicodeError) as error:
            return self.failure(error)
        self._selected, self._text = ident, text
        self._error = ""
        self.noteChanged.emit()
        self.changed.emit()
        return True

    @Slot()
    def newNote(self):
        if not self.flush():
            return
        try:
            ident = self.notes.create()
        except (OSError, ValueError) as error:
            self.failure(error)
            return
        self._query = ""
        self.selectNote(ident)
        self.refresh_notes()

    @Slot(str)
    def editNote(self, text):
        if not self._selected or text == self._text:
            return
        self._text, self._dirty = text, True
        self._autosave.start()

    @Slot(result=bool)
    def flush(self):
        self._autosave.stop()
        if not self._dirty:
            return True
        try:
            self.notes.save(self._selected, self._text)
        except (OSError, ValueError, UnicodeError) as error:
            return self.failure(error)
        self._dirty = False
        self._error = ""
        self.refresh_notes()
        return True

    @Slot()
    def trashNote(self):
        if not self._selected or not self.flush():
            return
        try:
            self.notes.trash(self._selected)
        except (OSError, ValueError) as error:
            self.failure(error)
            return
        self._selected, self._text = "", ""
        self._error = ""
        self.noteChanged.emit()
        self.refresh_notes()

    @Property(str, notify=changed)
    def expression(self):
        return self._expression

    @Property(str, notify=changed)
    def result(self):
        return self._result

    @Property("QVariantList", notify=changed)
    def history(self):
        return self.calc.history

    @Slot(str)
    def calcKey(self, key):
        self._error = ""
        if key == "AC":
            self._expression = self._result = ""
        elif key == "⌫":
            self._expression = self._expression[:-1]
            self._result = ""
        elif key == "=":
            try:
                self._result = self.calc.evaluate(self._expression)
            except ProgramError as error:
                self._result = ""
                self.failure(error)
                return
        elif key == "±":
            base = self._result or self._expression or "0"
            candidate = "−(" + base + ")"
            if len(candidate) <= 160:
                self._expression, self._result = candidate, ""
        elif key in tuple("0123456789.+−×÷%()"):
            base = self._expression
            if self._result:
                base = self._result if key in "+−×÷%" else ""
            if len(base) < 160:
                self._expression, self._result = base + key, ""
        self.changed.emit()

    @Slot(str)
    def recall(self, value):
        if any(row["result"] == value for row in self.calc.history):
            self._expression, self._result = value, ""
            self._error = ""
            self.changed.emit()

    def update_display(self):
        if self._app == "sklo-clock" and self.watch.started is not None:
            self._display.start()
        else:
            self._display.stop()

    @Property(float, notify=clockChanged)
    def elapsed(self):
        return self.watch.elapsed()

    @Property(bool, notify=clockChanged)
    def stopwatchRunning(self):
        return self.watch.started is not None

    @Property("QVariantList", notify=changed)
    def laps(self):
        return list(reversed(self.watch.laps))

    @Slot()
    def stopwatchToggle(self):
        self.watch.toggle()
        self.update_display()
        self.clockChanged.emit()
        self.changed.emit()

    @Slot()
    def stopwatchLap(self):
        self.watch.lap()
        self.changed.emit()

    @Slot()
    def stopwatchReset(self):
        self.watch.reset()
        self.update_display()
        self.clockChanged.emit()
        self.changed.emit()

    @Property(int, notify=clockChanged)
    def remaining(self):
        return math.ceil(self.countdown.remaining())

    @Property(bool, notify=clockChanged)
    def timerRunning(self):
        return self.countdown.deadline is not None

    @Slot(int)
    def timerStart(self, seconds):
        try:
            if self.countdown.tick():
                self.alert("Таймер", "Час вичерпано")
            self.countdown.start(seconds)
            self.clockChanged.emit()
            self._error = ""
            self.changed.emit()
        except ProgramError as error:
            self.failure(error)

    @Slot()
    def timerToggle(self):
        # Do not silently pause an already elapsed timer.
        if self.countdown.tick():
            self.alert("Таймер", "Час вичерпано")
        else:
            self.countdown.toggle()
        self.clockChanged.emit()
        self.changed.emit()

    @Slot()
    def timerCancel(self):
        self.countdown.cancel()
        self.clockChanged.emit()
        self.changed.emit()

    @Property("QVariantList", notify=alarmsChanged)
    def alarms(self):
        return self.scheduler.rows if self.scheduler else []

    @Property(bool, constant=True)
    def wakeAvailable(self):
        return False

    @Property(bool, notify=alarmsChanged)
    def alarmsAvailable(self):
        return self.scheduler is not None and self.scheduler.zone() is not None

    def save_alarms(self, rows):
        try:
            self.scheduler.replace(rows)
        except (OSError, ValueError, UnicodeError) as error:
            return self.failure(error)
        self._error = ""
        self.alarmsChanged.emit()
        self.changed.emit()
        return True

    @Slot(str, int, int, "QVariantList", result=bool)
    def alarmSave(self, ident, hour, minute, days):
        if not self.scheduler:
            return False
        rows = list(self.scheduler.rows)
        existing = next((r for r in rows if r["id"] == ident), None)
        if ident and existing is None:
            return False
        if not existing and len(rows) >= MAX_ALARMS:
            return self.failure(ProgramError("Межа: 32 будильники"))
        # QML integers may arrive as floating-point QVariant values.
        if any(type(d) not in (int, float) or not math.isfinite(d) or int(d) != d for d in days):
            return self.failure(ProgramError("Некоректні дні"))
        row = dict(id=ident or uuid.uuid4().hex, hour=hour, minute=minute,
                   days=sorted(int(d) for d in days), enabled=existing["enabled"] if existing else True, last="")
        if existing and all(row[k] == existing[k] for k in ("hour", "minute", "days")):
            row["last"] = existing["last"]
        return self.save_alarms([r for r in rows if r["id"] != ident] + [row])

    @Slot(str)
    def alarmToggle(self, ident):
        if self.scheduler and any(r["id"] == ident for r in self.scheduler.rows):
            self.save_alarms([dict(r, enabled=not r["enabled"]) if r["id"] == ident else r for r in self.scheduler.rows])

    @Slot(str)
    def alarmDelete(self, ident):
        if self.scheduler:
            self.save_alarms([r for r in self.scheduler.rows if r["id"] != ident])

    @Property(str, notify=changed)
    def lastAlert(self):
        return self._alert

    def alert(self, summary, body):
        sent = bool(self.notify and self.notify(summary, body))
        self._alert = summary + ": " + body + ("" if sent else " · сервер сповіщень недоступний")
        if self.sound_enabled and self.sound.state() == QProcess.ProcessState.NotRunning:
            # Existing optional system utility/sound only. No shell, no installation.
            player = shutil.which("paplay") or shutil.which("aplay")
            paths = ("/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga",
                     "/usr/share/sounds/freedesktop/stereo/complete.oga",
                     "/usr/share/sounds/alsa/Front_Center.wav")
            if player:
                sound = next((p for p in paths if Path(p).is_file() and (Path(player).name != "aplay" or p.endswith(".wav"))), None)
                if sound:
                    self.sound.start(player, [sound])
                    self.sound_limit.start(5000)
        self.changed.emit()

    @Slot()
    def tick(self):
        if self.countdown.tick():
            self.alert("Таймер", "Час вичерпано")
        if self.scheduler:
            try:
                due = self.scheduler.tick()
                if due:
                    self.alarmsChanged.emit()
                    self.alert("Будильник", ", ".join(f"{r['hour']:02d}:{r['minute']:02d}" for r in due))
            except (OSError, ValueError, UnicodeError):
                self.alarm_error = "Не вдалося зберегти стан будильника"
                self.changed.emit()
        available = self.alarmsAvailable
        if available != self._zone_available:
            self._zone_available = available
            self.alarmsChanged.emit()
        if self._app == "sklo-clock":
            self.clockChanged.emit()

    @Slot()
    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self._timer.stop()
        self._display.stop()
        self._autosave.stop()
        if not self.flush():
            print("Нотатки: не вдалося зберегти зміни перед завершенням", file=sys.stderr)
        self.sound_limit.stop()
        if self.sound.state() != QProcess.ProcessState.NotRunning:
            self.sound.kill()
            self.sound.waitForFinished(200)
