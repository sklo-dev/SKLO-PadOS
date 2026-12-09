# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt adapter: one worker, bounded polling, lifetime independent of settings page."""
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, Qt
from battery_calibration import Calibration, Store
from power_model import PowerModel


class CalibrationModel(QObject):
    changed = Signal()
    _done = Signal(object)

    def __init__(self, parent=None, *, engine=None):
        super().__init__(parent)
        self.engine = engine or Calibration(Store(Path.home()), PowerModel())
        self._data = self.engine.snapshot()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="battery-calibration")
        self._future = None
        self._closed = False
        self._visible = False
        self._done.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._timer = QTimer(self)
        self._timer.setInterval(15000)
        self._timer.timeout.connect(self.poll)
        self.poll()

    @Property("QVariantMap", notify=changed)
    def data(self):
        return self._data

    @Property(bool, notify=changed)
    def busy(self):
        return self._future is not None

    @Property(bool, notify=changed)
    def locked(self):
        return self.busy or self._data["locked"]

    def visible(self, visible):
        self._visible = visible
        if visible:
            self.poll()
        self._schedule()

    def _schedule(self):
        if not self._closed and (self._visible or self._data["locked"]):
            self._timer.start()
        else:
            self._timer.stop()

    def _submit(self, action):
        if self._closed or self.busy:
            return
        self._future = self._executor.submit(self.engine.run, action)
        self._future.add_done_callback(self._done.emit)
        self.changed.emit()

    @Slot()
    def poll(self):
        self._submit("poll")

    @Slot(str)
    def command(self, action):
        if self._visible and action in ("start", "resume", "rest_confirm", "cancel"):
            self._submit(action)

    @Slot(object)
    def _finish(self, future):
        if self._closed:
            return
        self._future = None
        try:
            self._data = future.result()
        except Exception:
            self._data = dict(self._data, error="Не вдалося перевірити батарею", locked=True)
        self.changed.emit()
        self._schedule()

    @Slot()
    def stop(self):
        self._closed = True
        self._timer.stop()
        # Persisted intent permits recovery after process/power loss. Do not
        # cancel an active calibration merely because the shell is closing.
        self.engine.power.stop()
        self._executor.shutdown(wait=False, cancel_futures=True)
        if self._future is not None:
            wait([self._future], timeout=1.5)
