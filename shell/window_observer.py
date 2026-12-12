# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-owned polling gate; snapshots share the serialized launch executor."""
import sys
import os
from threading import Thread
from PySide6.QtCore import QObject, QTimer, Qt, Signal, Slot
from launcher import HomeNavigation, focused_workspace
from window_tree import nodes, notification_window, external_node_identity
from sway_ipc import HOME_TICK, OSK_TICK, SWITCHER_TICK, DOCK_TICK, FOCUS_APP_PREFIX, OPEN_APP_PREFIX, OSK_HIDE_TICK, CHROME_NEW_TICK, OSK_EXTERNAL_FOCUS
from back_button import PREFIX, SHELL_BACK, close_focused, modal_blocked


def external_focus_target(tree):
    """Return external app_id (or empty for XWayland), never a shell or blank workspace."""
    workspace = focused_workspace(tree)
    if workspace is None or not workspace.get("name") or workspace["name"] in ("дім", "__i3_scratch"):
        return None
    focused = [n for n in nodes(workspace) if n.get("focused") is True
               and n.get("pid") != os.getpid() and not notification_window(n)
               and (isinstance(n.get("app_id"), str) or type(n.get("window")) is int)]
    if len(focused) != 1:
        return None
    return focused[0].get("app_id") or ""


def external_focus_details(tree):
    workspace = focused_workspace(tree)
    if workspace is None or not workspace.get("name") or workspace["name"] in ("дім", "__i3_scratch"):
        return None
    focused = [n for n in nodes(workspace) if n.get("focused") is True
               and external_node_identity(n) is not None]
    if len(focused) != 1:
        return None
    node = focused[0]
    rect = node.get("rect")
    rect = (tuple(rect.get(k) for k in ("x", "y", "width", "height"))
            if isinstance(rect, dict) else None)
    return external_node_identity(node), rect


class WindowObserver(QObject):
    result = Signal(object)
    _completed = Signal(object)
    operation_completed = Signal(object)
    _workspace_changed = Signal(str, float)
    _shortcut_requested = Signal(str, float)
    _focus_hide_completed = Signal()
    _back_close_started = Signal()
    home_arrived = Signal(bool)
    home_shortcut = Signal()
    long_back_requested = Signal()
    switcher_requested = Signal()
    dock_requested = Signal()
    dock_home_ready = Signal(int, bool)
    _switcher_ready = Signal(int)
    workspace_visible = Signal(str)
    _external_toggle_ready = Signal(int, float, object)
    _external_focus_observed = Signal(object)
    _external_focus_ready = Signal(object)
    _external_auto_ready = Signal(object)

    def __init__(self, launcher, executor, requests, order, parent=None, *, workspace_watch=None,
                 back_notice=None, external_keyboard=None):
        super().__init__(parent)
        self.launcher, self.executor = launcher, executor
        self.requests, self.order = requests, order
        self.back_notice = back_notice
        self.external_keyboard = external_keyboard
        self.external_epoch = 0
        self.external_pending = None
        self.external_pending_kind = None
        self.external_focus = None
        self.external_focus_since = None
        self._focus_generation = 0
        self._focus_connected = workspace_watch is None
        self._focus_probe_busy = False
        self._focus_probe_again = False
        self._auto_inflight = False
        self.busy = False
        self.stopped = False
        self.refresh_pending = False
        self.workspace_epoch = 0
        self.shortcut_epoch = 0
        self.snapshot_epoch = 0
        self.osk_blocked = False
        self.focus_hide_busy = False
        self.latest_focus_hide = None
        def watch():
            args = (launcher.stopping,
                    lambda name: self._workspace_changed.emit(name, launcher.clock()),
                    lambda action: self._shortcut_requested.emit(action, launcher.clock()))
            if external_keyboard is not None:
                workspace_watch(*args, focus_observed=self._external_focus_observed.emit)
            else:
                workspace_watch(*args)
        self.workspace_thread = (Thread(target=watch, name="sklo-workspace")
                                 if workspace_watch else None)
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.collect)
        self._completed.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        self.operation_completed.connect(self.operation_done, Qt.ConnectionType.QueuedConnection)
        self._workspace_changed.connect(self.workspace_changed, Qt.ConnectionType.QueuedConnection)
        self._shortcut_requested.connect(self.shortcut_requested, Qt.ConnectionType.QueuedConnection)
        self._switcher_ready.connect(self.switcher_ready, Qt.ConnectionType.QueuedConnection)
        self._focus_hide_completed.connect(self.focus_hide_completed, Qt.ConnectionType.QueuedConnection)
        self._back_close_started.connect(self.refresh, Qt.ConnectionType.QueuedConnection)
        self._external_toggle_ready.connect(self.external_toggle_ready, Qt.ConnectionType.QueuedConnection)
        self._external_focus_observed.connect(self.external_focus_observed, Qt.ConnectionType.QueuedConnection)
        self._external_focus_ready.connect(self.external_focus_ready, Qt.ConnectionType.QueuedConnection)
        self._external_auto_ready.connect(self.external_auto_ready, Qt.ConnectionType.QueuedConnection)
        if external_keyboard is not None:
            external_keyboard.activationRequested.connect(self.request_external_auto)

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

    @Slot()
    def return_home_from_overlay(self):
        if not self.stopped:
            self.executor.submit(self.launcher.go_home, dismiss_overlay=True)

    @Slot(int)
    def return_home_for_dock(self, token):
        if not self.stopped:
            def go_home():
                try:
                    ok = self.launcher.go_home(dismiss_overlay=True) is not None
                except Exception:
                    ok = False
                self.dock_home_ready.emit(token, ok)
            self.executor.submit(go_home)

    def invalidate_external(self):
        if self.external_keyboard is not None:
            self.external_epoch += 1
            self.external_pending = None
            self.external_pending_kind = None
            self.external_keyboard.hide()

    def _reset_external_focus(self, identity=None, probe=False):
        self.invalidate_external()
        self._focus_generation += 1
        self.external_focus = identity
        self.external_focus_since = self.external_keyboard._boot_clock() if identity is not None else None
        if probe:
            self._probe_external_focus()

    def _probe_external_focus(self):
        if self.stopped or not self._focus_connected:
            return
        if self._focus_probe_busy:
            self._focus_probe_again = True
            return
        self._focus_probe_busy = True
        self._focus_probe_again = False
        generation = self._focus_generation
        def confirm():
            try:
                target = external_focus_details(self.launcher.checked_tree())
            except Exception:
                target = None
            self._external_focus_ready.emit((generation, target))
        self.executor.submit(confirm)

    @Slot(object)
    def external_focus_ready(self, result):
        generation, target = result
        self._focus_probe_busy = False
        if (not self.stopped and self._focus_connected and generation == self._focus_generation
                and self.external_focus is None and target is not None):
            self.external_focus = target[0]
            self.external_focus_since = self.external_keyboard._boot_clock()
        if self._focus_probe_again and self.external_focus is None:
            self._probe_external_focus()

    @Slot(object)
    def external_focus_observed(self, result):
        if self.stopped:
            return
        kind, identity = result
        if kind == "disconnected":
            self._focus_connected = False
            self._focus_probe_again = False
            self._reset_external_focus()
            self.external_keyboard.suppress_touch()
        elif kind == "connected":
            self._focus_connected = True
            self._reset_external_focus(probe=True)
        elif self._focus_connected:
            self._reset_external_focus(identity, probe=kind == "close")

    @Slot(object)
    def request_external_auto(self, activation):
        # The IM protocol has no app_id: require an independently known
        # compositor identity before activation and a fresh GET_TREE after it.
        if (self.stopped or self.osk_blocked or not self._focus_connected
                or self.external_focus is None or self._auto_inflight
                or self.external_pending_kind == "menu"):
            return
        epoch, activated = activation
        # A focus learned only after the helper received activate cannot
        # identify that earlier activation. Prefer a missed automatic show.
        if self.external_focus_since is None or activated < self.external_focus_since:
            return
        expected = self.external_focus
        self.external_epoch += 1
        token = self.external_epoch
        self.external_pending = token
        self.external_pending_kind = "auto"
        self._auto_inflight = True
        reader = self.external_keyboard.touch_reader
        def confirm():
            try:
                observed = external_focus_details(self.launcher.checked_tree())
                touch = reader()
            except Exception:
                observed, touch = None, None
            self._external_auto_ready.emit((token, epoch, activated, expected, observed, touch))
        self.executor.submit(confirm)

    @Slot(object)
    def external_auto_ready(self, result):
        self._auto_inflight = False
        token, epoch, activated, expected, observed, touch = result
        if token != self.external_pending or self.external_pending_kind != "auto":
            return
        self.external_pending = None
        self.external_pending_kind = None
        if (not self.stopped and not self.osk_blocked and self._focus_connected
                and expected == self.external_focus and observed is not None
                and observed[0] == expected):
            self.external_keyboard.set_fallback(expected[1])
            self.external_keyboard.show_automatic(epoch, activated, touch, expected, observed)

    def request_external_toggle(self, received_at):
        keyboard = self.external_keyboard
        if keyboard.visible or self.external_pending_kind == "menu":
            keyboard.suppress_touch()
            self.invalidate_external()
            return
        # Menu supersedes a pending automatic confirmation.
        if self.external_pending_kind == "auto":
            self.invalidate_external()
        self.external_epoch += 1
        token = self.external_epoch
        self.external_pending = token
        self.external_pending_kind = "menu"
        began = self.launcher.clock() if received_at is None else received_at
        def confirm_focus():
            try:
                app_id = external_focus_target(self.launcher.checked_tree())
            except Exception:
                app_id = None
            self._external_toggle_ready.emit(token, began, app_id)
        self.executor.submit(confirm_focus)

    @Slot(int, float, object)
    def external_toggle_ready(self, token, began, app_id):
        if token != self.external_pending or self.external_pending_kind != "menu":
            return
        self.external_pending = None
        self.external_pending_kind = None
        if (not self.stopped and not self.osk_blocked and app_id is not None
                and 0 <= self.launcher.clock() - began <= 1.5):
            self.external_keyboard.set_fallback(app_id)
            self.external_keyboard.toggle()

    @Slot(bool)
    def hide_keyboard(self, any_workspace=False):
        if not self.stopped:
            if self.external_keyboard is not None:
                self.invalidate_external()
                return
            if any_workspace:
                self.executor.submit(self.launcher.keyboard, False)
            else:
                self.executor.submit(self.launcher.hide_keyboard_if_home)

    @Slot(str, float)
    def workspace_changed(self, name, received_at=None):
        if not self.stopped:
            self.workspace_epoch += 1
            if self.external_keyboard is not None:
                self._reset_external_focus(probe=True)
                self.external_keyboard.set_fallback("")
            self.workspace_visible.emit(name)
            def focus_changed():
                if self.launcher.workspace_focus_changed(name, received_at):
                    self.home_arrived.emit(True)
            self.executor.submit(focus_changed)

    @Slot(str, float)
    def shortcut_requested(self, action, received_at=None):
        if self.stopped:
            return
        if action == HOME_TICK:
            self.shortcut_epoch += 1
            if self.external_keyboard is not None:
                self.invalidate_external()
            self.home_shortcut.emit()
            def go_home():
                navigation = self.launcher.go_home(received_at)
                if navigation is not None:
                    self.home_arrived.emit(navigation is HomeNavigation.RETURNED)
            self.executor.submit(go_home)
        elif action == OSK_TICK:
            if not self.osk_blocked:
                if self.external_keyboard is not None:
                    self.request_external_toggle(received_at)
                else:
                    self.executor.submit(self.launcher.toggle_keyboard)
        elif action == SWITCHER_TICK:
            self.shortcut_epoch += 1
            epoch = self.shortcut_epoch
            # Serialize after earlier Home/workspace jobs. Their queued
            # home_arrived signals reach the GUI before this ready signal.
            self.executor.submit(lambda: self._switcher_ready.emit(epoch))
        elif action == DOCK_TICK:
            self.shortcut_epoch += 1
            self.dock_requested.emit()
        elif action == SHELL_BACK:
            self.shortcut_epoch += 1
            self.long_back_requested.emit()
        elif action.startswith(FOCUS_APP_PREFIX):
            app_id = action[len(FOCUS_APP_PREFIX):]
            if self.order is not None and app_id in self.order.app_ids:
                self.executor.submit(self.order.note_focus, app_id)
                self.refresh()
        elif action.startswith(OPEN_APP_PREFIX):
            app_id = action[len(OPEN_APP_PREFIX):]
            if self.order is not None and app_id in self.order.app_ids:
                self.executor.submit(self.order.note_open, app_id)
                self.refresh()
        elif action == OSK_EXTERNAL_FOCUS:
            if self.external_keyboard is not None:
                self._reset_external_focus(probe=True)
                self.external_keyboard.set_fallback("")
        elif action == OSK_HIDE_TICK:
            if self.external_keyboard is not None:
                self._reset_external_focus(probe=True)
                return
            if self.focus_hide_busy:
                self.latest_focus_hide = received_at
            else:
                self.queue_focus_hide(received_at)
        elif action.startswith(PREFIX):
            if not self.osk_blocked and self.back_notice is not None:
                self.executor.submit(self.close_back, action)
        elif action == CHROME_NEW_TICK:
            self.refresh()

    @Slot(int)
    def switcher_ready(self, epoch):
        if not self.stopped and epoch == self.shortcut_epoch:
            self.switcher_requested.emit()

    def close_back(self, action):
        if close_focused(self.launcher, self.requests.programs, action,
                         lambda: self.osk_blocked or modal_blocked(), self.back_notice):
            self.home_arrived.emit(True)
        self._back_close_started.emit()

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
        self.refresh()

    @Slot()
    def refresh(self):
        if self.stopped:
            return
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
    failed = Signal()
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
                self.failed.emit()
            else:
                self.result.emit(config)


class RecentWriter(QObject):
    """Queue built-in use and explicit forgetting on the same worker as sway."""
    result = Signal(object)
    _completed = Signal(object)

    def __init__(self, recent, executor, parent=None):
        super().__init__(parent)
        self.recent, self.executor = recent, executor
        self._completed.connect(self.complete, Qt.ConnectionType.QueuedConnection)
        recent.changed = self._completed.emit

    @Slot(object)
    def complete(self, ids):
        # Only the GUI thread publishes the new immutable-in-practice list.
        self.result.emit(ids)

    @Slot(str)
    def note(self, app_id):
        self.executor.submit(self.recent.note, app_id)

    @Slot(str)
    def remove(self, app_id):
        self.executor.submit(self.recent.remove, app_id)

    def flush(self):
        # Called after observer/launcher stop. The barrier drains already queued
        # uses (including sway focus/open), then retries a failed write once.
        try:
            self.executor.submit(self.recent.flush).result()
        except Exception:
            print("Dock: не вдалося завершити запис історії", file=sys.stderr)
