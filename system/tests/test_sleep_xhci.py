# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the sleep hook with synthetic sysfs, run state and link operations."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
HOOK = SYSTEM / "usr/lib/systemd/system-sleep/sklo-sleep-xhci"
IFACE = "wifi-test.2"
BDF = "0000:01:00.0"
XHCI = "0000:00:14.0"

FAKE_IP = """
[ "$#" -eq 5 ] && [ "$1 $2 $3" = 'link set dev' ] &&
    [ "$4" = wifi-test.2 ] || exit 99
flags="$TEST_ROOT/sys/class/net/$4/flags"
printf 'ip %s %s\n' "$4" "$5" >> "$TEST_ROOT/events"
case "$5" in
    down)
        printf '0x1002\n' > "$flags" || exit 99
        [ "${TEST_IP_FAILURE-}" != down ]
        ;;
    up)
        [ "${TEST_IP_FAILURE-}" != up ] || exit 1
        printf '0x1003\n' > "$flags"
        ;;
    *) exit 99 ;;
esac
"""

FAKE_SLEEP = """
[ "$#" -eq 1 ] || exit 99
printf 'sleep %s\n' "$1" >> "$TEST_ROOT/events"
case "$1:${TEST_ON_SLEEP-}" in
    1:register)
        if [ -L "$TEST_ROOT/pending-netdev" ]; then
            mv "$TEST_ROOT/pending-netdev" "$TEST_ROOT/sys/class/net/wifi-test.2"
        fi
        ;;
    1:nm-ready|2:nm-up)
        printf '0x1003\n' > "$TEST_ROOT/sys/class/net/wifi-test.2/flags"
        ;;
    2:new-index)
        printf '9\n' > "$TEST_ROOT/sys/class/net/wifi-test.2/ifindex"
        ;;
    2:rfkill)
        printf '1\n' > "$TEST_ROOT/sys/class/rfkill/rfkill0/soft"
        ;;
esac
"""

FAKE_TIMEOUT = """
[ "$#" -eq 9 ] && [ "$1 $2 $3" = '-k 1s 3s' ] &&
    [ "$4" = "$TEST_ROOT/bin/ip" ] && [ /dev/null -ef /proc/self/fd/0 ] || exit 99
exec "$TEST_REAL_TIMEOUT" "$@"
"""


class SleepWifiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        pci = self.root / "sys/bus/pci"
        self.brcmfmac = pci / "drivers/brcmfmac"
        self.wifi = self.root / "sys/devices/pci0000:00" / BDF
        self.xhci_driver = pci / "drivers/xhci_hcd"
        self.xhci = pci / "devices" / XHCI
        self.net_class = self.root / "sys/class/net"
        self.state = self.root / "run/sklo-sleep-xhci/unbound"
        for directory in (self.brcmfmac, self.wifi, self.xhci_driver, self.xhci,
                          self.net_class, self.root / "bin", self.root / "path"):
            directory.mkdir(parents=True)
        (pci / "devices" / BDF).symlink_to(self.wifi)
        (self.wifi / "driver").symlink_to(self.brcmfmac)
        (self.xhci / "driver").symlink_to(self.xhci_driver)
        (self.xhci / "class").write_text("0x0c0330\n")
        for attribute in ("unbind", "bind"):
            (self.xhci_driver / attribute).write_text("unchanged\n")

        self.script("bin/ip", FAKE_IP)
        self.script("path/sleep", FAKE_SLEEP)
        self.script("path/timeout", FAKE_TIMEOUT)
        self.script("path/ip", 'printf "unexpected ip\\n" >> "$TEST_ROOT/events"\nexit 99\n')
        for command in ("readlink", "cat", "mv"):
            executable = shutil.which(command)
            self.assertIsNotNone(executable, command)
            (self.root / "path" / command).symlink_to(executable)
        real_timeout = shutil.which("timeout")
        self.assertIsNotNone(real_timeout)
        self.env = {
            "PATH": str(self.root / "path"),
            "SKLO_SLEEP_ROOT": str(self.root),
            "TEST_ROOT": str(self.root),
            "TEST_REAL_TIMEOUT": real_timeout,
        }

    def script(self, path, body):
        script = self.root / path
        script.write_text("#!/bin/sh\n" + body)
        script.chmod(0o755)

    def netdev(self, name=IFACE, index=7, flags="0x1003", visible=True):
        device = self.wifi / "net" / name
        device.mkdir(parents=True)
        (device / "device").symlink_to(self.wifi)
        phy = self.wifi / "ieee80211/phy0"
        phy.mkdir(parents=True, exist_ok=True)
        (device / "phy80211").symlink_to(phy)
        (device / "ifindex").write_text(f"{index}\n")
        (device / "flags").write_text(f"{flags}\n")
        link = self.net_class / name if visible else self.root / "pending-netdev"
        link.symlink_to(device)
        return device

    def rfkill(self, soft=0, hard=0):
        radio = self.wifi / "ieee80211/phy0/rfkill0"
        radio.mkdir(parents=True)
        (radio / "type").write_text("wlan\n")
        (radio / "soft").write_text(f"{soft}\n")
        (radio / "hard").write_text(f"{hard}\n")
        rfkill_class = self.root / "sys/class/rfkill"
        rfkill_class.mkdir()
        (rfkill_class / "rfkill0").symlink_to(radio)

    def call(self, phase="post", action="suspend", **env):
        result = subprocess.run([str(HOOK), phase, action], env=self.env | env,
                                capture_output=True, text=True, timeout=12)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual((self.xhci / "driver").resolve(), self.xhci_driver)
        for attribute in ("unbind", "bind"):
            self.assertEqual((self.xhci_driver / attribute).read_text(), "unchanged\n")
        return result.stderr

    def events(self):
        log = self.root / "events"
        return log.read_text().splitlines() if log.exists() else []

    def assert_cycle(self, *before):
        self.assertEqual(self.events(), [*before, f"ip {IFACE} down", "sleep 2",
                                         f"ip {IFACE} up"])

    def assert_skipped_after_wait(self):
        self.assertEqual(self.events(), ["sleep 1"] * 8)

    def test_pre_is_noop(self):
        netdev = self.netdev()
        for action in ("suspend", "hibernate", "hybrid-sleep", "suspend-then-hibernate"):
            with self.subTest(action=action):
                self.assertEqual(self.call("pre", action), "")
                self.assertEqual(self.events(), [])
                self.assertFalse(self.state.parent.exists())
                self.assertEqual((netdev / "flags").read_text(), "0x1003\n")

    def test_post_cycles_renamed_wifi(self):
        netdev = self.netdev()
        self.rfkill()
        self.assertIn("Wi-Fi administrative up confirmed", self.call())
        self.assert_cycle()
        self.assertEqual((netdev / "flags").read_text(), "0x1003\n")
        self.assertFalse(self.state.parent.exists())

    def test_delayed_registration(self):
        self.netdev(visible=False)
        self.call(TEST_ON_SLEEP="register")
        self.assert_cycle("sleep 1")

    def test_waits_until_networkmanager_raises_link(self):
        self.netdev(flags="0x1002")
        self.call(TEST_ON_SLEEP="nm-ready")
        self.assert_cycle("sleep 1")

    def test_absent_interface(self):
        self.assertIn("cycle skipped", self.call())
        self.assert_skipped_after_wait()

    def test_wrong_driver(self):
        self.netdev()
        binding = self.wifi / "driver"
        binding.unlink()
        binding.symlink_to(self.xhci_driver)
        self.assertIn("cycle skipped", self.call())
        self.assert_skipped_after_wait()

    def test_mismatched_network_device(self):
        netdev = self.netdev()
        (netdev / "device").unlink()
        (netdev / "device").symlink_to(self.xhci)
        self.assertIn("cycle skipped", self.call())
        self.assert_skipped_after_wait()

    def test_ambiguous_even_if_one_ifindex_is_unavailable(self):
        self.netdev()
        other = self.netdev(name="other-wifi", index=8)
        self.assertIn("not uniquely identified", self.call())
        self.assert_skipped_after_wait()
        (self.root / "events").unlink()
        (other / "ifindex").unlink()
        self.assertIn("not uniquely identified", self.call())
        self.assert_skipped_after_wait()

    def test_administratively_down_is_left_down(self):
        netdev = self.netdev(flags="0x1002")
        self.assertIn("cycle skipped", self.call())
        self.assert_skipped_after_wait()
        self.assertEqual((netdev / "flags").read_text(), "0x1002\n")

    def test_rfkill_blocks_cycle_even_with_iff_up(self):
        self.netdev()
        self.rfkill(hard=1)
        self.assertIn("rfkill blocked", self.call())
        self.assertEqual(self.events(), [])

    def test_rfkill_changes_during_pause(self):
        self.netdev()
        self.rfkill()
        self.assertIn("up skipped", self.call(TEST_ON_SLEEP="rfkill"))
        self.assertEqual(self.events(), [f"ip {IFACE} down", "sleep 2"])

    def test_new_interface_index_during_pause(self):
        self.netdev()
        self.assertIn("changed identity", self.call(TEST_ON_SLEEP="new-index"))
        self.assertEqual(self.events(), [f"ip {IFACE} down", "sleep 2"])

    def test_networkmanager_already_raised_link_during_pause(self):
        self.netdev()
        self.assertIn("already up", self.call(TEST_ON_SLEEP="nm-up"))
        self.assertEqual(self.events(), [f"ip {IFACE} down", "sleep 2"])

    def test_down_error_after_state_changed_still_restores_link(self):
        self.netdev()
        self.assertIn("down failed", self.call(TEST_IP_FAILURE="down"))
        self.assert_cycle()

    def test_up_error_is_reported(self):
        self.netdev()
        diagnostic = self.call(TEST_IP_FAILURE="up")
        self.assertIn("up failed", diagnostic)
        self.assertIn("Wi-Fi up not confirmed", diagnostic)
        self.assert_cycle()

    def test_legacy_state_is_ignored_and_preserved(self):
        self.netdev()
        self.state.parent.mkdir(parents=True)
        payload = f"{XHCI}\ninvalid legacy entry\n"
        self.state.write_text(payload)
        os.utime(self.state, (0, 0))
        before = self.state.stat()
        self.assertEqual(self.call("pre"), "")
        self.assertIn("legacy xHCI state ignored", self.call())
        self.assert_cycle()
        self.assertEqual(self.state.stat().st_ino, before.st_ino)
        self.assertEqual(self.state.stat().st_atime_ns, before.st_atime_ns)
        self.assertEqual(self.state.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(self.state.read_text(), payload)

    def test_unknown_phase_and_action(self):
        self.netdev()
        self.assertEqual(self.call("other"), "sklo-sleep-xhci: unknown phase; skipped\n")
        self.assertEqual(self.call(action="other"),
                         "sklo-sleep-xhci: unknown sleep action; skipped\n")
        self.assertEqual(self.events(), [])

    def test_unsafe_synthetic_roots_are_refused(self):
        # A regression into the production path must still stop before sysfs.
        (self.root / "path/timeout").unlink()
        alias = self.root / "root-alias"
        alias.symlink_to("/")
        for root in ("", "relative", "/", "///", str(alias)):
            with self.subTest(root=root):
                self.assertIn("invalid", self.call(SKLO_SLEEP_ROOT=root))
                self.assertEqual(self.events(), [])

    def test_missing_synthetic_ip_has_no_fallback(self):
        self.netdev()
        (self.root / "bin/ip").unlink()
        self.assertIn("ip or timeout unavailable", self.call())
        self.assertEqual(self.events(), [])
