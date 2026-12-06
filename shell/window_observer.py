# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-owned polling gate; snapshots share the serialized launch executor."""
import sys
from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot


class WindowObserver(QObject):
    result = Signal(object)
    _completed = Signal(object)

    def __init__(self, launcher, executor, requests, order, parent=None):
        super().__init__(parent)
        self.launcher, self.executor = launcher, executor
        self.requests, self.order = requests, order
        self.busy = False
        self.stopped = False
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.collect)
        self._completed.connect(self.complete, Qt.ConnectionType.QueuedConnection)

    def start(self):
        if not self.stopped:
            self.timer.start()
            self.collect()

    @Slot()
    def collect(self):
        launch = self.requests.launch_future
        if self.stopped or self.busy or (launch is not None and not launch.done()):
            return
        self.busy = True
        future = self.executor.submit(self.launcher.observe, self.order)
        future.add_done_callback(self._completed.emit)

    @Slot(object)
    def complete(self, future):
        self.busy = False
        if self.stopped or future.cancelled():
            return
        try:
            ids = future.result()
        except Exception:
            print("Помилка спостереження: внутрішня помилка", file=sys.stderr)
        else:
            self.result.emit(ids)

    @Slot()
    def stop(self):
        self.stopped = True
        self.timer.stop()
        self.launcher.stop()
