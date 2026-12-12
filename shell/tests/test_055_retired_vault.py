# SPDX-License-Identifier: GPL-2.0-or-later
"""055: retired vault identity is invisible and loading it never writes."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from builtin_programs import TILES, BUILTIN_IDS, RETIRED_IDS
from dock_model import decorated_dock, app_menus
from main import external_settings, load_config
from recent_apps import RecentApps
from user_dock import UserDock

SHELL = Path(__file__).resolve().parents[1]


class RetiredVaultTests(unittest.TestCase):
    def test_retired_catalog_and_legacy_files_without_write(self):
        config = load_config(SHELL / "config/shell.example.json")
        legacy = dict(config["apps"][0], name="Сховище", app_id="sklo-vault")
        config["apps"].append(legacy)
        config["dock"]["apps"].append(legacy)
        config = external_settings(config)
        self.assertIn("sklo-vault", RETIRED_IDS)
        self.assertNotIn("sklo-vault", BUILTIN_IDS)
        self.assertNotIn("sklo-vault", [x["app_id"] for x in config["apps"]+config["dock"]["apps"]])
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)/"sklo-shell"
            directory.mkdir(mode=0o700)
            pins = directory/"user.json"
            recent = directory/"recent.json"
            pins.write_text(json.dumps({"pinned":["sklo-vault","sklo-notes"]}))
            recent.write_text(json.dumps({"recent":["sklo-vault","sklo-timer"]}))
            for path in (pins,recent):path.chmod(0o600)
            before = [(p.read_bytes(),p.stat().st_mtime_ns) for p in (pins,recent)]
            with patch("recent_apps.os.replace",side_effect=AssertionError("unexpected write")):
                dock = UserDock(config,pins,builtin_tiles=TILES,log=self.fail)
                history = RecentApps(dock.by_id,recent,log=self.fail)
                self.assertEqual(dock.pins,["sklo-notes"])
                self.assertEqual(history.ids,["sklo-timer"])
                self.assertFalse(dock.toggle("sklo-vault"))
                self.assertFalse(history.note("sklo-vault"))
                history.flush()
            self.assertEqual(before,[(p.read_bytes(),p.stat().st_mtime_ns) for p in (pins,recent)])
            model=decorated_dock(dock.effective(),[],builtin_tiles=TILES,recent_ids=history.ids)
            self.assertEqual([x["app_id"] for x in model["items"]],["sklo-notes","sklo-timer"])
            self.assertNotIn("sklo-vault",app_menus(dock.effective(),[],builtin_tiles=TILES))


if __name__=="__main__":unittest.main()
