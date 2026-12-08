# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-only bridge; the bus thread publishes bounded, immutable-by-contract snapshots."""
from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer


class NotificationModel(QObject):
    changed = Signal()

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._snapshot = bus.snapshot
        self.timer = QTimer(self)
        self.timer.setInterval(200)
        self.timer.timeout.connect(self.refresh)

    def start(self):
        self.bus.start()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.bus.stop()

    @Slot()
    def refresh(self):
        snapshot = self.bus.snapshot
        if snapshot is not self._snapshot:
            self._snapshot = snapshot
            self.changed.emit()
        if self.bus.finished.is_set():
            self.timer.stop()

    @Property("QVariantList", notify=changed)
    def items(self):
        return self._snapshot[0]

    @Property("QVariantMap", notify=changed)
    def banner(self):
        return self._snapshot[1]

    @Slot(int, str, str)
    def activate(self, ident, revision, key):
        self.bus.submit(("activate", ident, revision, key))

    @Slot(int, str)
    def dismiss(self, ident, revision):
        self.bus.submit(("dismiss", ident, revision))

    @Slot()
    def clear(self):
        self.bus.submit(("clear", tuple((item["id"], item["revision"]) for item in self.items)))
