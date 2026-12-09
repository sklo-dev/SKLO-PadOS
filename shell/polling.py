# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent workers for blocking status reads with Qt delivery to the GUI."""
from threading import Event, Lock, Thread
from PySide6.QtCore import QObject, Qt, Signal, Slot


class SourcePoller(QObject):
    """Keep at most one read in flight per source and drop overlapping requests."""

    result = Signal(str, object)
    failed = Signal(str, str)
    _completed = Signal(str, object, str)

    def __init__(self, readers, parent=None):
        super().__init__(parent)
        self._readers = dict(readers)
        self._wakeups = {}
        self._busy = set()
        self._lifecycle = Lock()
        self._stopped = False
        self._completed.connect(self._complete, Qt.ConnectionType.QueuedConnection)

    def request(self, names):
        if self._stopped:
            return False
        started = False
        for name in names:
            if name in self._busy:
                continue
            read = self._readers[name]
            if name not in self._wakeups:
                self._wakeups[name] = Event()
                Thread(target=self._read, args=(name, read, self._wakeups[name]),
                       name=f"sklo-source-{name}", daemon=True).start()
            self._busy.add(name)
            self._wakeups[name].set()
            started = True
        return started

    def _read(self, name, read, wakeup):
        while True:
            wakeup.wait()
            wakeup.clear()
            if self._stopped:
                return
            value, error = None, ""
            try:
                value = read()
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            with self._lifecycle:
                if self._stopped:
                    return
                self._completed.emit(name, value, error)

    @Slot(str, object, str)
    def _complete(self, name, value, error):
        self._busy.discard(name)
        if not self._stopped:
            if error:
                self.failed.emit(name, error)
            else:
                self.result.emit(name, value)

    @Slot()
    def stop(self):
        # A kernel read can remain in D state. Stop delivery and let each
        # worker exit when its read returns, without joining it on the GUI.
        with self._lifecycle:
            self._stopped = True
        for wakeup in self._wakeups.values():
            wakeup.set()
