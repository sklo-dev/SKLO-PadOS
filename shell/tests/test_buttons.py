# SPDX-License-Identifier: GPL-2.0-or-later
"""Hardware shortcut helpers with fake sway and D-Bus calls."""
import importlib.util
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import call, patch

from osk_block import OskBlock


BIN = Path(__file__).resolve().parents[1] / "bin"
spec = importlib.util.spec_from_file_location("home_button", BIN / "home-button.py")
home = importlib.util.module_from_spec(spec)
spec.loader.exec_module(home)


class ButtonTests(unittest.TestCase):
    def setUp(self):
        runtime = self.enterContext(tempfile.TemporaryDirectory())
        self.env = self.enterContext(patch.dict(os.environ, XDG_RUNTIME_DIR=runtime,
                                                SWAYSOCK=f"{runtime}/sway.sock"))
        self.runtime = Path(runtime)

    def test_short_release_cancels_timer_and_switches_directly(self):
        def release_while_held(_seconds):
            with patch.object(home.time, "monotonic_ns", return_value=499_999_999 + start):
                home.main("release")

        start = 1_000_000_000
        with patch.object(home.time, "monotonic_ns", return_value=start), \
                patch.object(home.time, "sleep", side_effect=release_while_held), \
                patch.object(home, "swaymsg", return_value=True) as sway:
            home.main("press")
        self.assertEqual(sway.call_args_list, [
            call("workspace --no-auto-back-and-forth дім"), call("-t", "send_tick", "sklo-home"),
        ])

    def test_hold_sends_tick_before_release_and_only_once(self):
        start = 1_000_000_000
        with patch.object(home.time, "monotonic_ns", return_value=start), \
                patch.object(home.time, "sleep") as sleep, patch.object(home, "swaymsg") as sway:
            home.main("press")
            sleep.assert_called_once_with(.5)
            sway.assert_called_once_with("-t", "send_tick", "sklo-switcher")
            with patch.object(home.time, "monotonic_ns", return_value=start + home.HOLD_NS):
                home.main("release")
            sway.assert_called_once()

    def test_release_at_threshold_when_timer_has_yet_to_run(self):
        start = 1_000_000_000

        def release_before_timer(_seconds):
            with patch.object(home.time, "monotonic_ns", return_value=start + home.HOLD_NS):
                home.main("release")

        with patch.object(home.time, "monotonic_ns", return_value=start), \
                patch.object(home.time, "sleep", side_effect=release_before_timer), \
                patch.object(home, "swaymsg") as sway:
            home.main("press")
            sway.assert_called_once_with("-t", "send_tick", "sklo-switcher")

    def test_menu_uses_dbus_directly_and_obeys_runtime_lock(self):
        dbus = self.runtime / "dbus-send"
        dbus.write_text(
            '#!/bin/sh\n'
            'for arg do\n'
            '    case "$arg" in\n'
            '        org.freedesktop.DBus.Properties.Get) printf "  variant  boolean %s\\n" "$VISIBLE" ;;\n'
            '        boolean:*) printf "%s\\n" "$arg" >> "$XDG_RUNTIME_DIR/calls" ;;\n'
            '    esac\n'
            'done\n'
        )
        dbus.chmod(0o700)
        calls = self.runtime / "calls"

        def menu(visible):
            env = dict(os.environ, VISIBLE=visible, PATH=f"{self.runtime}:{os.environ['PATH']}")
            subprocess.run([BIN / "osk-toggle.sh"], env=env, check=True, timeout=3)

        menu("false")
        self.assertEqual(calls.read_text(), "boolean:true\n")
        block = OskBlock()
        block.set(True)
        try:
            menu("false")
            self.assertEqual(calls.read_text(), "boolean:true\n")
        finally:
            block.set(False)
        self.assertTrue(block.path.exists())
        menu("true")
        self.assertEqual(calls.read_text(), "boolean:true\nboolean:false\n")
