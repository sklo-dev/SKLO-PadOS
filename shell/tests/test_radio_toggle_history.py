# SPDX-License-Identifier: GPL-2.0-or-later
"""Trace independent radio controls through real QML input and worker refreshes."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest


SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import sys
import time
from threading import Event

from PySide6.QtCore import QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest

from main import HERE, load_config
from rfkill_model import RadioError
from settings_model import SettingsModel, fixture_state


class Bus:
    def watch(self, callback): pass
    def unwatch(self): pass
    def stop(self): pass


class Radio:
    def __init__(self):
        self.state = fixture_state()["radio"]
        self.write_started = Event()
        self.release_write = Event()
        self.fail_next_read = False
        self.fail_after_write = False
        self.fail_every_read = False
        self.failed_reads = 0
        self.read_times = []

    def snapshot(self):
        self.read_times.append(time.monotonic())
        if self.fail_next_read or self.fail_every_read:
            self.fail_next_read = False
            self.failed_reads += 1
            raise RadioError("synthetic read failure")
        return dict(self.state)

    def set_radio(self, kind, value):
        assert kind in ("bluetooth", "wlan")
        key = "wifi" if kind == "wlan" else kind
        self.write_started.set()
        assert self.release_write.wait(4)
        self.state[key] = value
        self.fail_next_read = self.fail_after_write


def wait(predicate):
    deadline = time.monotonic() + 4
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert predicate(), "deadline"


surface = sys.argv[1]
app = QGuiApplication([])
view = QQuickView()
view.resize(768, 1024)
radio = Radio()
controller = SettingsModel(view, radio=radio, bus=Bus())
live = {"clock": "12:34", "tone": "night", "bluetooth": "on",
        "battery": {"state": "battery", "percent": 84, "severity": "normal"},
        "wifi": {"state": "up", "arcs": 3}}
view.setInitialProperties({"settings": load_config(HERE/"config/shell.example.json"), "live": live,
                           "screenName": "settings" if surface == "settings" else "home",
                           "settingsModel": controller, "asyncAssets": False})
warnings = []
view.engine().warnings.connect(lambda errors: warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status() == QQuickView.Status.Ready, view.errors()
root = view.rootObject()
view.show()
if surface == "shade":
    root.setProperty("shadeOpen", True)


def named(parent, name):
    if parent.objectName() == name:
        return parent
    for child in parent.childItems():
        found = named(child, name)
        if found is not None:
            return found


def parts(key):
    if surface == "shade":
        tile = named(root, "shadeTile-" + key)
        return tile, tile, tile, tile
    row = named(root, "settingRow-" + key)
    toggle = named(row, "settingToggle-" + key)
    track = toggle.childItems()[0]
    return row, toggle, track, track.childItems()[0]


def sample(parts):
    row, toggle, track, thumb = parts
    state = row.property("radioOn") if surface == "shade" else row.property("spec").toVariant()["toggle"]
    return state, thumb.x(), track.property("color").name(), toggle.opacity()


def exercise(target_key, value, fail):
    radio.state.update(bluetooth=not value, wifi=not value)
    controller.refresh()
    wait(lambda: controller._future is None and controller.data["radio"]["bluetooth"] == (not value)
                 and controller.data["radio"]["wifi"] == (not value))
    keys = ("wifi", "bluetooth") if surface == "shade" else ("airplane", "wifi", "bluetooth")
    controls = {key: parts(key) for key in keys}
    histories = {key: [] for key in keys}
    snapshots = []
    frames = []
    connections = []

    def record(key, trigger, controls_for_key):
        histories[key].append((trigger, sample(controls_for_key)))

    def snapshot():
        snapshots.append(tuple(controller.data["radio"][key] for key in keys))

    def frame():
        frames.append(controller.busy)
        for key in keys:
            record(key, "frame", parts(key))

    def watch(signal, callback):
        signal.connect(callback)
        connections.append((signal, callback))

    watch(view.frameSwapped, frame)
    watch(controller.dataChanged, snapshot)
    snapshot()
    for key, items in controls.items():
        row, toggle, track, thumb = items
        record(key, "initial", items)
        state_changed = row.radioOnChanged if surface == "shade" else row.specChanged
        for signal, label in ((state_changed, "state"), (thumb.xChanged, "x"),
                              (track.colorChanged, "color"), (toggle.opacityChanged, "opacity")):
            watch(signal, lambda key=key, label=label, items=items: record(key, label, items))

    def render_frame():
        assert not view.grabWindow().isNull()
        frame()

    radio.write_started.clear()
    radio.release_write.clear()
    radio.fail_after_write = fail
    failed_before = radio.failed_reads
    unconfirmed_state = None
    try:
        render_frame()
        _, target, _, _ = controls[target_key]
        point = target.mapToItem(root, QPointF(target.width()/2, target.height()/2)).toPoint()
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
        wait(lambda: radio.write_started.is_set() and controller.busy)
        render_frame()
        radio.release_write.set()
        wait(lambda: not controller.busy)
        render_frame()
        if fail:
            assert radio.failed_reads == failed_before + 1 and not controller.radioError
            assert controller._radio_retry.isActive() and controller._radio_retry.interval() == 400
            unconfirmed_state = sample(parts(target_key))[0]
            wait(lambda: controller.data["radio"][target_key] == value)
            assert radio.read_times[-1] - radio.read_times[-2] >= .3
            assert not controller._radio_retry.isActive()
            render_frame()
    finally:
        radio.release_write.set()
        for signal, callback in reversed(connections):
            signal.disconnect(callback)

    assert True in frames and False in frames
    for i, key in enumerate(keys):
        assert parts(key)[0] is controls[key][0], (key, "delegate replaced")
        history = histories[key]
        initial = history[0][1]
        if key == target_key:
            states = [state[0] for _, state in history]
            assert states[0] == (not value) and states[-1] == value, history
            assert states == sorted(states, reverse=not value), history
        else:
            assert all(state[:2] == initial[:2] for _, state in history), (key, value, fail, history)
            assert all(row[i] == initial[0] for row in snapshots), (key, snapshots)
    for key in set(keys) - {target_key}:
        history = histories[key]
        assert all(state == history[0][1] for _, state in history), (key, value, fail, history)
    if fail:
        assert unconfirmed_state == (not value)


def exercise_persistent_failure():
    keys = ("airplane", "wifi", "bluetooth")
    error_label = named(root, "shadeError" if surface == "shade" else "settingsError")
    available = controller.data["radio"]
    failure_count = radio.failed_reads
    radio.fail_every_read = True
    controller.refresh()
    wait(controller._radio_retry.isActive)
    assert controller.data["radio"] == available and not error_label.property("text")
    wait(lambda: bool(controller.radioError))
    assert radio.failed_reads == failure_count + 2
    assert all(not controller.data["radio"][key+"Available"] for key in keys)
    assert error_label.isVisible() and error_label.property("text") == controller.radioError
    for key in (keys[1:] if surface == "shade" else keys):
        assert not parts(key)[1].isEnabled()
    assert not controller._radio_retry.isActive()
    radio.fail_every_read = False
    controller.refresh()
    wait(lambda: not controller.radioError)
    assert controller.data["radio"] == available
    assert not error_label.property("text")


try:
    wait(lambda: controller._future is None and controller.data["radio"]["wifi"])
    for target in (("wifi", "bluetooth") if surface == "shade" else ("bluetooth",)):
        for fail in (False, True):
            for enabled in (False, True):
                exercise(target, enabled, fail)
    exercise_persistent_failure()
    assert not warnings, warnings
finally:
    radio.release_write.set()
    controller.stop()
    view.close()
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class RadioToggleHistoryTests(unittest.TestCase):
    def check_surface(self, surface):
        result = subprocess.run(
            [sys.executable, "-c", SCRIPT, surface], cwd=SHELL,
            env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
                 "QT_SCALE_FACTOR": "1", "QML_DISABLE_DISK_CACHE": "1"},
            capture_output=True, text=True, timeout=40,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_settings_switch_state_and_thumb_never_follow_other_radio(self):
        self.check_surface("settings")

    def test_shade_tile_state_and_color_never_follow_other_radio(self):
        self.check_surface("shade")
