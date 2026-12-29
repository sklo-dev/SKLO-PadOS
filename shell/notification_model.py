# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-only bridge; the bus thread publishes bounded, immutable-by-contract snapshots."""
from threading import Event

from PySide6.QtCore import QObject, Property, Qt, Signal, Slot


class NotificationModel(QObject):
    changed = Signal()
    _refresh_requested = Signal()

    def __init__(self, bus, parent=None):
        super().__init__(parent)
        self.bus = bus
        self._snapshot = bus.snapshot
        self._refresh_pending = Event()
        self._refresh_requested.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        self.bus.on_snapshot = self._queue_refresh

    def start(self):
        self.bus.start()

    def stop(self):
        self.bus.on_snapshot = None
        self.bus.stop()

    def _queue_refresh(self):
        if not self._refresh_pending.is_set():
            self._refresh_pending.set()
            try:
                self._refresh_requested.emit()
            except RuntimeError:
                # The QObject may already have been deleted during shutdown.
                pass

    @Slot()
    def refresh(self):
        # Clear before reading so a publication during refresh can queue again.
        self._refresh_pending.clear()
        snapshot = self.bus.snapshot
        if snapshot is not self._snapshot:
            self._snapshot = snapshot
            self.changed.emit()

    @Property("QVariantList", notify=changed)
    def items(self):
        return self._snapshot[0]

    @Property("QVariantMap", notify=changed)
    def banner(self):
        return self._snapshot[1]

    @Slot(int, str, str)
    def activate(self, ident, revision, key):
        self.bus.submit(("activate", ident, revision, key))

    @Slot(int,str)
    def hideBanner(self,ident,revision):
        self.bus.submit(("hide-banner",ident,revision))

    @Slot(int, str)
    def dismiss(self, ident, revision):
        self.bus.submit(("dismiss", ident, revision))

    @Slot()
    def clear(self):
        self.bus.submit(("clear", tuple((item["id"], item["revision"]) for item in self.items)))
