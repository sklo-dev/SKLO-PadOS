# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional same-engine windows and their lifetimes."""
import os
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl
from PySide6.QtQml import QQmlComponent


class LayerSurfaces:
    """Keep the status window and create transient windows only on demand."""

    def __init__(self, view, *, component_path=None, log=print):
        self.view = view
        self.host = view.rootObject()
        self.windows = {}
        self.log = log
        self.closed = False
        self.signals = []
        self.timer = QTimer(view)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.sync)
        self.component = QQmlComponent(view.engine(), QUrl.fromLocalFile(str(
            component_path or Path(__file__).parent / "qml/LayerSurface.qml")))
        if not self.component.isReady():
            self.log("Layer-shell: модуль/адаптер недоступний; звичайна оболонка")
            self.close()
            return

        self.controller = self.host.property("settingsModel")
        try:
            self.open_window("status")
            for signal in (self.host.shadeOpenChanged, self.controller.desktopChanged,
                           self.host.bannerWantedChanged, self.host.switcherOpenChanged,
                           self.host.dockOverlayOpenChanged, self.host.alarmWantedChanged,
                           self.host.screenshotFlashWantedChanged, self.host.screenshotThumbWantedChanged):
                signal.connect(self.schedule)
                self.signals.append(signal)
            keyboard = self.host.property("externalKeyboard")
            if keyboard is not None:
                keyboard.changed.connect(self.schedule)
                self.signals.append(keyboard.changed)
            self.host.setProperty("layered", True)
            self.sync()
        except Exception:
            self.close()
            raise

    @property
    def enabled(self):
        return "status" in self.windows

    def schedule(self):
        if not self.closed:
            self.timer.start(0)

    def sync(self):
        if self.closed:
            return
        try:
            alarm_open = self.host.property("alarmWanted")
            power_open = self.controller.menuOpen
            switcher_open = self.host.property("switcherOpen")
            keyboard = self.host.property("externalKeyboard")
            for kind, wanted in (
                ("modal", alarm_open or power_open or switcher_open or self.host.property("shadeOpen") or self.host.property("dockOverlayOpen")),
                ("volume", self.controller.popup and not alarm_open and not power_open and not switcher_open),
                ("banner", self.host.property("bannerWanted")),
                ("flash", self.host.property("screenshotFlashWanted")),
                ("screenshot", self.host.property("screenshotThumbWanted")),
                ("keyboard", keyboard is not None and keyboard.visible and not self.host.property("oskBlocked") and not self.host.property("homeWorkspace")),
            ):
                if wanted and kind not in self.windows:
                    self.open_window(kind)
                elif not wanted and kind in self.windows:
                    self.close_window(kind)
        except Exception as error:
            self.log(f"Layer-shell: помилка поверхні ({type(error).__name__}); звичайна оболонка")
            self.close()

    def open_window(self, kind):
        window = self.component.createWithInitialProperties(
            {"host": self.host, "kind": kind, "screen": self.view.screen()})
        if window is None:
            raise RuntimeError(f"Layer-shell: {kind}")
        self.windows[kind] = window
        window.setProperty("armed", True)

    def close_window(self, kind):
        window = self.windows.pop(kind)
        try:
            window.setProperty("armed", False)
            window.close()
        finally:
            window.deleteLater()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            for kind in tuple(self.windows):
                try:
                    self.close_window(kind)
                except Exception as error:
                    self.log(f"Layer-shell: помилка закриття {kind} ({type(error).__name__})")
            self.timer.stop()
            self.timer.deleteLater()
            for signal in self.signals:
                signal.disconnect(self.schedule)
            self.signals.clear()
        finally:
            try:
                self.component.deleteLater()
            finally:
                self.host.setProperty("layered", False)


def create_layers(view, platform, *, log=print):
    if not platform.startswith("wayland") or os.environ.get("SKLO_LAYER_SHELL") != "1":
        return None
    # KDE applies the role through the QML attached type on each window.
    surfaces = LayerSurfaces(view, log=log)
    return surfaces if surfaces.enabled else None
