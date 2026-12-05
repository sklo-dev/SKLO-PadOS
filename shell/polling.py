# SPDX-License-Identifier: GPL-2.0-or-later
"""One read-only worker; the GUI owns the busy gate and receives Qt signals."""
from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot


class _Reader(QObject):
    completed = Signal(dict)
    failed = Signal(str)

    def __init__(self, sources):
        super().__init__()
        self.sources = sources

    @Slot(object)
    def read(self, names):
        values = {}
        try:
            for name in names:
                if QThread.currentThread().isInterruptionRequested():
                    break
                values[name] = getattr(self.sources, name)()
        except Exception as error:
            self.failed.emit(f"{type(error).__name__}: {error}")
        finally:
            self.completed.emit(values)


class SourcePoller(QObject):
    """request()/stop() run in the GUI. No queued requests while busy.

    stop() joins an in-flight read (sysfs reads cannot safely be cancelled),
    skips remaining sources and prevents subsequent updates to a closing GUI.
    """
    result = Signal(dict)
    failed = Signal(str)
    _requested = Signal(object)

    def __init__(self, sources, parent=None):
        super().__init__(parent)
        self.busy = False
        self.stopped = False
        self.thread = QThread(self)
        self.reader = _Reader(sources)
        self.reader.moveToThread(self.thread)
        self._requested.connect(self.reader.read, Qt.ConnectionType.QueuedConnection)
        self.reader.completed.connect(self._complete, Qt.ConnectionType.QueuedConnection)
        self.reader.failed.connect(self.failed, Qt.ConnectionType.QueuedConnection)
        self.thread.finished.connect(self.reader.deleteLater)
        self.thread.start()

    def request(self, names):
        if self.stopped or self.busy:
            return False
        self.busy = True
        self._requested.emit(tuple(names))
        return True

    @Slot(dict)
    def _complete(self, values):
        self.busy = False
        if not self.stopped:
            self.result.emit(values)

    @Slot()
    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        self.thread.requestInterruption()
        self.thread.quit()
        self.thread.wait()
        self.busy = False
