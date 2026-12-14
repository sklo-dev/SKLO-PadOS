# SPDX-License-Identifier: GPL-2.0-or-later
"""Lazy switcher UI, using the existing serialized launch worker."""
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from switcher_policy import switcher_rows, target_window


class SwitcherController(QObject):
    changed = Signal()
    _done = Signal(object, int)
    openedChanged = Signal()

    def __init__(self, host, settings, launcher, executor, programs, parent=None):
        super().__init__(parent)
        self.host, self.settings = host, settings
        self.launcher, self.executor, self.programs = launcher, executor, programs
        self._opened = False
        self._busy = False
        self._rows = []
        self._error = ""
        self._program_selection = None
        self.generation = 0
        self.stopped = False
        self._done.connect(self.completed, Qt.ConnectionType.QueuedConnection)
        self.host.programCloseFinished.connect(self.program_closed)

    @Property(bool, notify=openedChanged)
    def opened(self):
        return self._opened

    @Property(bool, notify=changed)
    def busy(self):
        return self._busy

    @Property("QVariantList", notify=changed)
    def rows(self):
        return self._rows

    @Property(str, notify=changed)
    def error(self):
        return self._error

    def snapshot(self):
        tree = self.launcher.checked_tree()
        if tree is None:
            return None, "Вікна недоступні"
        return switcher_rows(tree, self.programs), ""

    def submit(self, job):
        generation = self.generation
        self._busy = True
        self.changed.emit()
        self.executor.submit(job).add_done_callback(
            lambda future: self._done.emit(future, generation))

    @Slot()
    def toggle(self):
        if self.stopped or self.settings.menuOpen:
            return
        if self._opened:
            self.close()
            return
        if self.settings.dialog.get("source"):
            return
        if self.host.property("screenName") == "program" and self.host.property("programId") in ("sklo-terminal", "sklo-scanner"):
            # Keep the program and its working state on Home. Cancel
            # only the pending close dialog before taking over input.
            self.host.cancelProgramClose()
        self.generation += 1
        self._rows = []
        self._error = ""
        self._busy = True
        self._opened = True
        self.openedChanged.emit()
        self.host.setProperty("shadeOpen", False)
        def open_and_collect():
            # Reuse the existing modal lock, including the non-layer
            # workspace restoration path. This is not a power operation.
            self.launcher.show_power_menu(True)
            return self.snapshot()
        self.submit(open_and_collect)

    @Slot()
    def close(self):
        self._close(restore=True)

    def close_for_power(self):
        # The power menu takes over the same lock; do not unlock/restore
        # a workspace between two exclusive modal surfaces.
        self._close(restore=False)

    @Slot()
    def close_for_home(self):
        if self._opened and not self.stopped:
            self._close(restore=False)
            self.executor.submit(self.launcher.clear_power_menu)

    def _close(self, restore):
        if not self._opened:
            return
        if self._program_selection is not None:
            self._program_selection = None
            self.host.cancelProgramClose()
        self.generation += 1
        self._opened = False
        self._busy = False
        self._rows = []
        self._error = ""
        self.openedChanged.emit()
        self.changed.emit()
        if restore and not self.stopped:
            self.executor.submit(self.launcher.show_power_menu, False)

    @Slot()
    def refresh(self):
        if self._opened and not self._busy and not self.stopped:
            # Do not replace delegates while the user is touching an
            # unchanged list, or repeatedly disable the touch targets.
            known = {(r["app_id"], r["conId"]) for r in self._rows}
            observed = {(app, str(w["id"]))
                        for app, windows in self.launcher.snapshot["windows"].items()
                        if app in self.programs for w in windows}
            if known != observed:
                self.submit(self.snapshot)

    @Slot(str, str, bool)
    def select(self, app_id, con_id, close_window):
        if (self.stopped or not self._opened or self._busy or self.settings.menuOpen
                or app_id not in self.programs):
            return
        row = next((r for r in self._rows if r["app_id"] == app_id and r["conId"] == con_id), None)
        if row is None:
            return
        if (not close_window and self.host.property("screenName") == "program"
                and self.host.property("programId") not in ("sklo-terminal", "sklo-scanner")):
            self._program_selection = row
            self._busy = True
            self.changed.emit()
            self.host.closeProgram("home")
            return
        self.select_window(row, close_window)

    @Slot(bool)
    def program_closed(self, success):
        row, self._program_selection = self._program_selection, None
        if row is None:
            return
        if success:
            self.select_window(row, False)
        else:
            self._busy = False
            self._error = "Спочатку збережіть нотатку"
            self.changed.emit()

    def select_window(self, row, close_window):
        def act():
            if self.launcher.stopping.is_set():
                return None, "Перемикач зупиняється"
            tree = self.launcher.checked_tree()
            if target_window(tree, row) is None:
                rows, _ = self.snapshot()
                return rows, "Вікно вже недоступне"
            if close_window:
                if not self.launcher.command(f"[con_id={int(row['conId'])}] kill"):
                    rows, _ = self.snapshot()
                    return rows, "Закриття не підтверджено"
                return self.wait_for_close(row)
            if not self.launcher._focus_app(f"[con_id={int(row['conId'])}] focus"):
                return None, "Перехід не підтверджено"
            return None, ""
        if close_window:
            self.submit(act)
        else:
            self._close(restore=False)
            def focus():
                if self.launcher.stopping.is_set():
                    return
                self.launcher.clear_power_menu()
                _, error = act()
                if error:
                    self.launcher.log("Перемикач: перехід до вікна не підтверджено")
            self.executor.submit(focus)

    def wait_for_close(self, row):
        # A Wayland close is a request. Keep the row busy until it unmaps
        # or until the short wait for a client confirmation has elapsed.
        for _ in range(4):
            if self.launcher.stopping.is_set():
                return None, ""
            self.launcher.sleep(.2)
            tree = self.launcher.checked_tree()
            if tree is None:
                return None, "Вікна недоступні"
            if target_window(tree, row) is None:
                break
        return switcher_rows(tree, self.programs), ""

    @Slot(object, int)
    def completed(self, future, generation):
        if self.stopped or generation != self.generation or not self._opened:
            return
        self._busy = False
        try:
            rows, self._error = future.result()
        except Exception:
            rows, self._error = None, "Вікна недоступні"
        if rows is not None:
            self._rows = rows
        self.changed.emit()

    @Slot()
    def stop(self):
        self.stopped = True
        self._close(restore=False)
