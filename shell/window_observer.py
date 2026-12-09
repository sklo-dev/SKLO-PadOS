# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-owned polling gate; snapshots share the serialized launch executor."""
import sys
from threading import Thread
from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot
from sway_ipc import HOME_TICK, OSK_TICK, SWITCHER_TICK, OSK_HIDE_TICK, CHROME_NEW_TICK
from back_button import PREFIX


class WindowObserver(QObject):
    result = Signal(object)
    _completed = Signal(object)
    operation_completed = Signal(object)
    _workspace_changed = Signal(str, float)
    _shortcut_requested = Signal(str, float)
    _focus_hide_completed = Signal()
    home_arrived = Signal()
    home_shortcut = Signal()
    switcher_requested = Signal()
    back_close_requested = Signal(str)
    workspace_visible = Signal(str)

    def __init__(self, launcher, executor, requests, order, parent=None, *, workspace_watch=None):
        super().__init__(parent)
        self.launcher, self.executor = launcher, executor
        self.requests, self.order = requests, order
        self.busy = False
        self.stopped = False
        self.refresh_pending = False
        self.workspace_epoch = 0
        self.snapshot_epoch = 0
        self.osk_blocked = False
        self.focus_hide_busy = False
        self.latest_focus_hide = None
        self.workspace_thread = (Thread(target=workspace_watch,
                                        args=(launcher.stopping,
                                              lambda name: self._workspace_changed.emit(name, launcher.clock()),
                                              lambda action: self._shortcut_requested.emit(action, launcher.clock())),
                                        name="sklo-workspace") if workspace_watch else None)
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.collect)
        self._completed.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        self.operation_completed.connect(self.operation_done, Qt.ConnectionType.QueuedConnection)
        self._workspace_changed.connect(self.workspace_changed, Qt.ConnectionType.QueuedConnection)
        self._shortcut_requested.connect(self.shortcut_requested, Qt.ConnectionType.QueuedConnection)
        self._focus_hide_completed.connect(self.focus_hide_completed, Qt.ConnectionType.QueuedConnection)

    def start(self):
        if not self.stopped:
            if self.workspace_thread is not None and self.workspace_thread.ident is None:
                self.workspace_thread.start()
            self.timer.start()
            self.collect()

    @Slot(bool)
    def show_power_menu(self, opened):
        if not self.stopped:
            self.executor.submit(self.launcher.show_power_menu, opened)

    @Slot(bool)
    def hide_keyboard(self, any_workspace=False):
        if not self.stopped:
            if any_workspace:
                self.executor.submit(self.launcher.keyboard, False)
            else:
                self.executor.submit(self.launcher.hide_keyboard_if_home)

    @Slot(str, float)
    def workspace_changed(self, name, received_at=None):
        if not self.stopped:
            self.workspace_epoch += 1
            self.workspace_visible.emit(name)
            def focus_changed():
                if self.launcher.workspace_focus_changed(name, received_at):
                    self.home_arrived.emit()
            self.executor.submit(focus_changed)

    @Slot(str, float)
    def shortcut_requested(self, action, received_at=None):
        if self.stopped:
            return
        if action == HOME_TICK:
            self.home_shortcut.emit()
            def go_home():
                if self.launcher.go_home(received_at):
                    self.home_arrived.emit()
            self.executor.submit(go_home)
        elif action == OSK_TICK:
            if not self.osk_blocked:
                self.executor.submit(self.launcher.toggle_keyboard)
        elif action == SWITCHER_TICK:
            self.switcher_requested.emit()
        elif action == OSK_HIDE_TICK:
            if self.focus_hide_busy:
                self.latest_focus_hide = received_at
            else:
                self.queue_focus_hide(received_at)
        elif action.startswith(PREFIX):
            if not self.osk_blocked:
                self.back_close_requested.emit(action)
        elif action == CHROME_NEW_TICK:
            self.refresh_pending = self.busy
            self.collect()

    def queue_focus_hide(self, received_at):
        self.focus_hide_busy = True
        future = self.executor.submit(self.launcher.hide_after_focus, received_at)
        future.add_done_callback(lambda _future: self._focus_hide_completed.emit())

    @Slot()
    def focus_hide_completed(self):
        self.focus_hide_busy = False
        received_at, self.latest_focus_hide = self.latest_focus_hide, None
        if not self.stopped and received_at is not None:
            self.queue_focus_hide(received_at)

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
        self.snapshot_epoch = self.workspace_epoch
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
            workspace = getattr(self.launcher,"active_workspace",None)
            if (ids is not None and self.snapshot_epoch == self.workspace_epoch
                    and isinstance(workspace,str)):
                self.workspace_visible.emit(workspace)
        if self.refresh_pending:
            self.refresh_pending = False
            self.collect()

    @Slot()
    def stop(self):
        self.stopped = True
        self.timer.stop()
        self.launcher.stop()
        if self.workspace_thread is not None and self.workspace_thread.ident is not None:
            self.workspace_thread.join()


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
