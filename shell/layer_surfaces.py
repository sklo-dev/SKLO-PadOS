# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional same-engine windows and their lifetimes."""
from collections.abc import Mapping
import os
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QLibraryInfo, QPluginLoader, QTimer, QUrl
from PySide6.QtQml import QQmlComponent


def has_layer_plugin():
    """Find a Qt Wayland shell integration with the layer-shell plugin key."""
    try:
        paths = QCoreApplication.libraryPaths()
        default_path = QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath)
    except OSError:
        return False
    if not isinstance(paths, (list, tuple)):
        paths = ()
    for directory in (*paths, default_path):
        if not isinstance(directory, (str, os.PathLike)) or not directory:
            continue
        try:
            for path in (Path(directory) / "wayland-shell-integration").glob("*.so"):
                try:
                    metadata = QPluginLoader(str(path)).metaData()
                except OSError:
                    continue
                plugin = metadata.get("MetaData") if isinstance(metadata, Mapping) else None
                keys = plugin.get("Keys") if isinstance(plugin, Mapping) else None
                if isinstance(keys, (list, tuple)) and "layer-shell" in keys:
                    return True
        except (OSError, TypeError, ValueError):
            continue
    return False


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
            for signal in (self.host.shadeOpenChanged, self.controller.desktopChanged):
                signal.connect(self.schedule)
                self.signals.append(signal)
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
            power_open = self.controller.menuOpen
            for kind, wanted in (
                ("modal", power_open or self.host.property("shadeOpen")),
                ("volume", self.controller.popup and not power_open),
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
        self.timer.stop()
        self.timer.deleteLater()
        for signal in self.signals:
            signal.disconnect(self.schedule)
        self.signals.clear()
        for kind in tuple(self.windows):
            self.close_window(kind)
        self.host.setProperty("layered", False)


def create_layers(view, platform, *, log=print):
    if not platform.startswith("wayland") or os.environ.get("SKLO_LAYER_SHELL") != "1":
        return None
    if not has_layer_plugin():
        log("Layer-shell: немає плагіна Wayland; звичайна оболонка")
        return None
    # Qt 6.8 selects the global integration before the first window. Confirm
    # the 6.3.4 per-window roles before letting this path map any layer window.
    log("Layer-shell: ролі Wayland для KDE 6.3.4 ще не підтверджено; звичайна оболонка")
    return None
