# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt bridge; QML pages are disposable, only bounded session data survives."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
import math
import os
import shutil
import sys
import time
import uuid
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QProcess, QSocketNotifier, Qt
from PySide6.QtGui import QGuiApplication
from builtin_programs import (Notes, Calculator, Stopwatch, Countdown, AlarmStore,
                              AlarmScheduler, LocalZone, ProgramError, MAX_ALARMS,
                              BUILTIN_IDS, CLOCK_IDS)
from converter_model import ConverterModel


class ProgramsModel(QObject):
    changed = Signal()
    noteChanged = Signal()
    closeReady = Signal(bool)
    fileNoteRequested = Signal(str)
    _note_done = Signal(object)
    clockChanged = Signal()
    alarmsChanged = Signal()
    alarmSavingChanged = Signal()
    alarmFormSaved = Signal()
    _alarm_done = Signal(object)

    def __init__(self, parent=None, *, home=None, notify=None, sound=True,
                 monotonic=None, countdown_clock=None, wall=None, zone=None, files_provider=None, rate_service=None):
        super().__init__(parent)
        home = Path.home() if home is None else Path(home)
        self._files_home = home
        self._files_provider = files_provider
        self._files = None
        self._terminal_home = home
        self._terminal = None
        self.notes = Notes(home)
        self.calc = Calculator()
        self._converter = ConverterModel(self, home=home, service=rate_service)
        self.watch = Stopwatch(**({"clock": monotonic} if monotonic else {}))
        self.countdown = Countdown(**({"clock": countdown_clock} if countdown_clock else {}))
        self._timer_fd = None
        self._timer_notifier = None
        if countdown_clock is None and hasattr(os, "timerfd_create") and hasattr(time, "CLOCK_BOOTTIME"):
            try:
                self._timer_fd = os.timerfd_create(time.CLOCK_BOOTTIME, flags=os.TFD_NONBLOCK | os.TFD_CLOEXEC)
                self._timer_notifier = QSocketNotifier(self._timer_fd, QSocketNotifier.Type.Read, self)
                self._timer_notifier.activated.connect(self._countdown_ready)
            except OSError:
                pass
        self.store = AlarmStore(home)
        self.scheduler = None
        self.alarm_error = ""
        self._alarm_edit_error = ""
        self._error = ""
        try:
            self.scheduler = AlarmScheduler(self.store, zone or LocalZone(), **({"wall": wall} if wall else {}),
                                            **({"monotonic": monotonic} if monotonic else {}))
        except (OSError, ValueError, UnicodeError, RecursionError):
            self.alarm_error = "Будильники недоступні: перевірте alarms.json"
        self._alarm_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="alarms")
        self._alarm_done.connect(self._complete_alarm_write, Qt.ConnectionType.QueuedConnection)
        self._alarm_saved = self.scheduler.rows if self.scheduler else []
        self._alarm_job = None
        self._alarm_retry_at, self._alarm_delay = 0.0, 1
        self.notify = notify
        self.sound_enabled = sound
        self.sound = QProcess(self)
        self.sound.setStandardOutputFile(QProcess.nullDevice())
        self.sound.setStandardErrorFile(QProcess.nullDevice())
        self.sound_limit = QTimer(self)
        self.sound_limit.setSingleShot(True)
        self.sound_limit.timeout.connect(self.sound.kill)
        self.sound.finished.connect(self.sound_limit.stop)
        self._clock_alerts = {"sklo-timer": "", "sklo-alarm": ""}
        self._app = ""
        self._storage_locked = False
        self._notes, self._query, self._selected, self._text = [], "", "", ""
        self._saved_text = self._notes_warning = ""
        self._notes_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notes")
        self._note_done.connect(self._complete_note, Qt.ConnectionType.QueuedConnection)
        self._note_job = self._note_request = None
        self._list_requested = self._save_requested = self._closing = False
        self._expression = ""
        self._result = ""
        self._sign_toggled = False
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

    def begin_storage(self, app_id):
        # GUI thread, before the worker touches data. No live app or pending writer.
        if self.stopped or self._storage_locked or self._app:
            return False
        if app_id=="sklo-notes":
            if self._note_job is not None or self._note_request is not None or self._dirty or self._save_requested:
                return False
        elif app_id=="sklo-calculator":
            if self._converter.active or self._converter.busy:
                return False
        else:return False
        self._storage_locked=app_id
        return True

    def end_storage(self):
        # Cleared rate cache must not survive in memory; converter is idle while locked.
        if self._storage_locked=="sklo-calculator":
            self._converter.service.record=None
        self._storage_locked=False

    @Slot(str, result=bool)
    def open(self, app_id):
        if self.stopped or self._storage_locked or app_id not in BUILTIN_IDS:
            return False
        if app_id == self._app:
            return True
        if self._app:
            return False
        if app_id == "sklo-files":
            if self._files is None:
                from files_model import FilesModel
                self._files = FilesModel(self, home=self._files_home, provider=self._files_provider)
                self._files.noteRequested.connect(self.fileNoteRequested.emit)
            self._files.activate()
        elif app_id == "sklo-terminal":
            if self._terminal is None:
                from terminal_model import TerminalModel
                self._terminal = TerminalModel(self, home=self._terminal_home)
                self._terminal.exitReady.connect(self.closeReady.emit)
            self._terminal.activate()
        self._app = app_id
        self._error = ""
        if app_id == "sklo-notes":
            self._list_requested = True
            self._schedule_notes()
        self.update_display()
        self.changed.emit()
        return True

    @Property(QObject, notify=changed)
    def files(self):
        return self._files

    @Property(QObject, notify=changed)
    def terminal(self):
        return self._terminal

    @Slot(result=bool)
    def prepareClose(self):
        if self._app == "sklo-files":
            return True
        if self._app == "sklo-terminal" and self._terminal is not None:
            return self._terminal.prepareExit()
        if (not self.noteBusy and not self._dirty
                and (self._note_job is None or self._note_job[0] != "save")):
            return True
        self._autosave.stop()
        self._closing = True
        self.changed.emit()
        self._schedule_notes()
        return False

    @Slot()
    def cancelClose(self):
        if self._app == "sklo-terminal" and self._terminal is not None:
            self._terminal.cancel()
            return
        self._closing = False
        if self._dirty:
            self._autosave.start()
        self.changed.emit()

    @Slot()
    def close(self):
        if self._app == "sklo-files" and self._files is not None:
            self._files.deactivate()
        if self._app == "sklo-calculator":
            self._converter.deactivate()
        if self._app == "sklo-terminal" and self._terminal is not None:
            self._terminal.deactivate()
        self._autosave.stop()
        self._app = ""
        self._selected, self._text, self._query, self._notes = "", "", "", []
        self._saved_text = self._error = self._notes_warning = ""
        self._list_requested = self._save_requested = self._closing = False
        self.update_display()
        self.noteChanged.emit()
        self.changed.emit()

    @Property(QObject, constant=True)
    def converter(self):
        return self._converter

    @Property(str, notify=changed)
    def error(self):
        if self._app == "sklo-alarm":
            return self._error or self._alarm_edit_error or self.alarm_error
        return self._error or self._notes_warning

    @Property("QVariantList", notify=changed)
    def noteRows(self):
        return self._notes

    @Property(str, notify=noteChanged)
    def selectedNote(self):
        return self._selected

    @Property(str, notify=noteChanged)
    def noteText(self):
        return self._text

    @Property(bool, notify=changed)
    def noteBusy(self):
        return self._closing or self._note_request is not None

    @property
    def _dirty(self):
        return self._text != self._saved_text

    @Slot(str)
    def searchNotes(self, query):
        if self._app != "sklo-notes":
            return
        self._query = query[:256]
        self._list_requested = True
        self._schedule_notes()

    @Slot(str)
    def selectNote(self, ident):
        if ident != self._selected:
            self._request_note("select", ident)

    @Slot()
    def newNote(self):
        self._request_note("new")

    @Slot(str)
    def editNote(self, text):
        if not self._selected or self.noteBusy or text == self._text:
            return
        self._text = text
        self._autosave.start()

    @Slot()
    def flush(self):
        self._autosave.stop()
        self._save_requested = self._dirty or (self._note_job is not None and self._note_job[0] == "save")
        self._schedule_notes()

    @Slot()
    def trashNote(self):
        if self._selected:
            self._request_note("trash", self._selected)

    @Slot(str)
    def trashNoteById(self, ident):
        if ident == self._selected or any(row["id"] == ident for row in self._notes):
            self._request_note("trash", ident)

    @Slot(str)
    def copyNote(self, ident):
        if ident == self._selected and self._app == "sklo-notes" and not self.noteBusy:
            QGuiApplication.clipboard().setText(self._text)
        elif any(row["id"] == ident for row in self._notes):
            self._request_note("copy", ident)

    @Slot()
    def clearTrash(self):
        self._request_note("clear")

    def _request_note(self, action, *args):
        if self._app != "sklo-notes" or self.noteBusy or self.stopped:
            return
        self._note_request = action, args
        if action == "trash" and args[0] == self._selected:
            self._autosave.stop()
            self._save_requested = False
        if action == "new":
            self._query = ""
            self._list_requested = True
        self.changed.emit()
        self._schedule_notes()

    def _submit_note(self, action, job, *args):
        future = self._notes_worker.submit(job, *args)
        self._note_job = action, args, future
        future.add_done_callback(self._note_done.emit)

    def _schedule_notes(self):
        if self.stopped or self._note_job is not None:
            return
        action, args = self._note_request or ("", ())
        # A foreground request freezes the editor. Autosave can run while
        # the user keeps typing, so it only commits the captured snapshot.
        save_before_action = (action in ("select", "new") or
                              (action == "trash" and args[0] != self._selected) or
                              (self._closing and not action))
        if self._dirty and (save_before_action or (self._save_requested and not action)):
            self._autosave.stop()
            self._save_requested = False
            self._submit_note("save", self.notes.save, self._selected, self._text)
        elif action in ("trash", "clear"):
            job = self.notes.trash if action == "trash" else self.notes.clear_trash
            operation = "перемістити нотатку до кошика" if action == "trash" else "очистити кошик"
            self._submit_note(action, partial(self._change_trash, job, operation), *args)
        elif action:
            job = self.notes.load if action in ("select", "copy") else self.notes.create
            self._submit_note(action, job, *args)
        elif self._closing:
            self._closing = False
            self.closeReady.emit(True)
        elif self._list_requested:
            self._list_requested = False
            self._submit_note("list", self.notes.listing, self._query)

    def _change_trash(self, job, operation, *args):
        # Also report failures when the panel or shell closes during the job.
        try:
            warning = job(*args)
        except (OSError, ValueError) as error:
            detail = str(error) if isinstance(error, ProgramError) else type(error).__name__
            print(f"Нотатки: не вдалося {operation} ({detail})", file=sys.stderr)
            raise
        if warning:
            print(f"Нотатки: {warning}", file=sys.stderr)
        return warning

    @Slot(object)
    def _complete_note(self, future):
        if self.stopped:
            return
        action, args, _ = self._note_job
        self._note_job = None
        if action == "list" and (self._app != "sklo-notes" or self._closing or self._list_requested):
            self._schedule_notes()
            return
        if action not in ("list", "save"):
            self._note_request = None
        try:
            result = future.result()
        except (OSError, ValueError) as error:
            if action == "list":
                self._notes = []
                self._notes_warning = (str(error) if isinstance(error, ProgramError)
                                       else "Не вдалося прочитати список нотаток")
                self.changed.emit()
            else:
                if action == "save" and args[1] == self._text:
                    self._save_requested = False
                    if self._note_request and self._note_request[0] in ("select", "new", "trash"):
                        self._note_request = None
                    if self._closing and self._note_request is None:
                        self._closing = False
                        self.closeReady.emit(False)
                self.failure(error)
        else:
            if action == "list":
                self._notes, self._notes_warning = result
            else:
                self._error = result if action == "trash" else ""
            if action == "save":
                self._saved_text = args[1]
            elif action == "copy":
                if self._app == "sklo-notes":
                    QGuiApplication.clipboard().setText(result)
            elif action in ("new", "select") or (action == "trash" and args[0] == self._selected):
                if action == "select":
                    ident, text = args[0], result
                else:
                    ident, text = result if action == "new" else "", ""
                self._autosave.stop()
                self._save_requested = False
                self._selected, self._text, self._saved_text = ident, text, text
                self.noteChanged.emit()
            if action in ("save", "new", "trash") and not self._closing:
                self._list_requested = True
            self.changed.emit()
        self._schedule_notes()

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
            unwrap = self._sign_toggled and not self._result
            if unwrap:
                candidate = base[2:-1]
            elif self._result.startswith("-"):
                candidate = base[1:]
            else:
                candidate = "−(" + base + ")"
            if len(candidate) <= 160:
                self._expression, self._result = candidate, ""
                self._sign_toggled = candidate.startswith("−(") and not unwrap
        elif key in tuple("0123456789.+−×÷%()"):
            base = self._expression
            if self._result:
                base = self._result if key in "+−×÷%" else ""
            if len(base) < 160:
                self._expression, self._result = base + key, ""
        if key != "±":
            self._sign_toggled = False
        self.changed.emit()

    @Slot(str)
    def recall(self, value):
        if any(row["result"] == value for row in self.calc.history):
            self._expression, self._result = value, ""
            self._sign_toggled = False
            self._error = ""
            self.changed.emit()

    def update_display(self):
        if self._app == "sklo-stopwatch" and self.watch.started is not None:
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

    def _arm_countdown(self):
        if self._timer_fd is not None:
            try:
                os.timerfd_settime(self._timer_fd, flags=os.TFD_TIMER_ABSTIME,
                                   initial=self.countdown.deadline or 0)
            except OSError:
                self._close_timer_fd()

    def _countdown_ready(self):
        try:
            os.read(self._timer_fd, 8)
        except BlockingIOError:
            return
        self.tick()

    def _close_timer_fd(self):
        if self._timer_fd is not None:
            self._timer_notifier.setEnabled(False)
            os.close(self._timer_fd)
            self._timer_fd = None

    @Slot(int)
    def timerStart(self, seconds):
        try:
            if self.countdown.tick():
                self._clock_alert("sklo-timer", "Час вичерпано")
            self.countdown.start(seconds)
            self._arm_countdown()
            self.clockChanged.emit()
            self._error = ""
            self._clock_alerts["sklo-timer"] = ""
            self.changed.emit()
        except ProgramError as error:
            self.failure(error)

    @Slot()
    def timerToggle(self):
        # Do not silently pause an already elapsed timer.
        if self.countdown.tick():
            self._clock_alert("sklo-timer", "Час вичерпано")
        else:
            self.countdown.toggle()
        self._arm_countdown()
        self.clockChanged.emit()
        self.changed.emit()

    @Slot()
    def timerCancel(self):
        self.countdown.cancel()
        self._arm_countdown()
        self._clock_alerts["sklo-timer"] = ""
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

    @Property(bool, notify=alarmSavingChanged)
    def alarmSaving(self):
        return self._alarm_job is not None

    def save_alarms(self, rows, *, reset_form=False):
        if self.stopped or self.alarmSaving:
            return False
        try:
            self.store.validate(rows)
        except ValueError as error:
            return self.failure(error)
        self._error = self._alarm_edit_error = ""
        self._write_alarms(rows, replace=True, reset_form=reset_form)
        self.changed.emit()
        return True

    def _write_alarms(self, rows, *, replace=False, reset_form=False):
        future = self._alarm_worker.submit(self.store.save, rows)
        self._alarm_job = future, rows, replace, reset_form
        future.add_done_callback(self._alarm_done.emit)
        self.alarmSavingChanged.emit()

    def _retry_alarm_write(self):
        if (not self.stopped and not self.alarmSaving and self.scheduler.rows != self._alarm_saved
                and self.scheduler.monotonic() >= self._alarm_retry_at):
            self._write_alarms(self.scheduler.rows)

    @Slot(object)
    def _complete_alarm_write(self, future):
        if self.stopped:
            return
        _, rows, replace, reset_form = self._alarm_job
        self._alarm_job = None
        try:
            future.result()
        except (OSError, ValueError) as error:
            if replace:
                self._alarm_edit_error = (str(error) if isinstance(error, ProgramError)
                                          else "Не вдалося зберегти зміни будильника")
            else:
                self.alarm_error = "Не вдалося зберегти стан будильника"
                self._alarm_retry_at = self.scheduler.monotonic() + self._alarm_delay
                self._alarm_delay = min(60, self._alarm_delay * 2)
        else:
            self._alarm_saved = rows
            self._alarm_retry_at, self._alarm_delay = 0.0, 1
            self.alarm_error = ""
            if replace:
                # The old schedule can fire during a write. Keep its last
                # date for alarms whose time and days survived the edit.
                current = {row["id"]: row for row in self.scheduler.rows}
                merged = []
                for row in rows:
                    old = current.get(row["id"])
                    if old and all(row[k] == old[k] for k in ("hour", "minute", "days")):
                        row = dict(row, last=old["last"])
                    merged.append(row)
                self.scheduler.replace(merged)
                self.alarmsChanged.emit()
                if reset_form:
                    self.alarmFormSaved.emit()
            elif self.scheduler.rows == rows:
                self.scheduler.sync_wake()
        self.alarmSavingChanged.emit()
        self.changed.emit()
        self._retry_alarm_write()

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
        return self.save_alarms([r for r in rows if r["id"] != ident] + [row], reset_form=True)

    @Slot(str)
    def alarmToggle(self, ident):
        if self.scheduler and any(r["id"] == ident for r in self.scheduler.rows):
            self.save_alarms([dict(r, enabled=not r["enabled"]) if r["id"] == ident else r for r in self.scheduler.rows])

    @Slot(str)
    def alarmDelete(self, ident):
        if self.scheduler:
            self.save_alarms([r for r in self.scheduler.rows if r["id"] != ident])

    @Property(str, notify=changed)
    def timerAlert(self):
        return self._clock_alerts["sklo-timer"]

    @Property(str, notify=changed)
    def alarmAlert(self):
        return self._clock_alerts["sklo-alarm"]

    def _clock_alert(self, app_id, body):
        summary = {"sklo-timer": "Таймер", "sklo-alarm": "Будильник"}[app_id]
        sent = bool(self.notify and self.notify(summary, body))
        self._clock_alerts[app_id] = summary + ": " + body + ("" if sent else " · сервер сповіщень недоступний")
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
            self._clock_alert("sklo-timer", "Час вичерпано")
        if self.scheduler:
            due = self.scheduler.tick()
            if due:
                self.alarmsChanged.emit()
                self._clock_alert("sklo-alarm", ", ".join(f"{r['hour']:02d}:{r['minute']:02d}" for r in due))
            self._retry_alarm_write()
        available = self.alarmsAvailable
        if available != self._zone_available:
            self._zone_available = available
            self.alarmsChanged.emit()
        if self._app in CLOCK_IDS:
            self.clockChanged.emit()

    def _save_after_failed_trash(self, trash, ident, text):
        try:
            trash.result()
        except (OSError, ValueError):
            self.notes.save(ident, text)

    @Slot()
    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        if self._files is not None:
            self._files.stop()
        self._converter.stop()
        if self._terminal is not None:
            self._terminal.stop()
        self._timer.stop()
        self._display.stop()
        self._autosave.stop()
        self._close_timer_fd()
        save = None
        action, args, future = self._note_job or ("", (), None)
        if self._selected and (self._dirty or action == "save"):
            if action == "trash" and args[0] == self._selected:
                save = self._notes_worker.submit(self._save_after_failed_trash, future, self._selected, self._text)
            else:
                save = self._notes_worker.submit(self.notes.save, self._selected, self._text)
        self._notes_worker.shutdown(wait=True)
        if save is not None:
            try:
                save.result()
            except (OSError, ValueError):
                print("Нотатки: не вдалося зберегти зміни перед завершенням", file=sys.stderr)
        self._alarm_worker.shutdown(wait=True)
        if self._alarm_job is not None:
            try:
                self._alarm_job[0].result()
            except (OSError, ValueError):
                print("Будильники: не вдалося завершити запис", file=sys.stderr)
        self.sound_limit.stop()
        if self.sound.state() != QProcess.ProcessState.NotRunning:
            self.sound.kill()
            self.sound.waitForFinished(200)
