# SPDX-License-Identifier: GPL-2.0-or-later
"""Measure Home/Apps transitions in the 1536×2048 Qt software renderer."""
import argparse
import json
import math
import os
from pathlib import Path
import statistics
import sys
import time


def summary(values):
    ordered = sorted(values)
    if not ordered:
        return {}
    return {"count": len(ordered), "median_ms": round(statistics.median(ordered), 2),
            "p95_ms": round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2),
            "max_ms": round(ordered[-1], 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shell-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--tone", choices=("day", "night"), default="night")
    parser.add_argument("--cycles", type=int, default=8)
    parser.add_argument("--ablation", choices=("no-background", "no-app-animation"))
    args = parser.parse_args()
    if args.cycles < 1:
        parser.error("--cycles must be positive")
    shell = args.shell_root.resolve()
    sys.path.insert(0, str(shell))
    os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                      QT_SCALE_FACTOR="1", QML_DISABLE_DISK_CACHE="1",
                      QSG_RENDER_LOOP="basic", QSG_RENDER_TIMING="1")
    os.environ.pop("QT_SCREEN_SCALE_FACTORS", None)
    os.environ.pop("QT_FONT_DPI", None)

    from PySide6.QtCore import QTimer, QUrl, Qt, qVersion
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView
    from main import load_config
    from settings_model import SettingsModel

    app = QGuiApplication([])
    view = QQuickView()
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.resize(1536, 2048)
    controller = SettingsModel(view, fixture=True)
    view.setInitialProperties({
        "settings": load_config(shell/"tests/full-tiles.json"), "settingsModel": controller,
        "asyncAssets": False,
        "live": {"clock": "12:34", "date": "Понеділок, 7 грудня", "tone": args.tone,
                 "battery": {"state": "battery", "percent": 84, "severity": "normal"},
                 "wifi": {"state": "up", "arcs": 3}, "bluetooth": "on"},
    })
    warnings = []
    view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(shell/"qml/Main.qml")))
    if view.status() != QQuickView.Status.Ready:
        raise RuntimeError(view.errors())
    root = view.rootObject()
    apps = root.findChild(type(root), "appsPanel")
    clock = root.findChild(type(root), "clockTransform")
    status_clock = root.findChild(type(root), "statusClock")
    if args.ablation == "no-background":
        root.findChild(type(root), "nativeBackground").setVisible(False)
    if args.ablation == "no-app-animation":
        apps.setProperty("animate", False)

    step = 0
    current = None
    data = {"home_to_apps": [], "apps_to_home": []}
    started_render = 0
    timer = QTimer(view)
    timer.setSingleShot(True)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.setInterval(350)

    def before_render():
        nonlocal started_render
        started_render = time.perf_counter_ns()

    def after_render():
        if current is not None:
            current["render"].append((time.perf_counter_ns() - started_render) / 1e6)

    def swapped():
        if current is not None:
            elapsed = (time.perf_counter_ns() - current["start"]) / 1e6
            current["swaps"].append(elapsed)
            search_opacity = apps.property("searchOpacity")
            opacity = apps.opacity() if search_opacity is None else search_opacity
            settled = (opacity == 1 and status_clock.isVisible()) if current["opening"] else (
                opacity == 0 and clock.scale() == 1)
            if settled and "settled" not in current:
                current["settled"] = elapsed

    def flip():
        nonlocal step, current
        if step >= 2 * (args.cycles + 2):
            app.quit()
            return
        opening = step % 2 == 0
        current = None
        if step >= 4:
            current = {"start": time.perf_counter_ns(), "render": [], "swaps": [], "opening": opening}
            data["home_to_apps" if opening else "apps_to_home"].append(current)
        root.setProperty("screenName", "apps" if opening else "home")
        step += 1
        timer.start()

    view.beforeRendering.connect(before_render)
    view.afterRendering.connect(after_render)
    view.frameSwapped.connect(swapped)
    view.show()
    timer.timeout.connect(flip)
    timer.start()
    try:
        app.exec()
        if warnings or any("settled" not in row or not row["render"] for runs in data.values() for row in runs):
            raise RuntimeError(warnings or "missing render or swap samples")
        print(json.dumps({"qt": qVersion(), "tone": args.tone, "ablation": args.ablation,
                          "cycles": args.cycles, "directions": {
            name: {"render": summary([v for row in runs for v in row["render"]]),
                   "first_swap": summary([row["swaps"][0] for row in runs]),
                   "settled_swap": summary([row["settled"] for row in runs]),
                   "swap_interval": summary([b - a for row in runs for a, b in zip(row["swaps"], row["swaps"][1:])]),
                   "frames_per_transition": [len(row["swaps"]) for row in runs]}
            for name, runs in data.items()}}, ensure_ascii=False))
    finally:
        controller.stop()
        view.close()


if __name__ == "__main__":
    main()
