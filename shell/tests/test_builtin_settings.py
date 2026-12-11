# SPDX-License-Identifier: GPL-2.0-or-later
"""Reserved settings identity cannot enter the external launcher or Dock."""
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
from launcher import installed_settings
from main import external_settings, load_config, run_qt
from user_dock import UserDock

SHELL=Path(__file__).resolve().parents[1]


class BuiltinSettingsTests(unittest.TestCase):
    def test_run_qt_stops_settings_when_exec_raises_in_both_modes(self):
        config = load_config(SHELL / "config/shell.example.json")
        for screenshot in (None, Path("unused.png")):
            with self.subTest(screenshot=screenshot):
                app = MagicMock()
                app.exec.side_effect = KeyboardInterrupt
                view = MagicMock()
                quick_view = MagicMock(return_value=view)
                view.status.return_value = quick_view.Status.Ready
                settings = MagicMock()
                poller_class = MagicMock()
                attach_keyboard = MagicMock()

                def create_app(argv):
                    self.assertNotIn("QT_WAYLAND_SHELL_INTEGRATION", os.environ)
                    return app

                modules = {
                    "PySide6.QtCore": MagicMock(),
                    "PySide6.QtGui": SimpleNamespace(
                        QGuiApplication=create_app,
                        QFontDatabase=SimpleNamespace(families=lambda: [config["font"]]),
                    ),
                    "PySide6.QtQuick": SimpleNamespace(QQuickView=quick_view),
                    "polling": SimpleNamespace(SourcePoller=poller_class),
                    # KeyboardBridge itself is covered by real Qt smoke tests.
                    "keyboard_bridge": SimpleNamespace(attach_keyboard=attach_keyboard),
                    "desktop_runtime": SimpleNamespace(DesktopRuntime=MagicMock()),
                    "settings_model": SimpleNamespace(SettingsModel=MagicMock(return_value=settings)),
                }
                env = {"QT_WAYLAND_SHELL_INTEGRATION": "layer-shell", "SKLO_LAYER_SHELL": "1"}
                with patch.dict(sys.modules, modules), patch.dict(os.environ, env):
                    with self.assertRaises(KeyboardInterrupt):
                        run_qt(config, "settings", screenshot, fake_root=SHELL)
                attach_keyboard.assert_called_once_with(view, home=None)
                self.assertIs(view.setInitialProperties.call_args.args[0]["keyboardBridge"],attach_keyboard.return_value)
                app.exec.assert_called_once_with()
                settings.stop.assert_called_once_with()
                readers = poller_class.call_args.args[0]
                self.assertEqual(set(readers), {"battery", "wifi", "bluetooth", "ambient_lux"})
                self.assertEqual(readers["ambient_lux"].__name__, "ambient_lux")

    def test_legacy_and_reserved_settings_removed_without_mutating_config(self):
        config=load_config(SHELL/"tests/full-tiles.json")
        legacy=copy.deepcopy(config["apps"][-1])
        config["dock"]["apps"]=[legacy]
        config["apps"].append(dict(legacy, name="Інша назва", app_id="sklo-settings"))
        before=copy.deepcopy(config)
        result=external_settings(config)
        self.assertEqual(config,before)
        self.assertEqual(result["apps"],before["apps"][:-2])
        self.assertEqual(result["dock"]["apps"],[])

    def test_normalized_name_removed_from_external_apps_and_dock(self):
        config=load_config(SHELL/"config/shell.example.json")
        legacy=dict(config["apps"][0], name=" нАлАшТуВаНнЯ ", app_id="legacy-settings")
        config["apps"].insert(1,legacy)
        config["dock"]["apps"].append(legacy)
        result=external_settings(config)
        self.assertEqual(result["apps"],[config["apps"][0],config["apps"][2]])
        self.assertEqual(result["dock"]["apps"],config["dock"]["apps"][:-1])

    def test_user_dock_discards_saved_settings_pins(self):
        config=load_config(SHELL/"config/shell.example.json")
        app=config["apps"][0]
        reserved=["sklo-settings","design-Налаштування"]
        config["apps"].extend(dict(app,app_id=app_id) for app_id in reserved)
        installed=installed_settings(external_settings(config),which=lambda command: command)
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/"user.json"
            path.write_text(json.dumps({"pinned":[reserved[0],app["app_id"],reserved[1]]}))
            path.chmod(0o600)
            dock=UserDock(installed,path,log=self.fail)
            self.assertEqual(dock.pins,[app["app_id"]])
            self.assertEqual(dock.effective()["dock"]["apps"],[config["dock"]["apps"][0]])

    def test_retired_clock_filtered_from_saved_apps_dock_and_pins(self):
        config = load_config(SHELL / "config/shell.example.json")
        first, second = config["apps"]
        retired = dict(first, name="Годинник", app_id="sklo-clock", command=["old-clock"])
        config["apps"].append(retired)
        config["dock"]["apps"].insert(1, retired)
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "shell.json"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            filtered = external_settings(load_config(config_path))
            self.assertEqual(filtered["apps"], [first, second])
            self.assertEqual(filtered["dock"]["apps"], [config["dock"]["apps"][0], config["dock"]["apps"][2]])

            path = Path(directory) / "user.json"
            pins = [second["app_id"], retired["app_id"], first["app_id"]]
            saved_pins = json.dumps({"pinned": pins})
            path.write_text(saved_pins, encoding="utf-8")
            path.chmod(0o600)
            installed = installed_settings(filtered, which=lambda command: command)
            dock = UserDock(installed, path, log=self.fail)
            self.assertEqual(dock.pins, [second["app_id"], first["app_id"]])
            self.assertEqual([app["app_id"] for app in dock.effective()["dock"]["apps"]], dock.pins)
            self.assertEqual(path.read_text(encoding="utf-8"), saved_pins)

    def test_normal_apps_and_gear_art_remain(self):
        config=load_config(SHELL/"config/shell.example.json")
        config["apps"][0]["icon"]="gear"
        self.assertEqual(external_settings(config),config)
