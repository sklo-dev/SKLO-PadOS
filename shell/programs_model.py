# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt bridge; QML pages are disposable, only bounded session data survives."""
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from datetime import datetime, timezone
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
                              BUILTIN_IDS, CLOCK_IDS, GAME_APPS, boottime, alarm_occurrences, boot_identity,
                              next_alarm)
from time_client import WAKE_HORIZON, WAKE_LEAD, occurrence_id
from calendar_model import CalendarModel
from vault_auth import UnlockThrottle
from reminders_model import RemindersModel
from reminders_store import wake_entries as reminder_wake_entries
from local_calendar import reminders
from converter_model import ConverterModel
from alarm_ring import AlarmSound, RingQueue, DEFAULT_MELODY, melody_choices, key_fd, RING_SECONDS
from audio_backend import read_keys
import fcntl


class ProgramsModel(QObject):
    changed = Signal()
    opened = Signal(str)
    noteChanged = Signal()
    noteStateChanged = Signal()
    closeReady = Signal(bool)
    # «Файли» ↔ «Перегляд»: заміна вбудованої програми без закриття.
    programSwitched = Signal(str)
    fileNoteRequested = Signal(str)
    scanFolderRequested = Signal(str)
    _note_done = Signal(object)
    clockChanged = Signal()
    alarmsChanged = Signal()
    alarmSavingChanged = Signal()
    alarmFormSaved = Signal()
    ringingChanged = Signal()
    _alarm_done = Signal(object)
    _wake_done = Signal(object)

    def __init__(self, parent=None, *, home=None, notify=None, sound=True,
                 monotonic=None, countdown_clock=None, wall=None, zone=None, files_provider=None, rate_service=None, wake=None,
                 vault_screen_on=lambda: True, vault_can_open=lambda: True, alarm_clock=boottime,
                 vault_screen_generation=lambda: None,
                 capture_alarm_keys=False, alarm_player=None, reminder_notify=None, calendar_notify=None,
                 news_helper=None):
        super().__init__(parent)
        home = Path.home() if home is None else Path(home)
        self._files_home = home
        self._files_provider = files_provider
        self._files = None
        self._viewer_from_files = False
        self._printing = None
        self._scanner = None
        self._terminal_home = home
        self._terminal = None
        self._games_home = home
        self._games = None
        self._vault_home = home
        self._vault_screen_on = vault_screen_on
        self._news_helper = news_helper
        self._news = None
        self._vault_screen_generation=vault_screen_generation
        self._vault_can_open = vault_can_open
        self._vault = None
        self._vault_auth=UnlockThrottle(home)
        self._vault_section_active = False
        self.notes = Notes(home)
        self.calc = Calculator()
        self._converter = ConverterModel(self, home=home, service=rate_service)
        self.watch = Stopwatch(**({"clock": monotonic} if monotonic else {}))
        self._timer_total = 0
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
        self._wake = wake
        self.stopped = False
        self._wake_available = False
        self._wake_error = ""
        self._wake_job = None
        self._wake_dirty = True
        self._wake_next = 0
        self._wake_zone = None
        self._wake_clock = None
        self._wake_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rtc-wake") if wake else None
        self._wake_done.connect(self._finish_wake, Qt.ConnectionType.QueuedConnection)
        self.store = AlarmStore(home)
        self.scheduler = None
        self.alarm_error = ""
        self._alarm_edit_error = ""
        self._error = ""
        try:
            self.scheduler = AlarmScheduler(self.store, zone or LocalZone(), **({"wall": wall} if wall else {}),
                                            **({"monotonic": monotonic} if monotonic else {}),
                                            resume_clock=boottime if wake is not None else None)
        except (OSError, ValueError, UnicodeError, RecursionError):
            self.alarm_error = "Будильники недоступні: перевірте alarms.json"
        self._alarm_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="alarms")
        self._alarm_done.connect(self._complete_alarm_write, Qt.ConnectionType.QueuedConnection)
        self._alarm_saved = self.scheduler.rows if self.scheduler else []
        self._alarm_saved_rings = self.scheduler.saved_rings[:] if self.scheduler else []
        self._alarm_saved_delivered = self.scheduler.delivered[:] if self.scheduler else []
        self._alarm_job = None
        self._alarm_retry_at, self._alarm_delay = 0.0, 1
        self.notify = notify
        self.sound_enabled = sound
        self._ring=RingQueue(alarm_clock)
        self._ring_boot_id=boot_identity() if hasattr(time,"CLOCK_BOOTTIME") else None
        self._ring_announcements={}
        self._missed_pending=[]
        self._dismiss_pending=None
        self._playing_occurrence=None
        self._alarm_player=alarm_player or AlarmSound(alarm_clock)
        self._capture_alarm_keys=capture_alarm_keys
        self._alarm_key_fd=None
        self._alarm_key_cursor=0
        self._snooze_pending=None
        self._snooze_committed=False
        self._ring_action_error=""
        self._alarm_audio_timer=QTimer(self)
        self._alarm_audio_timer.setInterval(200)
        self._alarm_audio_timer.timeout.connect(self._alarm_audio_tick)
        self.sound = QProcess(self)
        self.sound.setStandardOutputFile(QProcess.nullDevice())
        self.sound.setStandardErrorFile(QProcess.nullDevice())
        self.sound_limit = QTimer(self)
        self.sound_limit.setSingleShot(True)
        self.sound_limit.timeout.connect(self._stop_sound)
        self.sound.finished.connect(self._sound_finished)
        self.sound.errorOccurred.connect(self._sound_error)
        self._sound_command=None
        self._sound_attempts=0
        self._sound_retry=QTimer(self)
        self._sound_retry.setSingleShot(True)
        self._sound_retry.timeout.connect(self._play_sound)
        self._clock_alerts = {"sklo-timer": "", "sklo-alarm": "", "sklo-calendar": ""}
        self._calendar = CalendarModel(
            self, home=home, zone=self.scheduler.zone if self.scheduler else LocalZone(),
            wall=wall or time.time, notify=(lambda body: notify("Календар", body)) if notify else None,
            on_reminder=lambda body,sent: self._present_alert("sklo-calendar", "Календар", body, sent),
            startup_grace=wake is not None,notify_event=calendar_notify,screen_on=vault_screen_on,vault_auth=self._vault_auth,screen_generation=vault_screen_generation,
            on_write_warning=lambda body:notify("Календар",body) if notify else False)
        self._calendar.eventsSaved.connect(self._wake_changed)
        self._reminders=RemindersModel(self,home=home,zone=self._calendar.zone,wall=wall or time.time,
            notify=reminder_notify,startup_grace=wake is not None,
            on_status=lambda body:reminder_notify("Нагадування",body,None) if reminder_notify else False,
            on_notice=lambda body,sent:self._present_alert("sklo-reminders","Нагадування",body,sent))
        self._reminders.scheduleSaved.connect(self._wake_changed)
        self._app = ""
        self._hub = None
        self._storage_locked = False
        self._notes, self._query, self._selected, self._text = [], "", "", ""
        self._trash_rows=[]
        self._trash_confirmed={}
        self._trash_revision=0
        self._saved_text = self._notes_warning = ""
        self._notes_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="notes")
        self._note_done.connect(self._complete_note, Qt.ConnectionType.QueuedConnection)
        self._note_job = self._note_request = None
        self._trash_count = 0
        self.changed.connect(self.noteStateChanged.emit)
        self.noteChanged.connect(self.noteStateChanged.emit)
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
        self._display = QTimer(self)
        self._display.setInterval(100)
        self._display.timeout.connect(self.clockChanged.emit)
        self._zone_available = self.alarmsAvailable
        self._timer.start()
        if self.scheduler:
            self._restore_rings()
        if self._wake is not None:
            self._sync_wake(force=True)

    @Property(QObject, constant=True)
    def calendar(self):return self._calendar

    @Property(QObject, constant=True)
    def hub(self):
        if self._hub is None:
            from home_model import HomeSummary
            self._hub = HomeSummary(self)
        return self._hub

    @Property(QObject, constant=True)
    def news(self):
        if self._news is None:
            from news_model import NewsSummary
            self._news = NewsSummary(self, helper=self._news_helper, screen_on=self._vault_screen_on)
        return self._news

    @Property(QObject,constant=True)
    def reminders(self):return self._reminders

    @Slot()
    def _wake_changed(self):
        if self._wake is not None and not self.stopped:
            self._wake_dirty = True
            self._sync_wake()

    def _sync_wake(self,force=False):
        if self._wake is None or self.stopped or self._wake_job is not None:
            return
        if self.scheduler is None or not self._calendar.available or not self._reminders.available:
            self._wake_available=False
            self._wake_error="Не можна замінити RTC: один зі списків недоступний"
            self.alarmsChanged.emit()
            if self._snooze_committed:self._complete_snooze(False)
            return
        zone=self.scheduler.zone()
        if zone is None:
            self._wake_available=False
            self._wake_error="Часовий пояс недоступний"
            self.alarmsChanged.emit()
            if self._snooze_committed:self._complete_snooze(False)
            return
        now=self.scheduler.wall()
        boot=boottime()
        previous=self._wake_clock
        self._wake_clock=(now,boot)
        if self._wake_zone is not zone or (previous and abs((now-previous[0])-(boot-previous[1]))>2):
            self._wake_dirty = True
        self._wake_zone=zone
        if not force and not self._wake_dirty and time.monotonic()<self._wake_next:
            return
        # Never publish unsaved edits; last-fired records are retried separately.
        earliest = math.ceil(now + WAKE_LEAD)
        latest = int(now + WAKE_HORIZON - 60)
        entries=alarm_occurrences(self._alarm_saved,earliest-1,zone,delivered=set(self._alarm_saved_delivered))
        entries += [(occurrence_id("c",row["id"],due),due) for row,due in
                    reminders(self._calendar.saved_rows,earliest-1,latest,zone)]
        entries += reminder_wake_entries(self._reminders.saved_state,earliest-1,latest,zone)
        # The adapter applies the limit after filtering against current helper time.
        entries=tuple(entry for entry in entries if earliest <= entry[1] <= latest)
        self._wake_dirty = False
        self._wake_job=self._wake_worker.submit(self._wake.replace,entries)
        self._wake_job.add_done_callback(self._wake_done.emit)

    @Slot(object)
    def _finish_wake(self,future):
        if self.stopped:return
        self._wake_job=None
        if self._wake_dirty:
            self._sync_wake(force=True)
            return
        try:
            self._wake_available=bool(future.result())
            self._wake_error=self._wake.error
        except Exception:
            self._wake_available=False
            self._wake_error="Не вдалося перевірити RTC"
        self._wake_next=time.monotonic()+(60 if self._wake_available and not self._wake_error else 15)
        self.alarmsChanged.emit()
        if self._snooze_committed:
            _,stamp,ident=self._snooze_pending
            status=getattr(self._wake,"status",None) or {}
            expected=dict(id=occurrence_id("a",ident,stamp),utc=stamp)
            verified=self._wake_available and not self._wake_error and expected in status.get("alarms",[])
            self._complete_snooze(verified)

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
        elif app_id=="sklo-converter":
            if self._converter.active or self._converter.busy:
                return False
        else:return False
        self._storage_locked=app_id
        return True

    def end_storage(self):
        # Cleared rate cache must not survive in memory; converter is idle while locked.
        if self._storage_locked=="sklo-converter":
            self._converter.clear_rates()
        self._storage_locked=False

    @Slot(str, result=bool)
    def open(self, app_id):
        if self.stopped or self._storage_locked or app_id not in BUILTIN_IDS:
            return False
        if self._vault_section_active and not (app_id == "sklo-vault" and self._app == app_id):
            return False
        if app_id == self._app:
            self.opened.emit(app_id)
            return True
        if self._app:
            return False
        if app_id == "sklo-vault":
            if not self._activate_vault():
                return False
        elif app_id == "sklo-files":
            self._ensure_files().activate()
        elif app_id == "sklo-viewer":
            self._viewer_from_files = False
        elif app_id == "sklo-terminal":
            if self._terminal is None:
                from terminal_model import TerminalModel
                self._terminal = TerminalModel(self, home=self._terminal_home)
                self._terminal.exitReady.connect(self.closeReady.emit)
            self._terminal.activate()
        elif app_id == "sklo-scanner":
            if self._scanner is None:
                from print_model import ScanModel
                self._scanner = ScanModel(self, self._files_home)
                self._scanner.folderRequested.connect(self.scanFolderRequested.emit)
                self._scanner.printRequested.connect(self._print_scan)
                self._scanner.exitReady.connect(self.closeReady.emit)
            self._scanner.activate()
        elif app_id in GAME_APPS:
            from games_model import GamesModel
            self._games = GamesModel(self, home=self._games_home, screen_on=self._vault_screen_on,
                                     kind=GAME_APPS[app_id])
            self._games.closeReady.connect(self.closeReady.emit)
        self._app = app_id
        if app_id=="sklo-reminders":self._reminders.set_active(True)
        self._error = ""
        if app_id == "sklo-notes":
            self._list_requested = True
            self._schedule_notes()
        self.update_display()
        self.changed.emit()
        self.opened.emit(app_id)
        return True

    def _ensure_files(self):
        if self._files is None:
            from files_model import FilesModel
            self._files = FilesModel(self, home=self._files_home, provider=self._files_provider)
            self._files.noteRequested.connect(self.fileNoteRequested.emit)
            self._files.printRequested.connect(self._print_file)
            self._files.previewChanged.connect(self._file_previewed)
        return self._files

    @Slot()
    def _file_previewed(self):
        # Документ, відкритий із «Файлів», показує «Перегляд»; стан «Файлів» лишається.
        if self._app == "sklo-files" and self._files.preview and not self.stopped:
            self._viewer_from_files = True
            self._app = "sklo-viewer"
            self.changed.emit()
            self.programSwitched.emit(self._app)

    @Property(bool, notify=changed)
    def viewerFromFiles(self):
        return self._viewer_from_files

    @Slot(result=bool)
    def returnToFiles(self):
        """«Назад» у «Перегляді», відкритому з «Файлів»; False — просто закрити програму."""
        if self._app != "sklo-viewer" or not self._viewer_from_files:
            return False
        if self._files.busy:
            self._files.cancel()
        self._files.closePreview()
        self._app = "sklo-files"
        self.programSwitched.emit(self._app)
        self.changed.emit()
        return True

    @Slot()
    def openFilesFromViewer(self):
        if self._app != "sklo-viewer" or self.stopped:
            return
        files = self._ensure_files()
        files.deactivate()
        files.activate()
        self._app = "sklo-files"
        self.programSwitched.emit(self._app)
        self.changed.emit()

    @Slot(str, result=bool)
    def viewScreenshot(self, path):
        if self.stopped or self._app not in ("sklo-files", "sklo-viewer"):
            return False
        files = self._ensure_files()
        if not files.active:
            files.activate(scan=False)
        return files.openScreenshot(path)

    @Property(QObject, notify=changed)
    def printing(self): return self._printing

    @Property(QObject, notify=changed)
    def scanner(self): return self._scanner

    def _ensure_printing(self):
        if self._printing is None:
            from print_model import PrintModel
            self._printing = PrintModel(self, self._files_home)
            self.changed.emit()
        return self._printing

    @Slot()
    def printNote(self):
        if self._app == "sklo-notes" and self._selected and not self.noteBusy and not self.stopped:
            self._ensure_printing().beginNote(self._text)

    @Slot(str, object)
    def _print_file(self, folder, row):
        if self._app in ("sklo-files", "sklo-viewer") and self._files and not self.stopped:
            self._ensure_printing().begin_file(self._files.store, folder, row)

    @Slot(object)
    def _print_scan(self, paths):
        if self._app == "sklo-scanner" and not self.stopped:
            self._ensure_printing().begin_scan(paths)

    @Property(QObject, notify=changed)
    def games(self):
        return self._games

    @Property(QObject, notify=changed)
    def files(self):
        return self._files

    @Property(QObject, notify=changed)
    def terminal(self):
        return self._terminal

    @Property(QObject, notify=changed)
    def vault(self):
        return self._vault

    @Property(bool, notify=changed)
    def vaultSectionActive(self):
        return self._vault_section_active

    def vault_active(self):
        return self._vault_section_active

    def _activate_vault(self):
        # Лише з open("sklo-vault"): сховище живе рівно стільки, скільки програма.
        if self.stopped or self._app or self._storage_locked or not self._vault_can_open():
            return False
        if self._vault_section_active:
            return True
        if self._vault is None:
            from vault_model import VaultModel
            self._vault = VaultModel(self, home=self._vault_home, screen_on=self._vault_screen_on, auth=self._vault_auth,screen_generation=self._vault_screen_generation)
        self._vault_section_active = True
        self._vault.activate()
        return True

    def _deactivate_vault(self):
        if not self._vault_section_active:
            return
        self._vault.deactivate()
        self._vault_section_active = False

    @Slot(result=bool)
    def prepareClose(self):
        if self._printing is not None and self._printing.active and not self._printing.dismiss():
            self.closeReady.emit(False)
            return False
        if self._app in GAME_APPS and self._games is not None:
            return self._games.prepare_close()
        if self._app == "sklo-scanner":
            return self._scanner.prepare_close()
        if self._app == "sklo-vault":
            return True
        if self._app in ("sklo-files", "sklo-viewer"):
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
        if self._app in GAME_APPS and self._games is not None:
            self._games.cancel_close()
            return
        if self._app == "sklo-scanner" and self._scanner is not None:
            self._scanner.returnToScan()
            return
        if self._app == "sklo-terminal" and self._terminal is not None:
            self._terminal.cancel()
            return
        self._closing = False
        if self._dirty:
            self._autosave.start()
        self.changed.emit()

    @Slot()
    def close(self):
        if self._printing is not None and self._printing.active:
            self._printing.dismiss()
        if self._app == "sklo-scanner":
            self._scanner.deactivate()
        if self._games is not None:
            self._games.close()
            self._games.deleteLater()
            self._games = None
        if self._app=="sklo-calendar" and self._calendar._caldav is not None:
            self._calendar._caldav.setActive(False)
        if self._app=="sklo-reminders":self._reminders.set_active(False)
        if self._app in ("sklo-files", "sklo-viewer") and self._files is not None:
            self._files.deactivate()
        self._viewer_from_files = False
        if self._app == "sklo-converter":
            self._converter.deactivate()
        self._deactivate_vault()
        if self._app == "sklo-terminal" and self._terminal is not None:
            self._terminal.deactivate()
        self._autosave.stop()
        self._app = ""
        self._selected, self._text, self._query, self._notes = "", "", "", []
        self._trash_rows=[]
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

    @Property(bool, notify=noteStateChanged)
    def noteSaved(self):
        """Вибрана нотатка збігається із записаною на диск."""
        return bool(self._selected) and not self._dirty and not (self._note_job and self._note_job[0] == "save")

    @Property(int, notify=changed)
    def trashCount(self):
        return self._trash_count

    def _listing(self, query):
        rows, warning = self.notes.listing(query)
        return rows, warning, self.notes.trash_count()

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
        self.noteStateChanged.emit()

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

    @Property("QVariantList",notify=changed)
    def trashRows(self):return self._trash_rows

    @Slot()
    def listTrash(self):
        if self._app!="sklo-notes" or self.noteBusy or self.stopped:return
        self._trash_rows=[]
        self._trash_confirmed={}
        self._trash_revision+=1
        self._request_note("trash-list")

    @Slot(str)
    def restoreTrash(self,ident):
        if any(r["id"]==ident for r in self._trash_rows):self._request_note("restore",ident)

    @Slot(str)
    def deleteTrash(self,ident):
        if any(r["id"]==ident for r in self._trash_rows):self._request_note("delete-trash",ident)

    @Property(int,notify=changed)
    def trashRevision(self):return self._trash_revision

    @Slot(int)
    def clearTrash(self,revision):
        if revision==self._trash_revision:
            self._request_note("clear",dict(self._trash_confirmed))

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
        save_before_action = (action in ("select", "new","trash-list","restore","delete-trash","clear") or
                              (action == "trash" and args[0] != self._selected) or
                              (self._closing and not action))
        if self._dirty and (save_before_action or (self._save_requested and not action)):
            self._autosave.stop()
            self._save_requested = False
            self._submit_note("save", self.notes.save, self._selected, self._text)
        elif action in ("trash", "clear","restore","delete-trash","trash-list"):
            if action=="trash-list":
                self._submit_note(action,self._trash_listing)
            else:
                job,operation={
                    "trash":(self.notes.trash,"перемістити нотатку до кошика"),
                    "clear":(self.notes.clear_trash,"очистити кошик"),
                    "restore":(self.notes.restore_trash,"відновити нотатку"),
                    "delete-trash":(self.notes.delete_trash,"видалити нотатку назавжди")}[action]
                self._submit_note(action,partial(self._change_trash,job,operation),*args)
        elif action:
            job = self.notes.load if action in ("select", "copy") else self.notes.create
            self._submit_note(action, job, *args)
        elif self._closing:
            self._closing = False
            self.closeReady.emit(True)
        elif self._list_requested:
            self._list_requested = False
            self._submit_note("list", self._listing, self._query)

    def _trash_listing(self):
        rows=self.notes.trash_listing()
        return rows,self.notes._purge_warning,dict(self.notes._trash_snapshot)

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
                    if self._note_request and self._note_request[0] in ("select", "new", "trash","trash-list","restore","delete-trash","clear"):
                        self._note_request = None
                    if self._closing and self._note_request is None:
                        self._closing = False
                        self.closeReady.emit(False)
                if action=="trash-list":self._trash_rows=[]
                self.failure(error)
        else:
            if action == "list":
                self._notes, self._notes_warning, self._trash_count = result
            elif action!="trash-list":
                self._error = (result or "") if action in ("trash","restore","delete-trash","clear") else ""
            if action == "save":
                self._saved_text = args[1]
            elif action=="trash-list":
                self._trash_rows,self._notes_warning,self._trash_confirmed=result
                self._trash_revision+=1
            elif action in ("restore","delete-trash","clear"):
                self._trash_rows=[]
                self._trash_confirmed={}
                self._trash_revision+=1
                if not self._closing:self._note_request=("trash-list",())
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
            if action in ("save", "new", "trash","restore") and not self._closing:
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

    @Property(str, notify=changed)
    def preview(self):
        if self._result or not self._expression:
            return ""
        return self.calc.preview(self._expression)

    @Slot(result=bool)
    def copyResult(self):
        value = self._result or self.preview or self._expression
        if value:
            QGuiApplication.clipboard().setText(value)
        return bool(value)

    @Slot()
    def clearHistory(self):
        self.calc.history = []
        self.changed.emit()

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
            self._timer_total = seconds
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

    @Property(int, notify=clockChanged)
    def timerTotal(self):
        return max(self._timer_total, self.remaining)

    @Slot()
    def timerAddMinute(self):
        if self.countdown.tick():
            self._clock_alert("sklo-timer", "Час вичерпано")
        else:
            self._timer_total += math.ceil(self.countdown.extend(60))
        self._arm_countdown()
        self.clockChanged.emit()
        self.changed.emit()

    @Slot(result=str)
    def timerFinish(self):
        """Місцевий час завершення запущеного таймера, ГГ:ХХ."""
        zone = self._calendar.zone()
        if self.countdown.deadline is None or zone is None:
            return ""
        return datetime.fromtimestamp(self._calendar.wall() + self.countdown.remaining(), zone).strftime("%H:%M")

    @Slot(result="QVariantMap")
    def nextAlarm(self):
        """Найближчий увімкнений будильник (з відкладенням) і час до нього."""
        zone = self.scheduler.zone() if self.scheduler else None
        if zone is None:
            return {}
        now = self.scheduler.wall()
        stamps = [stamp for stamp in (next_alarm(row, now, zone) for row in self.scheduler.rows) if stamp is not None]
        if not stamps:
            return {}
        stamp = min(stamps)
        total = max(1, math.ceil((stamp - now) / 60))
        days, hours, minutes = total // 1440, total // 60 % 24, total % 60
        parts = [f"{value} {unit}" for value, unit in ((days, "дн"), (hours, "год"), (minutes, "хв")) if value]
        return dict(time=datetime.fromtimestamp(stamp, zone).strftime("%H:%M"), text="через " + " ".join(parts))

    @Property("QVariantList", notify=alarmsChanged)
    def alarms(self):
        return self.scheduler.rows if self.scheduler else []

    @Property(bool, notify=alarmsChanged)
    def wakeAvailable(self):
        return self._wake_available

    @Property(str, notify=alarmsChanged)
    def wakeError(self):
        return self._wake_error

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

    def _ring_records(self):
        result=[]
        for row,_ in self._ring.queue:
            if (row["occurrence"]==self._dismiss_pending or
                    self._snooze_pending and self._snooze_pending[0]==row["occurrence"]):
                continue
            result.append(dict(row={k:v for k,v in row.items()
                                   if k not in ("occurrence","utc","started_utc","ring_time","boot_id","started_boottime_ns")},
                               occurrence=row["occurrence"],utc=row["utc"],
                               started_utc=row["started_utc"],ring_time=row["ring_time"],
                               boot_id=row.get("boot_id"),started_boottime_ns=row.get("started_boottime_ns",0)))
        return result

    def _restore_rings(self):
        now=self._ring.clock()
        for item in self._alarm_saved_rings:
            row=dict(item["row"],**{k:v for k,v in item.items() if k!="row"})
            age=now-item.get("started_boottime_ns",0)/1e9
            if (self._ring_boot_id is not None and item.get("boot_id")==self._ring_boot_id
                    and "started_boottime_ns" in item and 0<=age<RING_SECONDS):
                self._ring.add([row],started=self._ring.clock()-age)
            else:
                self._missed_pending.append(row)
        if self.ringing:self._start_ring()
        self._retry_alarm_write()

    def _alarm_session_snapshot(self):
        rings=self._ring_records()
        delivered=self.scheduler.delivered[:]
        # Pin IDs of still-active rings even if the bounded ledger rotates.
        pinned={r["occurrence"] for r,_ in self._ring.queue}
        room=max(0,4096-len(pinned))
        history=[key for key in delivered if key not in pinned]
        delivered=(history[-room:] if room else [])+sorted(pinned)
        self.scheduler.delivered=delivered[:]
        return rings,delivered

    def _write_alarms(self, rows, *, replace=False, reset_form=False):
        rings,delivered=self._alarm_session_snapshot()
        future = self._alarm_worker.submit(self.store.save, rows, rings=rings, delivered=delivered)
        self._alarm_job = future, rows, replace, reset_form, rings, delivered
        future.add_done_callback(self._alarm_done.emit)
        self.alarmSavingChanged.emit()

    def _retry_alarm_write(self):
        if (not self.stopped and self.scheduler and not self.alarmSaving
                and (self.scheduler.rows!=self._alarm_saved or self._ring_records()!=self._alarm_saved_rings
                     or self.scheduler.delivered!=self._alarm_saved_delivered)
                and self.scheduler.monotonic() >= self._alarm_retry_at):
            self._write_alarms(self.scheduler.rows)

    def _announce_rings(self,rings):
        keys={r["occurrence"] for r in rings}
        announced=[row for key,row in self._ring_announcements.items() if key in keys]
        for row in announced:self._ring_announcements.pop(row["occurrence"],None)
        current=self._ring.current
        if current and current["occurrence"] in keys and self._playing_occurrence!=current["occurrence"]:
            self._start_ring()
        if announced:
            self._clock_alert("sklo-alarm",", ".join(f"{r['hour']:02d}:{r['minute']:02d}" for r in announced))

    def _announce_missed(self,rings):
        keys={r["occurrence"] for r in rings}
        for row in list(self._missed_pending):
            if row["occurrence"] in keys:continue
            self._missed_pending.remove(row)
            body="Пропущений будильник "+row.get("ring_time","")
            sent=bool(self.notify and self.notify("Будильник",body))
            self._clock_alerts["sklo-alarm"]=body+("" if sent else " · сервер сповіщень недоступний")
        self.changed.emit()

    def _merge_alarm_edit(self,rows,pending):
        current={row["id"]:row for row in self.scheduler.rows}
        merged=[]
        for row in rows:
            old=current.get(row["id"])
            if old and all(row[k]==old[k] for k in ("hour","minute","days")):
                row=dict(row,last=old["last"])
                if (pending is None or pending[2]!=row["id"]) and row["enabled"]:
                    for key in ("snooze_until","snooze_count"):
                        if key in old:row[key]=old[key]
                        else:row.pop(key,None)
            merged.append(row)
        return merged

    @Slot(object)
    def _complete_alarm_write(self, future):
        if self.stopped:
            return
        if self._alarm_job is None or self._alarm_job[0] is not future:return
        _, rows, replace, reset_form, rings, delivered = self._alarm_job
        self._alarm_job = None
        pending=self._snooze_pending if not self._snooze_committed else None
        ring_keys={r['occurrence'] for r in rings}
        clearing=self._dismiss_pending if self._dismiss_pending in delivered and self._dismiss_pending not in ring_keys else None
        try:
            future.result()
        except (OSError, ValueError) as error:
            if clearing:
                self._dismiss_pending=None
                self._ring_action_error="Не вдалося зберегти вимкнення; повторіть"
            if pending is not None:
                self._snooze_pending=None
                self._ring_action_error="Не вдалося зберегти відкладення; повторіть або вимкніть"
            if replace:
                self._alarm_edit_error = (str(error) if isinstance(error, ProgramError)
                                          else "Не вдалося зберегти зміни будильника")
            else:
                self.alarm_error = "Не вдалося зберегти стан будильника"
                self._alarm_retry_at = self.scheduler.monotonic() + self._alarm_delay
                self._alarm_delay = min(60, self._alarm_delay * 2)
            # Alarm is more important than a failed disk write. Ring once
            # in this process, report persistence failure and retry.
            self._announce_rings(rings)
        else:
            self._alarm_saved = rows
            self._alarm_saved_rings=rings
            self._alarm_saved_delivered=delivered
            self._announce_rings(rings)
            self._announce_missed(rings)
            if clearing:
                self._dismiss_pending=None
                if self.ringing and self._ring.current["occurrence"]==clearing:self._dismiss_ring()
            if pending is not None:self._snooze_committed=True
            self._alarm_retry_at, self._alarm_delay = 0.0, 1
            self.alarm_error = ""
            if replace:
                # Preserve an occurrence detected while the edit was in flight.
                self.scheduler.replace(self._merge_alarm_edit(rows,pending))
                self.alarmsChanged.emit()
                if reset_form:
                    self.alarmFormSaved.emit()
            elif self.scheduler.rows == rows:
                self.scheduler.sync_wake()
            self._wake_changed()
            if pending is not None and self._wake is None:self._complete_snooze(False)
        self.alarmSavingChanged.emit()
        self.ringingChanged.emit()
        self.changed.emit()
        self._retry_alarm_write()

    @Slot(str, int, int, "QVariantList", result=bool)
    @Slot(str, int, int, "QVariantList", str, str, int, int, result=bool)
    def alarmSave(self, ident, hour, minute, days, title=None, melody=None, snooze_minutes=None, alarm_volume=None):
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
        if title is not None:
            row.update(title=title.strip(),melody=melody,snooze_minutes=snooze_minutes,alarm_volume=alarm_volume)
        elif existing:
            row.update({k:v for k,v in existing.items() if k in ("title","melody","snooze_minutes","alarm_volume")})
        if existing and all(row[k]==existing[k] for k in ("hour","minute","days")):
            row.update({k:v for k,v in existing.items() if k in ("snooze_until","snooze_count")})
        return self.save_alarms([r for r in rows if r["id"] != ident] + [row], reset_form=True)

    @Slot(str)
    def alarmToggle(self, ident):
        if self.scheduler and any(r["id"] == ident for r in self.scheduler.rows):
            self.save_alarms([dict(r, enabled=not r["enabled"], **({"snooze_until":0,"snooze_count":0} if r.get("snooze_until") or r.get("snooze_count") else {})) if r["id"] == ident else r for r in self.scheduler.rows])

    @Slot(str)
    def alarmDelete(self, ident):
        if self.scheduler:
            self.save_alarms([r for r in self.scheduler.rows if r["id"] != ident])

    @Property(bool,notify=ringingChanged)
    def ringing(self):return self._ring.current is not None

    @Property("QVariantMap",notify=ringingChanged)
    def ringingAlarm(self):return self._ring.current or {}

    @Property(bool,notify=ringingChanged)
    def ringMuted(self):return self._ring.muted

    @Property(str,notify=ringingChanged)
    def ringAudioError(self):return (self._ring_action_error or self._alarm_player.error) if self.ringing else ""

    @Property(str,notify=ringingChanged)
    def alarmPreviewError(self):return self._alarm_player.error if not self.ringing else ""

    @Property(bool,notify=ringingChanged)
    def snoozePending(self):return self._snooze_pending is not None

    @Property(bool,notify=ringingChanged)
    def dismissPending(self):return self._dismiss_pending is not None

    @Property("QVariantList",constant=True)
    def alarmMelodies(self):return melody_choices()

    @Slot(str,int)
    def previewAlarm(self,melody,volume):
        if self.ringing or not self.sound_enabled or not 20<=volume<=100:return
        self._alarm_player.begin(melody,volume,preview=True)
        self._alarm_audio_timer.start()
        self.ringingChanged.emit()

    @Slot()
    def stopAlarmPreview(self):
        if not self.ringing:
            self._alarm_player.stop()
            self._alarm_player.error=""
            if self._alarm_player.child is None:self._alarm_audio_timer.stop()
            self.ringingChanged.emit()

    def _release_alarm_keys(self):
        if self._alarm_key_fd is not None:
            os.close(self._alarm_key_fd)
            self._alarm_key_fd=None

    def _start_ring(self):
        self._alarm_player.stop()
        self._ring_action_error=""
        row=self._ring.current
        self._playing_occurrence=row['occurrence'] if row else None
        if row is None:
            self._release_alarm_keys()
            if self._alarm_player.child is None:self._alarm_audio_timer.stop()
        else:
            self._sound_retry.stop()
            self._stop_sound()
            if self._capture_alarm_keys and self._alarm_key_fd is None:
                try:
                    fd=key_fd(create=True)
                    try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                    except OSError:os.close(fd);raise
                    self._alarm_key_fd=fd
                    self._alarm_key_cursor=time.clock_gettime_ns(time.CLOCK_BOOTTIME)
                except OSError:
                    self._ring_action_error="Кнопки гучності недоступні для вимкнення сигналу"
                    print("Будильник: не вдалося перехопити кнопки гучності",file=sys.stderr)
            if self.sound_enabled:
                self._alarm_player.begin(row.get("melody",DEFAULT_MELODY),row.get("alarm_volume",80),started=self._ring.started)
                if self._ring.muted:self._alarm_player.silence()
            self._alarm_audio_timer.start()
        self.ringingChanged.emit()

    def _dismiss_ring(self):
        self._ring.dismiss()
        self._start_ring()

    @Slot()
    def dismissAlarm(self):
        if self.ringing and not self.snoozePending and not self.dismissPending:
            self._dismiss_pending=self._ring.current['occurrence']
            self.silenceAlarm()
            self._alarm_retry_at=0
            self._retry_alarm_write()
            self.ringingChanged.emit()

    @Slot()
    def silenceAlarm(self):
        if self.ringing and not self._ring.muted:
            self._ring.muted=True
            self._alarm_player.silence()
            self.ringingChanged.emit()

    @Slot()
    def snoozeAlarm(self):
        current=self._ring.current
        if not current or not self.scheduler or self.alarmSaving or self.snoozePending or self.dismissPending:return
        row=next((r for r in self.scheduler.rows if r["id"]==current["id"] and r["enabled"]),None)
        if row is None:
            self.dismissAlarm()
            return
        until=math.ceil(self.scheduler.wall()+60*current.get("snooze_minutes",9))
        count=min(999,current.get("snooze_count",0)+1)
        rows=[dict(r,snooze_until=until,snooze_count=count) if r["id"]==row["id"] else r for r in self.scheduler.rows]
        self._snooze_pending=(current['occurrence'],until,row['id'])
        self._snooze_committed=False
        if self.save_alarms(rows):
            self._ring_action_error=""
            self.silenceAlarm()
            self.ringingChanged.emit()
        else:self._snooze_pending=None

    def _complete_snooze(self,verified):
        if not self._snooze_committed or self._snooze_pending is None:return
        occurrence,stamp,ident=self._snooze_pending
        self._snooze_pending=None
        self._snooze_committed=False
        if self.ringing and self._ring.current["occurrence"]==occurrence:self._dismiss_ring()
        zone=self.scheduler.zone()
        body="Відкладено до "+datetime.fromtimestamp(stamp,zone or timezone.utc).strftime("%H:%M")+(" UTC" if zone is None else "")
        body+=" · RTC підтверджено" if verified else " · пробудження RTC не підтверджено"
        self._clock_alerts["sklo-alarm"]=body
        if self.notify:self.notify("Будильник",body)
        self.changed.emit()
        self.ringingChanged.emit()

    def _alarm_audio_tick(self):
        previous=self._ring.current
        missed=self._ring.expire()
        if missed:
            for row in missed:
                self._ring_announcements.pop(row["occurrence"],None)
                if self._snooze_pending and self._snooze_pending[0]==row["occurrence"]:continue
                if row["occurrence"]==self._dismiss_pending:continue
                self._missed_pending.append(row)
            if previous is not self._ring.current:self._start_ring()
            self._retry_alarm_write()
            self.changed.emit()
        if self.ringing and self._alarm_key_fd is not None:
            self._alarm_key_cursor,batch=read_keys(self._alarm_key_cursor,time.clock_gettime_ns(time.CLOCK_BOOTTIME))
            if batch:self.silenceAlarm()
        old_error=self._alarm_player.error
        self._alarm_player.tick()
        if old_error!=self._alarm_player.error:self.ringingChanged.emit()
        if not self.ringing and not self._alarm_player.mode and self._alarm_player.child is None:self._alarm_audio_timer.stop()

    @Property(str, notify=changed)
    def timerAlert(self):
        return self._clock_alerts["sklo-timer"]

    @Property(str, notify=changed)
    def alarmAlert(self):
        return self._clock_alerts["sklo-alarm"]

    def _clock_alert(self, app_id, body):
        summary = {"sklo-timer": "Таймер", "sklo-alarm": "Будильник"}[app_id]
        sent = bool(self.notify and self.notify(summary, body))
        self._present_alert(app_id, summary, body, sent)

    def _present_alert(self, app_id, summary, body, sent):
        self._clock_alerts[app_id] = summary + ": " + body + ("" if sent else " · сервер сповіщень недоступний")
        if self.sound_enabled and not self.ringing and self.sound.state() == QProcess.ProcessState.NotRunning:
            self._sound_retry.stop()
            self._sound_command = None
            # Existing optional system utility/sound only. No shell, no installation.
            player = shutil.which("paplay") or shutil.which("pw-play") or shutil.which("aplay")
            paths = ("/usr/share/sounds/freedesktop/stereo/alarm-clock-elapsed.oga",
                     "/usr/share/sounds/freedesktop/stereo/complete.oga",
                     "/usr/share/sounds/alsa/Front_Center.wav")
            if player:
                sound = next((p for p in paths if Path(p).is_file() and (Path(player).name != "aplay" or p.endswith(".wav"))), None)
                if sound:
                    self._sound_command=(player,sound)
                    self._sound_attempts=0
                    self._play_sound()
        self.changed.emit()

    def _play_sound(self):
        if self.stopped or self._sound_command is None or self.sound.state()!=QProcess.ProcessState.NotRunning:return
        self._sound_attempts+=1
        self.sound_limit.start(5000)
        self.sound.start(self._sound_command[0],[self._sound_command[1]])

    def _stop_sound(self):
        self._sound_command=None
        self.sound.kill()

    def _sound_finished(self,code,status):
        self.sound_limit.stop()
        if (code != 0 or status == QProcess.ExitStatus.CrashExit) and self._sound_command and self._sound_attempts<3 and not self.stopped:
            self._sound_retry.start(1500)
        else:self._sound_command=None

    def _sound_error(self,error):
        if error==QProcess.ProcessError.FailedToStart:
            self._sound_finished(1,None)

    @Slot()
    def tick(self):
        if self._games is not None:
            self._games.refresh_screen()
        finished = self.countdown.tick()
        if finished:
            self._clock_alert("sklo-timer", "Час вичерпано")
        if self.scheduler:
            due = self.scheduler.tick()
            if due:
                self._wake_dirty = True
                self.alarmsChanged.emit()
                now=self.scheduler.wall()
                for r in due:
                    stamp=self.scheduler.fired[r["id"]]
                    started=self._ring.clock()
                    row=dict(r,utc=stamp,occurrence=occurrence_id("a",r["id"],stamp),
                             started_utc=now,ring_time=datetime.fromtimestamp(stamp,self.scheduler.zone()).strftime("%H:%M"),
                             boot_id=self._ring_boot_id,started_boottime_ns=round(started*1e9))
                    if not any(old["occurrence"]==row["occurrence"] for old,_ in self._ring.queue):
                        self._ring.add([row],started=started)
                        self._ring_announcements[row["occurrence"]]=row
            self._retry_alarm_write()
            # Each occurrence has its own queue-add BOOTTIME. A long-running
            # first alarm must not prematurely announce a newly queued one.
            now=self._ring.clock()
            timed_out={row["occurrence"] for row,started in self._ring.queue
                       if row["occurrence"] in self._ring_announcements and now-started>=2}
            rings=[r for r in self._ring_records() if r["occurrence"] in timed_out]
            if rings:
                self.alarm_error="Не підтверджено запис активного дзвінка"
                self._announce_rings(rings)
        self._calendar.tick()
        self._reminders.tick()
        self._sync_wake()
        available = self.alarmsAvailable
        if available != self._zone_available:
            self._zone_available = available
            self.alarmsChanged.emit()
        # Home and the status strip also show a running countdown.
        if self._app in CLOCK_IDS or finished or self.countdown.deadline is not None:
            self.clockChanged.emit()
        if self._hub is not None:
            self._hub.tick()

    def _save_after_failed_trash(self, trash, ident, text):
        try:
            trash.result()
        except (OSError, ValueError):
            self.notes.save(ident, text)

    def _finish_alarm_shutdown(self):
        # The same serial writer owns the final durable snapshot. Do not
        # announce a new signal while the process is terminating.
        if self._alarm_job is not None:
            future,rows,replace,_,rings,delivered=self._alarm_job
            try:
                future.result()
            except (OSError,ValueError):
                if self._snooze_pending and not self._snooze_committed:
                    self._snooze_pending=None
                print("Будильники: не вдалося завершити запис",file=sys.stderr)
            else:
                self._alarm_saved=rows
                self._alarm_saved_rings=rings
                self._alarm_saved_delivered=delivered
                if replace:
                    self.scheduler.rows=self._merge_alarm_edit(rows,self._snooze_pending)
            self._alarm_job=None
        rings,delivered=self._alarm_session_snapshot()
        if (self.scheduler.rows!=self._alarm_saved or rings!=self._alarm_saved_rings
                or delivered!=self._alarm_saved_delivered):
            try:
                self._alarm_worker.submit(self.store.save,self.scheduler.rows,
                                          rings=rings,delivered=delivered).result()
            except (OSError,ValueError):
                print("Будильники: стан дзвінка не підтверджено перед завершенням",file=sys.stderr)

    @Slot()
    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        if self._news is not None:
            self._news.stop()
        if self._printing is not None:
            self._printing.stop()
        if self._scanner is not None:
            self._scanner.stop()
        if self._games is not None:
            self._games.close()
            self._games.deleteLater()
            self._games = None
        self._alarm_audio_timer.stop()
        self._alarm_player.stop()
        self._release_alarm_keys()
        if self._vault is not None:
            self._deactivate_vault()
            self._vault.stop()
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
        self._calendar.stop()
        self._reminders.stop()
        if self._wake_worker is not None:
            self._wake_worker.shutdown(wait=False,cancel_futures=True)
        if self.scheduler:
            self._finish_alarm_shutdown()
        self._alarm_worker.shutdown(wait=True)
        self.sound_limit.stop()
        self._sound_retry.stop()
        self._sound_command=None
        if self.sound.state() != QProcess.ProcessState.NotRunning:
            self.sound.kill()
            self.sound.waitForFinished(200)
