# SPDX-License-Identifier: GPL-2.0-or-later
"""Read-only summary of the built-in programs for the Home hub."""
from datetime import datetime

from PySide6.QtCore import QObject, Property, Signal, Slot, Qt

from builtin_programs import next_alarm
from reminders_store import view_rows

SHORT_MONTHS = ("січ.", "лют.", "бер.", "квіт.", "трав.", "черв.",
                "лип.", "серп.", "вер.", "жовт.", "лист.", "груд.")


def short_day(value):
    return f"{value.day} {SHORT_MONTHS[value.month - 1]}"


class HomeSummary(QObject):
    """GUI-thread snapshot; notes are read on the programs' notes worker."""
    changed = Signal()
    _notes_done = Signal(object)

    def __init__(self, programs):
        super().__init__(programs)
        self._programs = programs
        self._notes = {"noteCount": 0, "note": {}, "notesError": ""}
        self._notes_job = None
        self._notes_again = False
        self._minute = None
        self._data = {}
        self._notes_done.connect(self._finish_notes, Qt.ConnectionType.QueuedConnection)
        calendar, reminders = programs.calendar, programs.reminders
        for signal in (calendar.changed, calendar.viewChanged, calendar.eventsSaved,
                       reminders.changed, programs.alarmsChanged):
            signal.connect(self.refresh)
        self.refresh()

    @Property("QVariantMap", notify=changed)
    def data(self):
        return self._data

    def _now(self):
        calendar = self._programs.calendar
        return calendar.wall(), calendar.zone()

    def _events(self, today, zone):
        calendar = self._programs.calendar
        if not calendar.available or zone is None:
            return []
        return [dict(id=r["id"], title=r["title"], time=r["time"], minutes=r["minutes"],
                     date=r["date"], color=r.get("color") or "")
                for r in calendar._visible_events(today, 1, zone)]

    def _reminders(self, now, today, zone):
        model = self._programs.reminders
        if not model.available or zone is None:
            return []
        rows = []
        for row in view_rows(model._state, "all", False, now, zone):
            day = row["display_date"]
            if not day:
                label = "Без дати"
            else:
                if day == today.isoformat():
                    label = "Сьогодні"
                else:
                    label = short_day(datetime.fromisoformat(day))
                if row["display_time"]:
                    label += " · " + row["display_time"]
                if row["overdue"]:
                    label = "Прострочено · " + label
            rows.append(dict(id=row["id"], title=row["title"], due=label, overdue=row["overdue"]))
        return rows

    def _next_alarm(self, now, zone):
        if not self._programs.alarmsAvailable or zone is None:
            return ""
        stamps = [next_alarm(row, now, zone) for row in self._programs.alarms if row["enabled"]]
        stamps = [s for s in stamps if s is not None]
        return datetime.fromtimestamp(min(stamps), zone).strftime("%H:%M") if stamps else ""

    @Slot()
    def refresh(self):
        if self._programs.stopped:
            return
        now, zone = self._now()
        moment = datetime.fromtimestamp(now, zone)
        today = moment.date()
        reminders = self._reminders(now, today, zone)
        events = self._events(today, zone)
        data = dict(day=short_day(today), events=events[:4], eventCount=len(events),
                    calendarAvailable=self._programs.calendar.available,
                    reminders=reminders[:4], reminderCount=len(reminders),
                    remindersAvailable=self._programs.reminders.available,
                    alarmsAvailable=self._programs.alarmsAvailable,
                    nextAlarm=self._next_alarm(now, zone), **self._notes)
        if data != self._data:
            self._data = data
            self.changed.emit()

    def tick(self):
        """Day change, passed alarms and overdue reminders, once a minute."""
        minute = int(self._now()[0] // 60)
        if minute != self._minute:
            self._minute = minute
            self.refresh()

    def _read_notes(self):
        notes = self._programs.notes
        # Never create the folder just by looking at Home.
        if not notes.home.joinpath(*notes.parts).is_dir():
            return 0, {}, None
        rows = notes.list("")
        if not rows:
            return 0, {}, None
        first = rows[0]
        mtime = notes._summaries[first["id"] + ".txt"][0][0] / 1e9
        return len(rows), first, mtime

    @Slot()
    def refreshNotes(self):
        if self._programs.stopped:
            return
        if self._notes_job is not None:
            self._notes_again = True
            return
        self._notes_job = self._programs._notes_worker.submit(self._read_notes)
        self._notes_job.add_done_callback(self._emit_notes)

    def _emit_notes(self, future):
        try:
            self._notes_done.emit(future)
        except RuntimeError:
            pass  # The shell is already shutting down.

    @Slot(object)
    def _finish_notes(self, future):
        if future is not self._notes_job:
            return
        self._notes_job = None
        try:
            count, row, mtime = future.result()
        except (OSError, ValueError):
            self._notes = {"noteCount": 0, "note": {}, "notesError": "Не вдалося прочитати нотатки"}
        else:
            note = {}
            if row:
                now, zone = self._now()
                changed = datetime.fromtimestamp(mtime, zone)
                day = ("Сьогодні" if changed.date() == datetime.fromtimestamp(now, zone).date()
                       else short_day(changed))
                lines = row["preview"].strip().splitlines()
                note = dict(id=row["id"], title=row["title"],
                            preview="\n".join(lines[1:]).strip(),
                            updated=f"{day}, {changed:%H:%M}")
            self._notes = {"noteCount": count, "note": note, "notesError": ""}
        self.refresh()
        if self._notes_again:
            self._notes_again = False
            self.refreshNotes()
