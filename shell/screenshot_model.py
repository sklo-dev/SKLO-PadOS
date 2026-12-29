# SPDX-License-Identifier: GPL-2.0-or-later
"""One capture worker; Qt and clipboard interactions remain on the GUI thread."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import shutil
import sys
import subprocess
from PySide6.QtCore import QObject, Property, QProcess, QTimer, QUrl, Signal, Slot, Qt

from screenshot_backend import CaptureError, CaptureGate, SHUTTER, boot_us, capture, read_request


class ScreenshotModel(QObject):
    changed = Signal()
    _done = Signal(object)

    def __init__(self, parent=None, *, home=None, notify=None, audible=lambda: False,
                 take=capture, event=read_request, allowed=lambda: True):
        super().__init__(parent)
        self.home = Path.home() if home is None else Path(home)
        self.notify = notify
        self.audible = audible
        self.allowed = allowed
        self.take = take
        self._read_request = event  # not `self.event`: that would override QObject.event()
        self.gate = CaptureGate()
        self.seen = boot_us()
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="screenshot")
        self.job = None
        self.closed = False
        self._flash = False
        self._path = ""
        self._error = ""
        self._done.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self.delay = self._timer(160, self._start)
        self.flash_timer = self._timer(150, self._end_flash)
        self.thumb_timer = self._timer(5000, self.dismiss)
        self.events = self._timer(150, self._poll, single=False)
        self.sound = QProcess(self)
        self.sound.setStandardOutputFile(QProcess.nullDevice())
        self.sound.setStandardErrorFile(QProcess.nullDevice())
        self.sound_timer = self._timer(2000, self.sound.kill)
        self.sound.finished.connect(lambda *_: self.sound_timer.stop())
        self.sound.errorOccurred.connect(lambda *_: self.sound_timer.stop())
        self.events.start()

    def _timer(self, interval, callback, *, single=True):
        timer = QTimer(self)
        timer.setSingleShot(single)
        timer.setInterval(interval)
        if single:
            timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.timeout.connect(callback)
        return timer

    @Property(bool, notify=changed)
    def flash(self):
        return self._flash

    @Property(bool, notify=changed)
    def thumbnailVisible(self):
        return not self._flash and bool(self._path or self._error)

    @Property(QUrl, notify=changed)
    def thumbnail(self):
        return QUrl.fromLocalFile(self._path) if self._path else QUrl()

    @Property(str, notify=changed)
    def filePath(self):
        return self._path

    @Property(str, notify=changed)
    def error(self):
        return self._error

    @Property(bool, notify=changed)
    def busy(self):
        return self.delay.isActive() or self.job is not None

    @Slot()
    def request(self):
        if self.closed or self.busy or not self.allowed() or not self.gate.allow():
            return
        self.flash_timer.stop()
        self.thumb_timer.stop()
        self._flash = False
        self._path = self._error = ""
        # Allow both the ordinary Loader and the layer-shell modal to unmap,
        # and remove the previous thumbnail before the compositor capture.
        self.delay.start()
        self.changed.emit()

    def _poll(self):
        seq = self._read_request()
        if seq is None or seq <= self.seen:
            return
        now = boot_us()
        if seq > now:
            return
        self.seen = seq
        if now - seq <= 2_000_000:
            self.request()

    def _deliver(self, future):
        try:
            self._done.emit(future)
        except RuntimeError:
            pass

    def _start(self):
        if self.closed or not self.allowed():
            self.changed.emit()
            return
        self.job = self.worker.submit(self.take, self.home)
        self.job.add_done_callback(self._deliver)
        self.changed.emit()

    @Slot(object)
    def _finish(self, future):
        if self.closed or self.job is not future:
            return
        self.job = None
        try:
            self._path = str(future.result())
        except (CaptureError, OSError, subprocess.SubprocessError, ValueError) as error:
            self._report(str(error) if isinstance(error, CaptureError) else "Не вдалося зберегти знімок")
        except Exception:
            self._report("Не вдалося зберегти знімок")
        else:
            self._flash = True
            self.flash_timer.start()
            self._play()
        self.changed.emit()

    def _report(self, message):
        print("Знімок екрана: " + message, file=sys.stderr)
        try:
            delivered = self.notify is not None and self.notify("Знімок екрана", message)
        except Exception:
            delivered = False
        if not delivered:
            self._error = message
            self.thumb_timer.start()

    @Slot()
    def openFailed(self):
        self._report("Не вдалося відкрити знімок у «Перегляді»")
        self.changed.emit()

    def _play(self):
        if (os.environ.get("SKLO_SCREENSHOT_SOUND") == "0" or not self.audible()
                or not Path(SHUTTER).is_file()
                or self.sound.state() != QProcess.ProcessState.NotRunning):
            return
        player = shutil.which("paplay") or shutil.which("pw-play")
        if player:
            self.sound_timer.start()
            self.sound.start(player, [SHUTTER])

    def _end_flash(self):
        self._flash = False
        self.thumb_timer.start()
        self.changed.emit()

    @Slot()
    def dismiss(self):
        self.thumb_timer.stop()
        self._path = self._error = ""
        self.changed.emit()

    @Slot()
    def stop(self):
        if self.closed:
            return
        self.closed = True
        for timer in (self.delay, self.flash_timer, self.thumb_timer, self.events, self.sound_timer):
            timer.stop()
        if self.sound.state() != QProcess.ProcessState.NotRunning:
            self.sound.kill()
            self.sound.waitForFinished(200)
        self.worker.shutdown(wait=False, cancel_futures=True)
