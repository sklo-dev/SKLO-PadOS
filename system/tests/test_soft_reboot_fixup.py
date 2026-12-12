# SPDX-License-Identifier: GPL-2.0-or-later
"""053: exercise the real fixup on synthetic sysfs and systemctl only."""
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
HELPER = SYSTEM / "usr/local/sbin/sklo-soft-reboot-fixup"
UNIT = SYSTEM / "etc/systemd/system/sklo-soft-reboot-fixup.service"
SWAY = SYSTEM.parent / "shell/config/sway.conf"
SHOW = "--system --no-ask-password --no-pager show --property=SoftRebootsCount --value"
START = "--system --no-ask-password --no-pager --no-block --job-mode=fail start"


class SoftRebootTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.calls = self.root / "calls"
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        tool = bin_dir / "systemctl"
        tool.write_text(r'''#!/bin/sh
printf '%s\n' "$*" >> "$FIXTURE_CALLS"
case "$*" in
    *' show --property=SoftRebootsCount --value')
        [ "${FIXTURE_HANG:-}" != show ] || sleep 20
        printf '%s\n' "$FIXTURE_COUNT"
        exit "${FIXTURE_SHOW_RC:-0}";;
    *' --no-block --job-mode=fail start '*)
        [ "${FIXTURE_HANG:-}" != start ] || sleep 20
        exit "${FIXTURE_START_RC:-0}";;
    *) exit 99;;
esac
''')
        tool.chmod(0o755)
        self.env = dict(os.environ, SKLO_SOFT_REBOOT_ROOT=str(self.root),
                        PATH=str(bin_dir)+os.pathsep+os.environ["PATH"],
                        FIXTURE_CALLS=str(self.calls), FIXTURE_COUNT="1",
                        FIXTURE_SHOW_RC="0", FIXTURE_START_RC="0", FIXTURE_HANG="")

    def device(self, rel):
        path = self.root / "sys/class" / rel
        path.mkdir(parents=True, exist_ok=True)
        return path

    def node(self, name):
        path = self.root / "dev" / name
        path.parent.mkdir(exist_ok=True)
        path.touch()
        return path

    def all_devices(self):
        for name in ("bluetooth/hci0", "sound/controlC0", "tpmrm/tpmrm0",
                     "misc/rfkill", "backlight/intel_backlight", "backlight/pwm-backlight"):
            self.device(name)
        self.node("tpmrm0")
        self.node("rfkill")

    def call(self, **overrides):
        self.calls.write_text("")
        p = subprocess.run([str(HELPER)], env=dict(self.env, **overrides),
                           capture_output=True, text=True, timeout=5)
        self.assertEqual(p.returncode, 0, p.stderr)
        return self.calls.read_text().splitlines(), p.stdout+p.stderr

    def test_normal_boot_does_not_start_units(self):
        self.all_devices()
        calls, log = self.call(FIXTURE_COUNT="0")
        self.assertEqual(calls, [SHOW])
        self.assertEqual(log, "")

    def test_soft_reboot_requests_all_present_devices_once(self):
        self.all_devices()
        self.device("bluetooth/hci1")
        self.device("sound/controlC1")
        calls, log = self.call(FIXTURE_COUNT="2")
        self.assertEqual(calls, [SHOW, START+" bluetooth.target sound.target tpm2.target systemd-rfkill.socket"
                                " systemd-backlight@backlight:intel_backlight.service"
                                " systemd-backlight@backlight:pwm-backlight.service"])
        self.assertIn("soft-reboot 2: requested", log)

    def test_only_present_devices_and_backlight_symlink(self):
        self.device("sound/controlC2")
        real = self.root/"sys/devices/fixture_backlight"
        real.mkdir(parents=True)
        backlight = self.root/"sys/class/backlight"
        backlight.mkdir(parents=True)
        (backlight/"fixture_panel").symlink_to(real, target_is_directory=True)
        (backlight/"stale").symlink_to(real/"missing", target_is_directory=True)
        calls, log = self.call()
        self.assertEqual(calls, [SHOW, START+" sound.target systemd-backlight@backlight:fixture_panel.service"])

    def test_no_devices_or_only_nonmatching_devices(self):
        self.device("bluetooth/hci0:1")
        self.device("sound/card0")
        self.device("sound/controlC0-extra")
        self.device("tpm/tpm0")
        self.device("tpmrm/tpmrm1")
        self.node("tpmrm1")
        self.device("rfkill/rfkill0")
        self.device("backlight/bad name")
        calls, log = self.call()
        self.assertEqual(calls, [SHOW])
        self.assertIn("no matching devices", log)
        self.assertIn("unsupported backlight name", log)

    def test_tpm_and_rfkill_require_device_nodes(self):
        self.device("tpmrm/tpmrm0")
        self.device("misc/rfkill")
        self.assertEqual(self.call()[0], [SHOW])
        self.node("rfkill")
        self.assertEqual(self.call()[0], [SHOW, START+" systemd-rfkill.socket"])
        self.node("tpmrm0")
        self.assertEqual(self.call()[0], [SHOW, START+" tpm2.target systemd-rfkill.socket"])

    def test_invalid_or_unavailable_count_is_fail_closed(self):
        self.all_devices()
        for value in ("", "-1", "1a", "01", "1\n2", "4294967296", "9"*40, "$(touch injected)"):
            with self.subTest(value=value):
                calls, log = self.call(FIXTURE_COUNT=value)
                self.assertEqual(calls, [SHOW])
                self.assertIn("invalid SoftRebootsCount", log)
        calls, log = self.call(FIXTURE_SHOW_RC="1")
        self.assertEqual(calls, [SHOW])
        self.assertIn("cannot read SoftRebootsCount", log)

    def test_start_failure_is_logged_and_exit_success(self):
        self.all_devices()
        calls, log = self.call(FIXTURE_START_RC="1")
        self.assertEqual(len(calls), 2)
        self.assertIn("unit submission failed (possibly partial)", log)

    def test_timeout_show_and_start(self):
        self.all_devices()
        for phase in ("show", "start"):
            with self.subTest(phase=phase):
                began = time.monotonic()
                calls, log = self.call(FIXTURE_HANG=phase)
                self.assertLess(time.monotonic()-began, 4)
                self.assertIn("WARNING:", log)
                self.assertEqual(len(calls), 1 if phase=="show" else 2)

    def test_service_is_bounded_best_effort_without_device_wait(self):
        text = UNIT.read_text()
        self.assertIn("Type=oneshot", text)
        self.assertIn("ExecStart=-/usr/local/sbin/sklo-soft-reboot-fixup", text)
        self.assertIn("TimeoutStartSec=4s", text)
        self.assertIn("TimeoutStopSec=1s", text)
        self.assertIn("WantedBy=multi-user.target", text)
        self.assertIn("StandardError=journal", text)
        self.assertNotIn("Requires=", text)
        self.assertNotIn("udev-settle", text)
        self.assertNotIn("network-online", text)
        self.assertNotIn("RemainAfterExit=", text)

    def test_sway_keyboard_setting_precedes_squeekboard(self):
        lines = [line.strip() for line in SWAY.read_text().splitlines()]
        key = "exec gsettings set org.gnome.desktop.a11y.applications screen-keyboard-enabled true"
        self.assertEqual(lines.count(key), 1)
        index = lines.index(key)
        self.assertTrue(lines[index-1].startswith("exec gsettings set org.gnome.desktop.input-sources "))
        self.assertEqual(lines[index+1], "exec env XCURSOR_THEME=default XCURSOR_SIZE=24 squeekboard")


if __name__ == "__main__":
    unittest.main()
