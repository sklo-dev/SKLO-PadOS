# SPDX-License-Identifier: GPL-2.0-or-later
"""Optional same-engine windows; no global change of Qt shell integration."""
import os
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QLibraryInfo, QPluginLoader, QUrl
from PySide6.QtQml import QQmlComponent


def has_layer_plugin():
    """Fail closed if the Qt Wayland layer-shell integration is not installed."""
    paths = set(QCoreApplication.libraryPaths())
    paths.add(QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
    for directory in paths:
        for path in (Path(directory)/"wayland-shell-integration").glob("*.so"):
            keys = QPluginLoader(str(path)).metaData().get("MetaData", {}).get("Keys", [])
            if "layer-shell" in keys:
                return True
    return False


class LayerSurfaces:
    """Own only three windows: status, shared modal, and passive volume."""
    def __init__(self, view, *, component_path=None, log=print):
        self.view = view
        self.host = view.rootObject()
        self.windows = []
        self.log = log
        self.component = QQmlComponent(view.engine(), QUrl.fromLocalFile(str(
            component_path or Path(__file__).parent/"qml/LayerSurface.qml")))
        if not self.component.isReady():
            self.log("Layer-shell: модуль/адаптер недоступний; звичайна оболонка")
            return
        try:
            for kind in ("status", "modal", "volume"):
                window = self.component.createWithInitialProperties(
                    {"host": self.host, "kind": kind, "screen": view.screen()})
                if window is None:
                    raise RuntimeError("surface")
                self.windows.append(window)
            self.host.setProperty("layered", True)
            for window in self.windows:
                window.setProperty("armed", True)
        except (RuntimeError, TypeError, ValueError):
            self.close()
            self.log("Layer-shell: не створено поверхні; звичайна оболонка")

    @property
    def enabled(self):
        return len(self.windows) == 3

    def close(self):
        for window in self.windows:
            window.setProperty("armed", False)
            window.close()
            window.deleteLater()
        self.windows.clear()
        self.host.setProperty("layered", False)


def create_layers(view, platform, *, log=print):
    if not platform.startswith("wayland") or os.environ.get("SKLO_LAYER_SHELL") == "0":
        return None
    if not has_layer_plugin():
        log("Layer-shell: немає плагіна Wayland; звичайна оболонка")
        return None
    surfaces = LayerSurfaces(view, log=log)
    return surfaces if surfaces.enabled else None
