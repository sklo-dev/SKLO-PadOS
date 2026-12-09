# SPDX-License-Identifier: GPL-2.0-or-later
"""Validation tests, no Qt required."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))
from main import ConfigError, load_config, validate_config, main, parser


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.example = json.loads((SHELL / "config/shell.example.json").read_text())

    def invalid(self, change, message):
        value = copy.deepcopy(self.example)
        change(value)
        with self.assertRaisesRegex(ConfigError, message):
            validate_config(value)

    def test_example(self):
        self.assertEqual(validate_config(self.example), self.example)

    def test_chrome_popups_default_and_opt_out(self):
        config = dict(self.example)
        del config["chrome_popups"]
        self.assertIs(validate_config(config)["chrome_popups"], True)
        self.assertIs(validate_config(dict(config, chrome_popups=False))["chrome_popups"], False)
        self.invalid(lambda config: config.update(chrome_popups=1), "chrome_popups")

    def test_terminal_in_dock_accepts_boolean_and_is_optional(self):
        config = dict(self.example)
        del config["terminal_in_dock"]
        self.assertNotIn("terminal_in_dock", validate_config(config))
        for value in (True, False):
            self.assertIs(validate_config(dict(config, terminal_in_dock=value))["terminal_in_dock"], value)
        self.invalid(lambda config: config.update(terminal_in_dock=1), "terminal_in_dock")

    def test_qterminal_workspace_cannot_collide_after_display_rename(self):
        self.invalid(lambda config: config["apps"][1].update(name="Термінал"),
                     "назви робочих просторів мають бути різними")

    def test_missing_field(self):
        self.invalid(lambda c: c.pop("font"), "відсутнє поле font")

    def test_legacy_config_defaults(self):
        value = copy.deepcopy(self.example)
        for key in ("renderer", "tone", "day_lux", "night_lux", "hold_s"):
            value.pop(key)
        value.update(clock="15:57", date="Вівторок, 1 грудня", batteryPercent=84)
        result = validate_config(value)
        for key in ("renderer", "tone", "day_lux", "night_lux", "hold_s"):
            self.assertEqual(result[key], self.example[key])

    def test_renderer_values_and_errors(self):
        for renderer in ("software", "gpu"):
            self.assertEqual(validate_config(dict(self.example, renderer=renderer))["renderer"], renderer)
        for renderer in ("opengl", "", None, True, 1, [], {}):
            with self.subTest(renderer=renderer):
                self.invalid(lambda c: c.update(renderer=renderer), "renderer:")
                with tempfile.TemporaryDirectory() as tmp:
                    path = Path(tmp) / "invalid.json"
                    path.write_text(json.dumps(dict(self.example, renderer=renderer)))
                    with patch("main.run_qt") as run, patch("sys.stderr") as stderr:
                        self.assertEqual(main(["--config", str(path)]), 2)
                        run.assert_not_called()
                        self.assertIn("renderer:", str(stderr.write.call_args_list))

    def test_tone_validation(self):
        for v in ("light", None, [], True):
            with self.subTest(v=v):
                self.invalid(lambda c: c.update(tone=v), "tone:")

    def test_threshold_validation(self):
        for k, v in (("day_lux", True), ("night_lux", -1), ("hold_s", 0),
                     ("hold_s", float("inf")), ("day_lux", float("nan")),
                     ("night_lux", 40), ("day_lux", 9)):
            with self.subTest(key=k, value=v):
                self.invalid(lambda c: c.update({k:v}), k if k != "day_lux" or v != 9 else "night_lux")

    def test_status_and_widgets_ignored_for_lab_compatibility(self):
        for status in ({"mail":1,"other":True},{"muted":False},None,[]):
            legacy=dict(self.example,status=status,weather=[],today={"day":"1"},home=False,projects={"items":[]})
            self.assertEqual(validate_config(legacy),self.example)
            self.assertEqual(legacy["status"],status)

    def test_unknown_field(self):
        self.invalid(lambda c: c.update(extra=1), "невідоме поле extra")

    def test_invalid_clock(self):
        self.invalid(lambda c: c.update(clock="24:00"), "clock:")

    def test_invalid_battery(self):
        for v in (True, -1, 101, 84.5, "84"):
            with self.subTest(v=v):
                self.invalid(lambda c: c.update(batteryPercent=v), "batteryPercent:")

    def test_invalid_text(self):
        self.invalid(lambda c: c.update(date="line\nbreak"), "date:")

    def test_invalid_icon_path(self):
        self.invalid(lambda c: c["apps"][0].update(icon="../bad"), "apps\\[0\\].icon:")

    def test_fallback_icon_validation(self):
        for value in ("prompt", "folder", "sklo-video"):
            config=copy.deepcopy(self.example)
            config["apps"][0]["fallback_icon"]=value
            self.assertEqual(validate_config(config)["apps"][0]["fallback_icon"],value)
        for value in ("google-chrome", "/tmp/file.png", "grid", None, [], True):
            self.invalid(lambda c: c["apps"][0].update(fallback_icon=value), "apps\\[0\\].fallback_icon:")

    def test_invalid_color(self):
        self.invalid(lambda c: c["apps"][0].update(color="red"), "apps\\[0\\].color:")

    def test_app_count(self):
        for value in (None, {}, [self.example["apps"][0]] * 13):
            self.invalid(lambda c: c.update(apps=value), "apps: потрібний масив")

    def test_dock_count(self):
        self.invalid(lambda c: c["dock"].update(apps=[c["dock"]["apps"][0]] * 6), "dock.apps: потрібний масив")

    def test_variable_counts_and_full_fixture(self):
        full = json.loads((SHELL / "tests/full-tiles.json").read_text())
        full.update(renderer="software", chrome_popups=True)
        self.assertEqual(len(full["apps"]),11)
        self.assertEqual(len(full["dock"]["apps"]),5)
        self.assertEqual(validate_config(full),full)
        for n in (0,1,2,5):
            c=copy.deepcopy(full)
            c["dock"]["apps"]=c["dock"]["apps"][:n]
            c["apps"]=c["apps"][:n]
            self.assertEqual(validate_config(c),c)
        c=copy.deepcopy(full)
        c["apps"].append(dict(c["apps"][0], name="Дванадцята",app_id="test12"))
        self.assertEqual(validate_config(c),c)

    def test_application_fields_strict(self):
        for command in ("qterminal", [], [""], [1], ["qterminal",None], ["qterminal"," "], ["x"]*65):
            self.invalid(lambda c: c["apps"][0].update(command=command), "command")
        self.invalid(lambda c: c["apps"][0].pop("command"), "відсутнє поле command")
        self.invalid(lambda c: c["apps"][0].update(app_id=""), "app_id")
        self.invalid(lambda c: c["apps"][0].update(keyboard=1), "keyboard")
        self.invalid(lambda c: c["apps"][0].update(extra=True), "невідоме поле")
        self.invalid(lambda c: c["apps"].append(c["apps"][0]), "повторний app_id")
        self.invalid(lambda c: c["dock"]["apps"][0].update(command=["other"]), "узгоджені")
        c=copy.deepcopy(self.example)
        c["apps"][0]["command"]=["qterminal","a b; $(literal) ' \" \\ | &"]
        c["dock"]["apps"][0]["command"]=c["apps"][0]["command"]
        self.assertEqual(validate_config(c),c)

    def test_workspace_names_and_duplicates(self):
        names=("next", "prev", "next_on_output", "prev_on_output",
               "back_and_forth", "current", "number", "дім", "--foo", "A$var")
        for name in names:
            for variant in (name,name.upper()):
                for section in ("apps","dock"):
                    with self.subTest(name=variant,section=section):
                        def change(c):
                            apps=c["apps"] if section=="apps" else c["dock"]["apps"]
                            apps[0]["name"]=variant
                        self.invalid(change,"недопустима назва робочого простору")
        self.invalid(lambda c: c["apps"][1].update(name=c["apps"][0]["name"]),
                     "назви робочих просторів мають бути різними")
        self.invalid(lambda c: c["dock"]["apps"].append(c["dock"]["apps"][0]),
                     "повторний app_id")
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"reserved.json"
            self.example["apps"][0]["name"]="NeXt"
            path.write_text(json.dumps(self.example))
            with patch("main.run_qt") as run, patch("sys.stderr") as stderr:
                self.assertEqual(main(["--config",str(path)]),2)
                run.assert_not_called()
                self.assertIn("недопустима назва",str(stderr.write.call_args_list))

    def test_dock_menu(self):
        self.invalid(lambda c: c["dock"]["menu"].update(icon="house"), "dock.menu.icon:")

    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ConfigError):
                load_config(Path(tmp) / "missing.json")

    def test_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.json"
            path.write_text("{invalid")
            with self.assertRaises(ConfigError):
                load_config(path)

    def test_duplicate_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "duplicate.json"
            path.write_text('{"clock":"15:57","clock":"00:00"}')
            with self.assertRaisesRegex(ConfigError, "повторний ключ"):
                load_config(path)

    def test_cli_before_qt(self):
        command = [sys.executable, str(SHELL / "main.py"), "--config"]
        good = subprocess.run(command + [str(SHELL / "config/shell.example.json"),
                                         "--validate-only"], capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "missing.json"
            result = subprocess.run(command + [str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Помилка налаштувань:", result.stderr)
            path.write_text("{bad")
            result = subprocess.run(command + [str(path)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Помилка налаштувань:", result.stderr)

    def test_cli_tone_and_fake_root_forwarded(self):
        config = SHELL / "config/shell.example.json"
        with tempfile.TemporaryDirectory() as tmp:
            for tone in ("day", "night"):
                with self.subTest(tone=tone), patch("main.run_qt", return_value=0) as run:
                    self.assertEqual(main(["--config", str(config), "--tone", tone,
                                           "--fake-root", tmp, "--screen", "apps"]), 0)
                    args = run.call_args.args
                    self.assertEqual(args[1:], ("apps", None, Path(tmp), tone, "root"))
            with patch("main.run_qt") as run, patch("sys.stderr"):
                self.assertEqual(main(["--config", str(config), "--fake-root", str(Path(tmp)/"missing")]), 2)
                run.assert_not_called()
                invalid = Path(tmp)/"file"
                invalid.write_text("file")
                self.assertEqual(main(["--config", str(config), "--fake-root", str(invalid)]), 2)
                run.assert_not_called()
        with patch("sys.stderr"), self.assertRaises(SystemExit) as result:
            parser().parse_args(["--config", str(config), "--tone", "auto"])
        self.assertEqual(result.exception.code, 2)

    def test_cli_settings_page_forwarded_only_for_screenshot(self):
        config = SHELL / "config/shell.example.json"
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "settings.png"
            for page in ("root", "wifi", "bluetooth", "power", "battery", "shutdown", "advanced", "volume", "status", "gestures"):
                with self.subTest(page=page), patch("main.run_qt", return_value=0) as run:
                    self.assertEqual(main(["--config", str(config), "--screen", "settings",
                                           "--settings-page", page, "--screenshot", str(png),
                                           "--fake-root", tmp, "--tone", "night"]), 0)
                    run.assert_called_once()
                    self.assertEqual(run.call_args.args[1:],
                                     ("settings", png, Path(tmp), "night", page))
            for extra in (["--screen", "settings"],
                          ["--screen", "apps", "--screenshot", str(png)]):
                with self.subTest(extra=extra), patch("main.run_qt") as run, patch("sys.stderr"):
                    self.assertEqual(main(["--config", str(config), "--settings-page", "wifi", *extra]), 2)
                    run.assert_not_called()
        with patch("sys.stderr"), self.assertRaises(SystemExit) as result:
            parser().parse_args(["--config", str(config), "--settings-page", "invalid"])
        self.assertEqual(result.exception.code, 2)

    def test_pipewire_preview_is_opt_in_for_offline_modes(self):
        config = SHELL / "config/shell.example.json"
        with tempfile.TemporaryDirectory() as tmp, patch("main.run_qt", return_value=0) as run:
            args = ["--config", str(config), "--preview-pipewire"]
            with patch("sys.stderr"):
                self.assertEqual(main(args), 2)
            run.assert_not_called()
            for mode in (["--screenshot", str(Path(tmp)/"preview.png")], ["--fake-root", tmp]):
                self.assertEqual(main(args + mode), 0)
                self.assertEqual(run.call_args.kwargs, {"preview_pipewire": True})


if __name__ == "__main__":
    unittest.main()
