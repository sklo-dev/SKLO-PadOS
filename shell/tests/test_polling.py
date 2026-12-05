# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional Qt tests: a blocked reader must leave the GUI event loop free."""
import importlib.util
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from polling import SourcePoller


class SlowSources:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = []

    def read(self, name):
        self.calls.append((name, threading.get_ident()))
        if name == "battery":
            self.started.set()
            if not self.release.wait(3):
                raise TimeoutError("test did not release reader")
        return name

    def battery(self): return self.read("battery")
    def wifi(self): return self.read("wifi")
    def bluetooth(self): return self.read("bluetooth")
    def lux(self): return self.read("lux")


@unittest.skipUnless(HAS_QT, "Потрібний PySide6")
class PollingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def setUp(self):
        self.sources = SlowSources()
        self.poller = SourcePoller(self.sources)
        # LIFO: release a blocked test source before joining the thread.
        self.addCleanup(self.poller.stop)
        self.addCleanup(self.sources.release.set)

    def pump_until(self, predicate, timeout=2):
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(5)
        timer.timeout.connect(lambda: loop.quit() if predicate() else None)
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        timer.start()
        deadline.start(int(timeout * 1000))
        if not predicate():
            loop.exec()
        timer.stop()
        deadline.stop()
        self.assertTrue(predicate(), "Qt event-loop deadline expired")

    def test_slow_reader_keeps_gui_responsive_and_skips_overlapping_requests(self):
        gui_thread = threading.get_ident()
        results, ticks = [], []
        self.poller.result.connect(lambda values: results.append((values, threading.get_ident())))
        self.assertTrue(self.poller.request(("battery", "wifi", "bluetooth", "lux")))
        QTimer.singleShot(0, lambda: ticks.append(threading.get_ident()))
        self.pump_until(lambda: bool(ticks) and self.sources.started.is_set())
        self.assertEqual(ticks, [gui_thread])
        self.assertEqual(results, [])
        self.assertTrue(self.poller.busy)
        for _ in range(100):
            self.assertFalse(self.poller.request(("battery",)))
        self.sources.release.set()
        self.pump_until(lambda: len(results) == 1)
        self.assertEqual(results, [({n: n for n in ("battery", "wifi", "bluetooth", "lux")}, gui_thread)])
        self.assertEqual([name for name, _ in self.sources.calls], ["battery", "wifi", "bluetooth", "lux"])
        worker_threads = {ident for _, ident in self.sources.calls}
        self.assertEqual(len(worker_threads), 1)
        self.assertNotIn(gui_thread, worker_threads)
        self.assertTrue(self.poller.request(("lux",)))
        self.pump_until(lambda: len(results) == 2)
        self.assertEqual([name for name, _ in self.sources.calls], ["battery", "wifi", "bluetooth", "lux", "lux"])

    def test_close_joins_reader_skips_remaining_reads_and_late_results(self):
        results = []
        self.poller.result.connect(results.append)
        self.poller.request(("battery", "wifi", "lux"))
        self.pump_until(self.sources.started.is_set)
        release = threading.Timer(.08, self.sources.release.set)
        release.start()
        try:
            self.poller.stop()
        finally:
            release.join()
        self.assertFalse(self.poller.thread.isRunning())
        self.assertFalse(self.poller.busy)
        self.assertFalse(self.poller.request(("lux",)))
        self.app.processEvents()
        self.assertEqual(results, [])
        self.assertEqual([name for name, _ in self.sources.calls], ["battery"])
        self.poller.stop()  # Closing twice is harmless.

    def test_failed_reader_releases_busy_gate(self):
        def broken():
            raise OSError("synthetic failure")
        self.sources.lux = broken
        failures, results = [], []
        self.poller.failed.connect(failures.append)
        self.poller.result.connect(results.append)
        self.poller.request(("lux",))
        self.pump_until(lambda: bool(results))
        self.assertEqual(results, [{}])
        self.assertEqual(failures, ["OSError: synthetic failure"])
        self.assertFalse(self.poller.busy)


if __name__ == "__main__":
    unittest.main()
