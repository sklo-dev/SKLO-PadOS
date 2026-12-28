# SPDX-License-Identifier: GPL-2.0-or-later
"""055 → 3б: sklo-vault знову вбудована програма; старі записи читаються без запису."""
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
    def test_vault_identity_is_builtin_again_and_loading_never_writes(self):
        config = load_config(SHELL / "tests/legacy-shell.json")
        legacy = dict(config["apps"][0], name="Сховище", app_id="sklo-vault")
        config["apps"].append(legacy)
        config["dock"]["apps"].append(legacy)
        config = external_settings(config)
        self.assertNotIn("sklo-vault", RETIRED_IDS)
        self.assertIn("sklo-vault", BUILTIN_IDS)
        # Зовнішня команда під зарезервованим id не стає ні програмою, ні кнопкою.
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
                self.assertEqual(dock.pins,["sklo-vault","sklo-notes"])
                self.assertEqual(history.ids,["sklo-vault","sklo-timer"])
                history.flush()
            self.assertEqual(before,[(p.read_bytes(),p.stat().st_mtime_ns) for p in (pins,recent)])
            # У Dock і нещодавніх — лише назва й значок плитки, нічого з бази.
            model=decorated_dock(dock.effective(),[],builtin_tiles=TILES,recent_ids=history.ids)
            row=next(x for x in model["items"] if x["app_id"]=="sklo-vault")
            self.assertEqual(row["name"],"Паролі й ключі")
            self.assertIn("sklo-vault",app_menus(dock.effective(),[],builtin_tiles=TILES))


if __name__=="__main__":unittest.main()
