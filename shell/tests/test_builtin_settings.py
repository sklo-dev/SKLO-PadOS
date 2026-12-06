# SPDX-License-Identifier: GPL-2.0-or-later
"""Reserved settings identity cannot enter the external launcher or Dock."""
import copy
from pathlib import Path
import unittest
from main import external_settings, load_config

SHELL=Path(__file__).resolve().parents[1]


class BuiltinSettingsTests(unittest.TestCase):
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

    def test_normal_apps_and_gear_art_remain(self):
        config=load_config(SHELL/"config/shell.example.json")
        config["apps"][0]["icon"]="gear"
        self.assertEqual(external_settings(config),config)
