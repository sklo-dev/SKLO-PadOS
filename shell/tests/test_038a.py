# SPDX-License-Identifier: GPL-2.0-or-later
"""038a: trusted in-process pins and catalog actions independent of Qt."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from builtin_programs import TILES
from dock_model import app_menus, decorated_dock
from user_dock import UserDock

SHELL = Path(__file__).resolve().parents[1]
CONFIG = json.loads((SHELL / "config/shell.example.json").read_text())


class HoldTests(unittest.TestCase):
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
