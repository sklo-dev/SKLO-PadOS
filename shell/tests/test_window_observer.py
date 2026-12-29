# SPDX-License-Identifier: GPL-2.0-or-later
import importlib.util
import threading
import time
import unittest
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from unittest.mock import Mock, call, patch
from types import SimpleNamespace
from test_launcher import Fixture, tree
from dock_model import RunningOrder


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Потрібний PySide6')
class ObserverTests(unittest.TestCase):
    def test_back_close_refreshes_dock_on_gui_thread_without_waiting_for_idle_poll(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from back_button import PREFIX, close_focused
        from test_back_button import CloseFixture
        from window_observer import WindowObserver

        app = QCoreApplication.instance() or QCoreApplication([])
        fixture = CloseFixture('graceful')
        requests = SimpleNamespace(launch_future=None, programs={'qterminal': {'command': ['qterminal']}})
        gui = threading.get_ident()
        results, arrivals = [], []
        with ThreadPoolExecutor(max_workers=1) as executor, \
                patch('window_observer.modal_blocked', return_value=False), \
                patch('window_observer.close_focused', partial(close_focused, process_ok=lambda pid: True)):
            observer = WindowObserver(fixture.launcher, executor, requests, fixture.order,
                                      back_notice=lambda *notice: fixture.notes.append(notice))
            observer.result.connect(lambda ids: results.append((threading.get_ident(), ids)))
            observer.home_arrived.connect(lambda returning: arrivals.append((threading.get_ident(), returning)))
            try:
                # The idle timer is stopped. Back must request its own refresh.
                observer.shortcut_requested(PREFIX + '31:4567:10000000000', 10)
                deadline = time.monotonic() + 1
                while (not results or not arrivals) and time.monotonic() < deadline:
                    QTest.qWait(5)
                self.assertEqual(results, [(gui, [])])
                self.assertEqual(arrivals, [(gui, True)])
                self.assertEqual(fixture.notes, [('Програму закрито', '')])
            finally:
                observer.stop()

    def test_home_then_double_switcher_is_serialized_and_stale_double_cancelled(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from launcher import HomeNavigation
        from sway_ipc import HOME_TICK, SWITCHER_TICK, DOCK_TICK
        from window_observer import WindowObserver
        app=QCoreApplication.instance() or QCoreApplication([])
        launcher=Mock()
        launcher.go_home.return_value=HomeNavigation.RETURNED
        events=[]
        block=threading.Event()
        with ThreadPoolExecutor(max_workers=1) as executor:
            observer=WindowObserver(launcher,executor,SimpleNamespace(launch_future=None),RunningOrder([]))
            observer.home_arrived.connect(lambda returning: events.append(("home",returning)))
            observer.switcher_requested.connect(lambda:events.append(("switcher",)))
            observer.dock_requested.connect(lambda:events.append(("dock",)))
            try:
                executor.submit(block.wait,2)
                observer.shortcut_requested(HOME_TICK,1)
                observer.shortcut_requested(SWITCHER_TICK,1.3)
                QTest.qWait(20)
                self.assertEqual(events,[])
                block.set()
                executor.submit(lambda:None).result(2)
                QTest.qWait(30)
                self.assertEqual(events,[("home",True),("switcher",)])
                block.clear()
                executor.submit(block.wait,2)
                observer.shortcut_requested(SWITCHER_TICK,2)
                observer.shortcut_requested(DOCK_TICK,3)
                block.set()
                executor.submit(lambda:None).result(2)
                QTest.qWait(30)
                self.assertEqual(events,[("home",True),("switcher",),("dock",)])
            finally:
                block.set()
                observer.stop()

    def test_focus_hides_keep_only_latest_event_while_busy(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from sway_ipc import OSK_HIDE_TICK
        from window_observer import WindowObserver

        app = QCoreApplication.instance() or QCoreApplication([])
        launcher, executor = Mock(), Mock()
        first, latest = Future(), Future()
        executor.submit.side_effect = [first, latest]
        observer = WindowObserver(launcher, executor, SimpleNamespace(launch_future=None),
                                  RunningOrder([]))
        self.addCleanup(observer.stop)
        observer.shortcut_requested(OSK_HIDE_TICK, 1.0)
        observer.shortcut_requested(OSK_HIDE_TICK, 1.1)
        observer.shortcut_requested(OSK_HIDE_TICK, 1.2)
        executor.submit.assert_called_once_with(launcher.hide_after_focus, 1.0)
        first.set_result(None)
        QTest.qWait(5)
        self.assertEqual(executor.submit.call_args_list, [
            call(launcher.hide_after_focus, 1.0), call(launcher.hide_after_focus, 1.2),
        ])
        latest.set_result(None)
        QTest.qWait(5)
        self.assertFalse(observer.focus_hide_busy)
        self.assertIsNone(observer.latest_focus_hide)

    def test_osk_toggle_tick_obeys_modal_flag(self):
        from PySide6.QtCore import QCoreApplication
        from sway_ipc import OSK_TICK
        from window_observer import WindowObserver

        app = QCoreApplication.instance() or QCoreApplication([])
        launcher, executor = Mock(), Mock()
        observer = WindowObserver(launcher, executor, SimpleNamespace(launch_future=None),
                                  RunningOrder([]))
        self.addCleanup(observer.stop)
        observer.osk_blocked = True
        observer.shortcut_requested(OSK_TICK)
        executor.submit.assert_not_called()
        observer.osk_blocked = False
        observer.shortcut_requested(OSK_TICK)
        executor.submit.assert_called_once_with(launcher.toggle_keyboard)

    def test_workspace_visible_keeps_latest_event_over_pending_snapshot(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from window_observer import WindowObserver

        app = QCoreApplication.instance() or QCoreApplication([])
        launcher = Mock(active_workspace="Термінал")
        initial, stale, event, failed, fresh = (Future() for _ in range(5))
        executor = Mock()
        executor.submit.side_effect = [initial, stale, event, failed, fresh]
        observer = WindowObserver(launcher, executor, SimpleNamespace(launch_future=None),
                                  RunningOrder(["qterminal"]))
        visible = []
        observer.workspace_visible.connect(visible.append)
        try:
            observer.collect()
            initial.set_result((["qterminal"], 2000))
            QTest.qWait(5)
            self.assertEqual(visible, ["Термінал"])

            observer.collect()
            observer.workspace_changed("дім", 1.0)
            self.assertLess(observer.snapshot_epoch, observer.workspace_epoch)
            stale.set_result((["qterminal"], 2000))
            QTest.qWait(5)
            self.assertEqual(visible, ["Термінал", "дім"])

            observer.collect()
            failed.set_result((None, 2000))
            QTest.qWait(5)
            self.assertEqual(visible, ["Термінал", "дім"])

            observer.collect()
            self.assertEqual(observer.snapshot_epoch, observer.workspace_epoch)
            fresh.set_result((["qterminal"], 2000))
            QTest.qWait(5)
            self.assertEqual(visible, ["Термінал", "дім", "Термінал"])
        finally:
            observer.stop()

    def test_ui_hide_queued_behind_launch_keeps_osk_on_application_workspace(self):
        from PySide6.QtCore import QCoreApplication
        from main import LaunchRequests
        from test_launcher import HOME, TERM, TERMINAL, workspace, workspace_tree
        from window_observer import WindowObserver

        app = QCoreApplication.instance() or QCoreApplication([])
        terminal_unfocused = workspace(TERMINAL["name"], {"id": 42, "app_id": TERM["app_id"]})
        f = Fixture([workspace_tree(HOME, terminal_unfocused), workspace_tree(TERMINAL)])
        f.launcher.home_focused = True
        queued = threading.Event()
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="fixture-launch") as executor:
            requests = LaunchRequests(f.launcher, executor, {TERM["app_id"]: TERM}, lambda *args: None)
            observer = WindowObserver(f.launcher, executor, requests, RunningOrder([TERM["app_id"]]))
            executor.submit(queued.wait, 2)
            try:
                requests.launch_requested(TERM["app_id"])
                observer.hide_keyboard()
                observer.hide_keyboard()
            finally:
                queued.set()
            self.assertTrue(requests.launch_future.result(2))
            executor.submit(lambda: None).result(2)
            self.assertEqual([argv[-1] for argv in f.calls if argv[0] == "dbus-send"], ["boolean:true"])
            self.assertFalse(f.launcher.home_focused)
            f.trees = [{}]
            observer.hide_keyboard()
            executor.submit(lambda: None).result(2)
            self.assertEqual([argv[-1] for argv in f.calls if argv[0] == "dbus-send"], ["boolean:true"])
            observer.hide_keyboard(True)
            executor.submit(lambda: None).result(2)
            self.assertEqual([argv[-1] for argv in f.calls if argv[0] == "dbus-send"],
                             ["boolean:true", "boolean:false"])
            f.trees = [workspace_tree(HOME)]
            observer.hide_keyboard()
            executor.submit(lambda: None).result(2)
            self.assertEqual([argv[-1] for argv in f.calls if argv[0] == "dbus-send"],
                             ["boolean:true", "boolean:false", "boolean:false"])
            self.assertTrue(f.launcher.home_focused)
            observer.stop()

    def test_workspace_notification_hides_osk_on_launch_worker_and_stops_watcher(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from test_launcher import HOME, TERMINAL, workspace_tree
        from window_observer import WindowObserver

        app = QCoreApplication.instance() or QCoreApplication([])
        f = Fixture([workspace_tree(TERMINAL)])
        home_event = threading.Event()
        hides = []
        snapshots = []

        def watch(stopped, changed, requested):
            if home_event.wait(2) and not stopped.is_set():
                changed("дім")
            stopped.wait(3)

        def keyboard(visible=True):
            hides.append((visible, threading.current_thread().name))

        def until(predicate):
            deadline = time.monotonic() + 1
            while not predicate() and time.monotonic() < deadline:
                QTest.qWait(5)
            self.assertTrue(predicate())

        f.launcher.keyboard = keyboard
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="fixture-launch") as executor:
            observer = WindowObserver(f.launcher, executor, SimpleNamespace(launch_future=None),
                                      RunningOrder(["qterminal"]), workspace_watch=watch)
            observer.result.connect(snapshots.append)
            try:
                observer.start()
                until(lambda: bool(snapshots))
                observer.timer.stop()  # Only the notification may trigger this hide.
                f.trees = [workspace_tree(HOME)]
                home_event.set()
                until(lambda: bool(hides))
                self.assertEqual(hides, [(False, "fixture-launch_0")])
            finally:
                home_event.set()
                observer.stop()
            self.assertFalse(observer.workspace_thread.is_alive())

    def test_real_background_loop_immediate_gui_delivery_and_stop(self):
        from PySide6.QtCore import QCoreApplication, QThread
        from PySide6.QtTest import QTest
        from window_observer import WindowObserver
        app=QCoreApplication.instance() or QCoreApplication([])
        f=Fixture([tree((42,'qterminal')),tree()])
        threads=[]
        original=f.launcher.observe
        def observe(order):
            threads.append(threading.get_ident())
            return original(order)
        f.launcher.observe=observe
        executor=ThreadPoolExecutor(max_workers=1)
        observer=WindowObserver(f.launcher,executor,SimpleNamespace(launch_future=None),RunningOrder(['qterminal']))
        results=[]
        def receive(ids):
            self.assertEqual(QThread.currentThread(),app.thread())
            results.append(ids)
        observer.result.connect(receive)
        def until(predicate):
            deadline=time.monotonic()+1
            while not predicate() and time.monotonic()<deadline: QTest.qWait(5)
            self.assertTrue(predicate())
        try:
            start=time.monotonic()
            observer.start()
            until(lambda:len(results)==1)
            self.assertLess(time.monotonic()-start,1) # no second 2s tick
            self.assertEqual(results,[['qterminal']])
            observer.timer.setInterval(20)
            until(lambda:len(results)>=2)
            self.assertEqual(results[1],[])
            self.assertTrue(all(t!=threading.get_ident() for t in threads))
            observer.stop()
            count=len(results)
            calls=len(f.calls)
            QTest.qWait(60)
            observer.collect()
            self.assertEqual(len(f.calls),calls)
            self.assertEqual(len(results),count)
        finally:
            observer.stop()
            executor.shutdown(wait=True,cancel_futures=True)
        self.assertFalse(observer.timer.isActive())

    def test_launch_completion_clears_request_and_accelerates_until_placed(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from window_observer import WindowObserver
        from main import LaunchRequests
        from test_launcher import TERM
        app=QCoreApplication.instance() or QCoreApplication([])
        f=Fixture([tree()])
        executor=ThreadPoolExecutor(max_workers=1)
        notifications=[]
        requests=LaunchRequests(f.launcher,executor,{"qterminal":TERM},lambda *args:notifications.append(args))
        observer=WindowObserver(f.launcher,executor,requests,RunningOrder(["qterminal"]))
        requests.completed=observer.operation_completed.emit
        results=[]
        observer.result.connect(results.append)
        def until(predicate):
            deadline=time.monotonic()+1.5
            while not predicate() and time.monotonic()<deadline: QTest.qWait(5)
            self.assertTrue(predicate())
        try:
            observer.timer.start()
            requests.launch_requested("qterminal")
            until(lambda:bool(results))
            self.assertEqual(notifications[-1],("",""))
            self.assertEqual(observer.timer.interval(),250)
            f.trees=[tree((42,"qterminal"))]
            until(lambda:not f.launcher.pending)
            until(lambda:observer.timer.interval()==2000)
            self.assertIn("fullscreen disable",f.commands[-1])
            self.assertIn("floating disable",f.commands[-1])
        finally:
            observer.stop()
            executor.shutdown(wait=True,cancel_futures=True)

    def test_pin_write_runs_off_gui_and_returns_cached_config(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from window_observer import PinWriter
        from unittest.mock import Mock
        app=QCoreApplication.instance() or QCoreApplication([])
        executor=ThreadPoolExecutor(max_workers=1)
        entered,release=threading.Event(),threading.Event()
        worker_threads=[]
        def toggle(app_id):
            worker_threads.append(threading.get_ident())
            entered.set()
            release.wait(2)
        dock=Mock()
        dock.toggle.side_effect=toggle
        dock.effective.return_value={"cached":True}
        writer=PinWriter(dock,executor)
        results=[]
        writer.result.connect(results.append)
        try:
            writer.toggle("qterminal")
            self.assertTrue(entered.wait(1))
            QTest.qWait(20)
            self.assertFalse(results)
            self.assertNotEqual(worker_threads[0],threading.get_ident())
            release.set()
            deadline=time.monotonic()+1
            while not results and time.monotonic()<deadline: QTest.qWait(5)
            self.assertEqual(results,[{"cached":True}])
        finally:
            release.set()
            executor.shutdown(wait=True,cancel_futures=True)

    def test_stop_during_snapshot_joins_worker_and_discards_late_result(self):
        from PySide6.QtCore import QCoreApplication
        from PySide6.QtTest import QTest
        from window_observer import WindowObserver
        app=QCoreApplication.instance() or QCoreApplication([])
        f=Fixture([tree()])
        entered,release=threading.Event(),threading.Event()
        def observe(order):
            entered.set()
            release.wait(2)
            return ['qterminal']
        f.launcher.observe=observe
        executor=ThreadPoolExecutor(max_workers=1)
        observer=WindowObserver(f.launcher,executor,SimpleNamespace(launch_future=None),RunningOrder(['qterminal']))
        results=[]
        observer.result.connect(results.append)
        try:
            observer.start()
            self.assertTrue(entered.wait(1))
            observer.stop()
            self.assertTrue(f.launcher.stopping.is_set())
            release.set()
            executor.shutdown(wait=True,cancel_futures=True)
            QTest.qWait(20)
            self.assertEqual(results,[])
            self.assertFalse(observer.busy)
            self.assertFalse(observer.timer.isActive())
        finally:
            release.set()
            observer.stop()
            executor.shutdown(wait=True,cancel_futures=True)
