# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-owned polling gate; snapshots share the serialized launch executor."""
import sys
from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot


class WindowObserver(QObject):
    result = Signal(object)
    _completed = Signal(object)
    operation_completed = Signal(object)

    def __init__(self, launcher, executor, requests, order, parent=None):
        super().__init__(parent)
        self.launcher, self.executor = launcher, executor
        self.requests, self.order = requests, order
        self.busy = False
        self.stopped = False
        self.refresh_pending = False
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.collect)
        self._completed.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        self.operation_completed.connect(self.operation_done, Qt.ConnectionType.QueuedConnection)

    def start(self):
        if not self.stopped:
            self.timer.start()
            self.collect()

    @Slot(bool)
    def show_power_menu(self, opened):
        if not self.stopped:
            self.executor.submit(self.launcher.show_power_menu, opened)

    @Slot(object)
    def operation_done(self, future):
        if self.stopped or future is not self.requests.launch_future:
            return
        self.requests.notify("", "")
        self.refresh_pending = self.busy
        self.collect()

    @Slot()
    def collect(self):
        launch = self.requests.launch_future
        if self.stopped or self.busy or (launch is not None and not launch.done()):
            return
        self.busy = True
        def observe():
            ids = self.launcher.observe(self.order)
            return ids, self.launcher.observation_interval()
        future = self.executor.submit(observe)
        future.add_done_callback(self._completed.emit)

    @Slot(object)
    def complete(self, future):
        self.busy = False
        if self.stopped or future.cancelled():
            return
        try:
            ids, interval = future.result()
        except Exception:
            print("Помилка спостереження: внутрішня помилка", file=sys.stderr)
        else:
            self.timer.setInterval(interval)
            self.result.emit(ids)
        if self.refresh_pending:
            self.refresh_pending = False
            self.collect()

    @Slot()
    def stop(self):
        self.stopped = True
        self.timer.stop()
        self.launcher.stop()


class PinWriter(QObject):
    result = Signal(object)
    _completed = Signal(object)

    def __init__(self, dock, executor, parent=None):
        super().__init__(parent)
        self.dock, self.executor = dock, executor
        self._completed.connect(self.complete, Qt.ConnectionType.QueuedConnection)

    @Slot(str)
    def toggle(self, app_id):
        def save():
            self.dock.toggle(app_id)
            return self.dock.effective()
        self.executor.submit(save).add_done_callback(self._completed.emit)

    @Slot(object)
    def complete(self, future):
        if not future.cancelled():
            try:
                config = future.result()
            except Exception:
                print("Dock: внутрішня помилка збереження", file=sys.stderr)
            else:
                self.result.emit(config)
