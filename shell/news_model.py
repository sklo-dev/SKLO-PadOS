# SPDX-License-Identifier: GPL-2.0-or-later
"""Home card of the separately installed SKLO News program. No network code in the shell.

The program's own helper prints one JSON line. It runs only while Home is visible and the
screen is on, at most every two minutes, with a deadline and a size limit."""
import json
import os
from pathlib import Path
import stat
import sys
import time

from PySide6.QtCore import QObject, Property, QProcess, QTimer, Signal, Slot

HELPER = Path("/opt/sklo-news-pad/app/widget.py")
EVERY = 120
DEADLINE = 15000
LIMIT = 8192
PHASES = {"idle", "working", "held", "scheduled", "published"}


def installed(path):
    """A regular root-owned file nobody else can change."""
    try:
        info = os.lstat(path)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022


def parse(raw):
    """Untrusted text from another program → plain bounded values, or None."""
    if not 0 < len(raw) <= LIMIT:
        return None
    try:
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or data["v"] != 1:
            return None
        if "error" in data:
            return dict(error=str(data["error"])[:160])
        rows = [dict(name=str(c["name"])[:40], phase=c["phase"], detail=str(c["detail"])[:90],
                     quick=int(c["quick"]), paused=c["paused"] is True) for c in data["channels"][:3]]
        if len(rows) != 3 or any(r["phase"] not in PHASES or not 0 <= r["quick"] < 1000 for r in rows):
            return None
        return dict(channels=rows, updated=str(data["updated"])[:5],
                    working=min(99, max(0, int(data["working"]))), stopped=min(99, max(0, int(data["stopped"]))))
    except (UnicodeDecodeError, ValueError, KeyError, TypeError):
        return None


class NewsSummary(QObject):
    changed = Signal()

    def __init__(self, parent=None, *, helper=None, screen_on=lambda: True, clock=time.monotonic, check=installed):
        super().__init__(parent)
        self._helper, self._screen_on, self._clock, self._check = helper, screen_on, clock, check
        self._available = helper is not None and check(helper)
        self._data, self._error = {}, ""
        self._visible, self._last, self._process = False, None, None
        self._timer = QTimer(self, interval=EVERY * 1000)
        self._timer.timeout.connect(self.refresh)
        self._deadline = QTimer(self, interval=DEADLINE, singleShot=True)
        self._deadline.timeout.connect(self._late)

    @Property(bool, notify=changed)
    def available(self):
        return self._available

    @Property("QVariantMap", notify=changed)
    def data(self):
        return self._data

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Slot(bool)
    def setVisible(self, value):
        self._visible = value
        if value and self._helper is not None:
            available = self._check(self._helper)
            if available != self._available:
                self._available = available
                self.changed.emit()
        if value and self._available:
            self._timer.start()
            self.refresh()
        else:
            self._timer.stop()

    @Slot()
    def refresh(self):
        if (not self._available or not self._visible or self._process is not None or not self._screen_on()
                or (self._last is not None and self._clock() - self._last < EVERY - 5)):
            return
        self._last = self._clock()
        process = self._process = QProcess(self)
        process.setStandardErrorFile(QProcess.nullDevice())
        process.finished.connect(lambda code, state: self._finish(process, code == 0 and state == QProcess.ExitStatus.NormalExit))
        process.errorOccurred.connect(lambda error: self._finish(process, False) if error == QProcess.ProcessError.FailedToStart else None)
        self._deadline.start()
        process.start(sys.executable, ["-B", str(self._helper)])

    def _late(self):
        if self._process is not None:
            self._process.kill()

    def _finish(self, process, ok):
        if process is not self._process:
            return
        self._deadline.stop()
        self._process = None
        value = parse(bytes(process.readAllStandardOutput())) if ok else None
        process.deleteLater()
        if value is None:
            self._error = "Стан новин недоступний"
        elif "error" in value:
            self._error = value["error"]
        else:
            self._data, self._error = value, ""   # the last known state stays visible after an error
        self.changed.emit()

    @Slot()
    def stop(self):
        self._visible = False
        self._timer.stop()
        self._deadline.stop()
        process, self._process = self._process, None
        if process is not None:
            process.kill()
            process.waitForFinished(500)
