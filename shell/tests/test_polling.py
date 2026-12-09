# SPDX-License-Identifier: GPL-2.0-or-later
"""A blocked source leaves the other readers and the GUI responsive."""
import importlib.util
import threading
import unittest

HAS_QT = importlib.util.find_spec("PySide6") is not None
if HAS_QT:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from polling import SourcePoller


@unittest.skipUnless(HAS_QT, "Потрібний PySide6")
class PollingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def pump_until(self, predicate, timeout=1):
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

    def test_slow_sources_do_not_block_other_initial_or_later_polls(self):
        names = ("battery", "wifi", "ambient_lux", "bluetooth")
        gui_thread = threading.get_ident()
        for blocked in names:
            with self.subTest(blocked=blocked):
                entered, release = threading.Event(), threading.Event()
                calls, results = [], []

                def read(name):
                    calls.append((name, threading.get_ident()))
                    if name == blocked:
                        entered.set()
                        release.wait(5)
                    return name

                poller = SourcePoller({name: lambda name=name: read(name) for name in names})
                poller.result.connect(lambda name, value: results.append((name, value, threading.get_ident())))
                try:
                    self.assertTrue(poller.request(names))
                    self.pump_until(lambda: entered.is_set() and len(results) == 3)
                    for _ in range(100):
                        self.assertFalse(poller.request((blocked,)))
                    # This is the scheduled battery/Wi-Fi poll, even if one of that pair is blocked.
                    self.assertTrue(poller.request(("battery", "wifi")))
                    expected = 4 if blocked in ("battery", "wifi") else 5
                    self.pump_until(lambda: len(results) == expected)
                    self.assertTrue(all(result[0] == result[1] and result[2] == gui_thread for result in results))
                    workers = {name: set() for name in names}
                    for name, tid in calls:
                        workers[name].add(tid)
                    self.assertEqual(len({tid for ids in workers.values() for tid in ids}), len(names))
                    self.assertTrue(all(len(ids) == 1 and gui_thread not in ids for ids in workers.values()))
                    self.assertEqual(sum(name == blocked for name, _ in calls), 1)
                finally:
                    poller.stop()
                    release.set()

    def test_stop_returns_before_blocked_read_and_discards_late_result(self):
        entered, release, returned = (threading.Event() for _ in range(3))
        results = []

        def read():
            entered.set()
            release.wait(5)
            returned.set()
            return 42

        poller = SourcePoller({"ambient_lux": read})
        self.addCleanup(release.set)
        self.addCleanup(poller.stop)
        poller.result.connect(lambda *args: results.append(args))
        poller.request(("ambient_lux",))
        self.pump_until(entered.is_set)
        poller.stop()
        self.assertFalse(returned.is_set())
        self.assertFalse(poller.request(("ambient_lux",)))
        release.set()
        self.pump_until(returned.is_set)
        self.app.processEvents()
        self.assertEqual(results, [])

    def test_failed_reader_releases_only_its_busy_gate(self):
        def broken():
            raise OSError("synthetic failure")
        poller = SourcePoller({"ambient_lux": broken, "battery": lambda: 42})
        self.addCleanup(poller.stop)
        failures, results = [], []
        poller.failed.connect(lambda *args: failures.append(args))
        poller.result.connect(lambda *args: results.append(args))
        poller.request(("ambient_lux", "battery"))
        self.pump_until(lambda: failures and results)
        self.assertEqual(results, [("battery", 42)])
        self.assertEqual(failures, [("ambient_lux", "OSError: synthetic failure")])
        self.assertTrue(poller.request(("ambient_lux",)))
        self.pump_until(lambda: len(failures) == 2)
