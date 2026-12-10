# SPDX-License-Identifier: GPL-2.0-or-later
"""038a: trusted in-process pins and catalog actions independent of Qt."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from builtin_programs import TILES
from dock_model import app_menus, decorated_dock
from main import connect_shell_keyboard
from user_dock import UserDock

SHELL = Path(__file__).resolve().parents[1]
CONFIG = json.loads((SHELL / "config/shell.example.json").read_text())


class HoldTests(unittest.TestCase):
    def test_shell_keyboard_request_from_apps(self):
        state = dict(screenName="apps", oskBlocked=False, homeWorkspace=True)
        root = Mock()
        root.property.side_effect = state.__getitem__
        observer = Mock(stopped=False, osk_blocked=False)
        launcher = Mock()
        launcher.stopping.is_set.return_value = False
        launcher.confirmed_home.return_value = True
        executor = Mock()
        executor.submit.side_effect = lambda job: job()
        connect_shell_keyboard(root, observer, launcher, executor)
        request = root.showKeyboardRequested.connect.call_args.args[0]

        request()
        launcher.keyboard.assert_called_once_with(True)
        executor.submit.reset_mock()
        for overrides in (dict(screenName="home"), dict(oskBlocked=True), dict(homeWorkspace=False)):
            with self.subTest(**overrides), patch.dict(state, overrides):
                request()
                executor.submit.assert_not_called()

    def test_local_keyboard_does_not_wire_legacy_osk(self):
        import ast
        tree=ast.parse((SHELL/"main.py").read_text())
        run=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="run_qt")
        self.assertFalse(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name)
                             and n.func.id=="connect_shell_keyboard" for n in ast.walk(run)))
        for path in (SHELL/"qml").rglob("*.qml"):
            source=path.read_text()
            self.assertNotRegex(source,r"\bQt\.inputMethod\.show\s*\(",path.name)
            self.assertNotRegex(source,r"\.showKeyboardRequested\s*\(",path.name)

    def test_builtin_pins_are_atomic_and_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sklo-shell/user.json"
            dock = UserDock(CONFIG, path, builtin_tiles=TILES)
            self.assertTrue(dock.toggle("sklo-notes"))
            old = path.read_bytes()
            with patch("user_dock.os.replace", side_effect=OSError("test")):
                self.assertFalse(dock.toggle("sklo-notes"))
            self.assertEqual(path.read_bytes(), old)
            self.assertIn("sklo-notes", dock.pins)
            self.assertEqual(UserDock(CONFIG, path, builtin_tiles=TILES).pins, dock.pins)
            self.assertNotIn("sklo-notes", [a["app_id"] for a in dock.effective()["apps"]])
            for tile in TILES:
                if len(dock.pins) == 5:
                    break
                if tile["app_id"] not in dock.pins:
                    self.assertTrue(dock.toggle(tile["app_id"]))
            self.assertEqual(len(dock.pins), 5)
            unpinned = next(t["app_id"] for t in TILES if t["app_id"] not in dock.pins)
            before = path.read_bytes()
            self.assertFalse(dock.toggle(unpinned))
            self.assertFalse(dock.toggle("unknown"))
            self.assertEqual(path.read_bytes(), before)
            cfg = dock.effective()
            menus = app_menus(cfg, [], builtin_tiles=TILES)
            pin = next(r for r in menus[unpinned]["menu"] if r["action"] == "pin")
            self.assertFalse(pin["enabled"])
            tile = next(t for t in decorated_dock(cfg, [], builtin_tiles=TILES,
                        include_open=True)["items"] if t["app_id"] == "sklo-notes")
            self.assertEqual(tile["menu"], menus["sklo-notes"]["menu"])
            self.assertTrue(dock.toggle("sklo-notes"))
            self.assertNotIn("sklo-notes", json.loads(path.read_text())["pinned"])

    def test_running_app_beyond_dock_capacity_has_catalog_menu(self):
        config = json.loads(json.dumps(CONFIG))
        config["apps"].append(dict(config["apps"][0], app_id="other"))
        config["dock"]["apps"] = config["apps"][:2] + list(TILES[:3])
        menus = app_menus(config, ["other"], builtin_tiles=TILES)
        rows = menus["other"]["menu"]
        self.assertEqual([r["action"] for r in rows], ["open", "pin", "close"])
        self.assertFalse(rows[1]["enabled"])


if __name__ == "__main__":
    unittest.main()
