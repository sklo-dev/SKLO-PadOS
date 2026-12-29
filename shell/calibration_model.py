# SPDX-License-Identifier: GPL-2.0-or-later
"""Qt adapter: one worker, bounded polling, lifetime independent of settings page."""
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, Qt
from battery_calibration import Calibration, Store
from power_model import MODES, PowerModel


class CalibrationModel(QObject):
    changed = Signal()
    _done = Signal(object)

    def __init__(self, parent=None, *, engine=None):
        super().__init__(parent)
        self._owns_power = engine is None
        self.engine = Calibration(Store(Path.home()), PowerModel()) if engine is None else engine
        self._data = self.engine.snapshot()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="battery-calibration")
        self._future = None
        self._action = None
        self._pending_mode = None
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
        return self._data["locked"] or self._action not in (None, "poll") or self._pending_mode is not None

    def visible(self, visible):
        self._visible = visible
        if visible:
            self.poll()
        self._schedule()

    def _schedule(self):
        if not self._closed and (self._visible or self._data["locked"]):
            # Restarting an active timer would postpone the next poll on every navigation.
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _submit(self, action, *args):
        if self._closed or self.busy:
            return
        self._action = action
        self._future = self._executor.submit(self.engine.run, action, *args)
        self._future.add_done_callback(self._done.emit)
        self.changed.emit()

    @Slot()
    def poll(self):
        self._submit("poll")

    @Slot(str)
    def command(self, action):
        if self._visible and action in ("start", "resume", "rest_confirm", "cancel"):
            self._submit(action)

    def set_charge_mode(self, mode):
        if self._closed or self.locked or mode not in MODES:
            return
        if self.busy:
            self._pending_mode = mode
            self.changed.emit()
        else:
            self._submit("mode", mode)

    @Slot(object)
    def _finish(self, future):
        if self._closed:
            return
        self._future = None
        self._action = None
        try:
            self._data = future.result()
        except Exception:
            self._data = dict(self._data, error="Не вдалося перевірити батарею", locked=True)
        mode, self._pending_mode = self._pending_mode, None
        if mode is not None and not self._data["locked"]:
            self._submit("mode", mode)
            return
        self.changed.emit()
        self._schedule()

    @Slot()
    def stop(self):
        if self._closed:
            return
        self._closed = True
        self._timer.stop()
        # Persisted intent permits recovery after process/power loss. Do not
        # cancel an active calibration merely because the shell is closing.
        if self._owns_power:
            self.engine.power.stop()
        self._executor.shutdown(wait=False, cancel_futures=True)
        if self._future is not None:
            wait([self._future], timeout=1.5)
