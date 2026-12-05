# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the actual shell hook with a synthetic PCI tree, never live sysfs."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
HOOK = SYSTEM / "usr/lib/systemd/system-sleep/sklo-sleep-xhci"
A, B, C = "0000:00:14.0", "0000:03:00.0", "0001:02:01.1"

# Regular files cannot model the kernel changing a device's driver symlink.
# Wrap timeout only in the fixture: execute the real bounded shell write,
# log each attempted operation, and emulate kernel side effects on success.
# The explicit root/path assertions prevent touching real sysfs even if
# a test or the hook passes the wrong argument.
KERNEL = r'''
import json
import os
from pathlib import Path
import subprocess
import sys

args = sys.argv[1:]
assert args[:5] == ["-k", "1s", "5s", "sh", "-c"], args
assert len(args) == 9 and args[6] == "sh", args
assert args[5] == 'printf "%s\\n" "$1" > "$2"', args
root = Path(os.environ["SKLO_SLEEP_ROOT"]).resolve()
assert root != Path("/")
pci = root / "sys/bus/pci"
driver = pci / "drivers/xhci_hcd"
bdf, target = args[-2], Path(args[-1])
assert target in (driver / "unbind", driver / "bind"), target
device = pci / "devices" / bdf
assert device.parent == pci / "devices" and device.exists()
assert (device / "class").read_text().strip() == "0x0c0330"
link = device / "driver"
operation = target.name
with (root / "actions.jsonl").open("a") as out:
    out.write(json.dumps([operation, bdf]) + "\n")
failures = json.loads(os.environ.get("TEST_FAILURES", "{}"))
failure = failures.get(operation + ":" + bdf)
if failure == "error":
    sys.exit(1)
if failure == "timeout":
    sys.exit(124)
result = subprocess.run([os.environ["TEST_REAL_TIMEOUT"], *args], check=False)
if result.returncode:
    sys.exit(result.returncode)
assert target.read_text() == bdf + "\n"
if failure == "no_change":
    sys.exit(0)
if operation == "unbind":
    assert link.resolve() == driver.resolve()
    link.unlink()
else:
    assert not link.is_symlink() and not link.exists()
    link.symlink_to(driver, target_is_directory=True)
# Simulate a sysfs operation that completed but whose caller got an error.
sys.exit(1 if failure == "changed_error" else 0)
'''


class SleepXhciTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pci = self.root / "sys/bus/pci"
        self.devices = self.pci / "devices"
        self.driver = self.pci / "drivers/xhci_hcd"
        self.driver.mkdir(parents=True)
        self.devices.mkdir()
        (self.driver / "unbind").touch()
        (self.driver / "bind").touch()
        self.other = self.pci / "drivers/other"
        self.other.mkdir()
        (self.other / "unbind").touch()
        (self.other / "bind").touch()
        (self.root / "run").mkdir()
        self.state_dir = self.root / "run/sklo-sleep-xhci"
        self.state = self.state_dir / "unbound"
        self.actions_log = self.root / "actions.jsonl"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.real_timeout = shutil.which("timeout")
        self.assertIsNotNone(self.real_timeout)
        wrapper = self.bin / "timeout"
        wrapper.write_text("#!" + sys.executable + "\n" + textwrap.dedent(KERNEL))
        wrapper.chmod(0o755)
        self.env = dict(os.environ, SKLO_SLEEP_ROOT=str(self.root),
                        TEST_REAL_TIMEOUT=self.real_timeout,
                        PATH=str(self.bin) + os.pathsep + os.environ["PATH"],
                        PYTHONDONTWRITEBYTECODE="1")
        self.env.pop("TEST_FAILURES", None)

    def device(self, bdf, class_code="0x0c0330", driver="xhci"):
        p = self.devices / bdf
        p.mkdir()
        (p / "class").write_text(class_code + "\n")
        if driver is not None:
            (p / "driver").symlink_to(self.driver if driver == "xhci" else self.other,
                                      target_is_directory=True)
        return p

    def call(self, phase="pre", action="suspend", failures=None, extra_env=None):
        env = self.env.copy()
        if failures:
            env["TEST_FAILURES"] = json.dumps(failures)
        if extra_env:
            env.update(extra_env)
        result = subprocess.run([str(HOOK), phase, action], env=env,
                                capture_output=True, text=True, timeout=16)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stderr

    def actions(self):
        if not self.actions_log.exists():
            return []
        return [tuple(json.loads(line)) for line in self.actions_log.read_text().splitlines()]

    def recorded(self):
        return self.state.read_text().splitlines() if self.state.exists() else []

    def bound(self, bdf):
        link = self.devices / bdf / "driver"
        return link.is_symlink() and link.resolve() == self.driver.resolve()

    def seed_state(self, lines):
        self.state_dir.mkdir(mode=0o700, exist_ok=True)
        self.state.write_text(lines)
        self.state.chmod(0o600)

    def test_pre_one(self):
        self.device(A)
        stderr = self.call()
        self.assertEqual(self.actions(), [("unbind", A)])
        self.assertFalse(self.bound(A))
        self.assertEqual(self.recorded(), [A])
        self.assertEqual(stat.S_IMODE(self.state_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
        self.assertIn(A + ": unbound", stderr)
        self.assertEqual(list(self.state_dir.iterdir()), [self.state])

    def test_pre_two_filters_class_and_driver(self):
        self.device(A)
        self.device(B)
        wrong = self.device("0000:04:00.0", "0x020000")
        absent = self.device("0000:05:00.0", driver=None)
        other = self.device("0000:06:00.0", driver="other")
        self.call()
        self.assertEqual(self.actions(), [("unbind", A), ("unbind", B)])
        self.assertEqual(self.recorded(), [A, B])
        self.assertTrue((wrong / "driver").is_symlink())
        self.assertFalse((absent / "driver").is_symlink())
        self.assertEqual((other / "driver").resolve(), self.other.resolve())
        self.assertEqual((self.other / "unbind").read_text(), "")

    def test_post_exact_list_and_already_bound(self):
        self.device(A, driver=None)
        self.device(B)
        self.device(C, driver=None)
        self.seed_state(A + "\n" + B + "\n")
        self.call("post")
        self.assertEqual(self.actions(), [("bind", A)])
        self.assertTrue(self.bound(A))
        self.assertTrue(self.bound(B))
        self.assertFalse(self.bound(C))
        self.assertFalse(self.state.exists())
        self.assertEqual(list(self.state_dir.iterdir()), [])

    def test_complete_cycle(self):
        self.device(A)
        self.device(B)
        self.call()
        self.call("post")
        self.assertEqual(self.actions(), [("unbind", A), ("unbind", B),
                                          ("bind", A), ("bind", B)])
        self.assertTrue(self.bound(A) and self.bound(B))
        self.assertFalse(self.state.exists())

    def test_unbind_failure(self):
        self.device(A)
        self.device(B)
        stderr = self.call(failures={"unbind:" + A: "error"})
        self.assertEqual(self.actions(), [("unbind", A), ("unbind", B)])
        self.assertTrue(self.bound(A))
        self.assertFalse(self.bound(B))
        self.assertEqual(self.recorded(), [B])
        self.assertIn("unbind failed", stderr)

    def test_actual_write_failure(self):
        self.device(A)
        attr = self.driver / "unbind"
        attr.unlink()
        attr.mkdir()  # redirection in the real subprocess fails
        stderr = self.call()
        self.assertTrue(self.bound(A))
        self.assertFalse(self.state.exists())
        self.assertIn("unbind failed", stderr)

    def test_bind_failure_and_retry(self):
        self.device(A)
        self.device(B)
        self.call()
        stderr = self.call("post", failures={"bind:" + A: "error"})
        self.assertIn("bind failed", stderr)
        self.assertEqual(self.recorded(), [A])
        self.assertTrue(self.bound(B))
        self.assertFalse(self.bound(A))
        self.call("post")
        self.assertTrue(self.bound(A))
        self.assertFalse(self.state.exists())
        self.assertEqual(self.actions(), [("unbind", A), ("unbind", B),
                                          ("bind", A), ("bind", B), ("bind", A)])

    def test_actual_bind_write_failure(self):
        self.device(A)
        self.call()
        attr = self.driver / "bind"
        attr.unlink()
        attr.mkdir()
        self.assertIn("bind failed", self.call("post"))
        self.assertEqual(self.recorded(), [A])
        self.assertFalse(self.bound(A))

    def test_post_no_state(self):
        self.device(A, driver=None)
        self.assertEqual(self.call("post"), "")
        self.assertEqual(self.actions(), [])
        self.assertFalse(self.state_dir.exists())

    def test_repeated_pre_adds_and_does_not_duplicate(self):
        a = self.device(A)
        self.call()
        # A previous incomplete cycle left A in the list. A has since
        # been rebound, and another controller appeared.
        (a / "driver").symlink_to(self.driver, target_is_directory=True)
        self.device(B)
        self.call()
        self.call()
        self.assertEqual(self.recorded(), [A, B])
        self.assertEqual(self.actions(), [("unbind", A), ("unbind", A), ("unbind", B)])
        self.call("post")
        self.assertFalse(self.state.exists())
        self.assertTrue(self.bound(A) and self.bound(B))

    def test_unknown_phase_and_action(self):
        self.device(A)
        self.assertIn("unknown phase", self.call("wrong"))
        self.assertIn("unknown sleep action", self.call("pre", "wrong"))
        self.assertEqual(self.actions(), [])
        self.assertFalse(self.state_dir.exists())

    def test_hibernate_and_other_sleep_actions(self):
        self.device(A)
        for action in ("hibernate", "hybrid-sleep", "suspend-then-hibernate"):
            with self.subTest(action=action):
                self.call("pre", action)
                self.assertEqual(self.recorded(), [A])
                self.call("post", action)
                self.assertTrue(self.bound(A))
                self.assertFalse(self.state.exists())
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)] * 3)

    def test_timeout_and_completed_with_error(self):
        self.device(A)
        self.device(B)
        stderr = self.call(failures={"unbind:" + A: "timeout",
                                    "unbind:" + B: "changed_error"})
        self.assertEqual(self.recorded(), [B])
        self.assertTrue(self.bound(A))
        self.assertFalse(self.bound(B))
        self.assertIn("timed out", stderr)
        self.call("post", failures={"bind:" + B: "changed_error"})
        self.assertTrue(self.bound(B))
        self.assertFalse(self.state.exists())

    def test_timeout_includes_blocking_open(self):
        self.device(A)
        attr = self.driver / "unbind"
        attr.unlink()
        os.mkfifo(attr)  # no reader: open itself blocks
        started = time.monotonic()
        stderr = self.call()
        self.assertLess(time.monotonic() - started, 12)
        self.assertIn("timed out", stderr)
        self.assertTrue(self.bound(A))
        self.assertFalse(self.state.exists())

    def test_success_without_driver_change_is_not_recorded(self):
        self.device(A)
        stderr = self.call(failures={"unbind:" + A: "no_change"})
        self.assertIn("detachment not confirmed", stderr)
        self.assertFalse(self.state.exists())
        self.assertTrue(self.bound(A))

    def test_missing_or_changed_class_keeps_pending_state(self):
        self.device(A, class_code="0x020000", driver=None)
        self.seed_state(A + "\n" + B + "\n")
        stderr = self.call("post")
        self.assertEqual(self.actions(), [])
        self.assertEqual(self.recorded(), [A, B])
        self.assertIn("class changed", stderr)

    def test_post_other_driver_never_unbinds_it(self):
        self.device(A, driver="other")
        self.seed_state(A + "\n")
        self.assertIn("other driver present", self.call("post"))
        self.assertEqual(self.actions(), [])
        self.assertEqual(self.recorded(), [A])

    def test_invalid_state_stops_before_sysfs(self):
        self.device(A)
        self.seed_state(A + "\n../../bad\n")
        for phase in ("pre", "post"):
            self.assertIn("invalid device address", self.call(phase))
        self.assertEqual(self.actions(), [])
        self.assertEqual(self.state.read_text(), A + "\n../../bad\n")

    def test_state_symlink_and_insecure_directory(self):
        self.device(A)
        self.state_dir.mkdir(mode=0o700)
        target = self.root / "other-file"
        target.write_text(A + "\n")
        self.state.symlink_to(target)
        self.assertIn("unsafe state", self.call())
        self.assertEqual(target.read_text(), A + "\n")
        self.state.unlink()
        self.state_dir.chmod(0o755)
        self.assertIn("0700", self.call())
        self.assertEqual(self.actions(), [])

    def test_lock_does_not_wait(self):
        self.device(A)
        self.state_dir.mkdir(mode=0o700)
        fd = os.open(self.state_dir, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn("another hook", self.call())
            self.assertEqual(self.actions(), [])
        finally:
            os.close(fd)

    def test_atomic_state_failure_rolls_back(self):
        self.device(A)
        # Simulate mv failing only for the atomic state replacement.
        # This must not leave the newly detached controller unrecorded.
        mv = self.bin / "mv"
        mv.write_text("#!/bin/sh\nexit 1\n")
        mv.chmod(0o755)
        stderr = self.call()
        self.assertIn("attempting rollback", stderr)
        self.assertTrue(self.bound(A))
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])
        self.assertFalse(self.state.exists())
        self.assertEqual(list(self.state_dir.iterdir()), [])

    def test_state_prepare_failure_never_unbinds(self):
        self.device(A)
        mktemp = self.bin / "mktemp"
        mktemp.write_text("#!/bin/sh\nexit 1\n")
        mktemp.chmod(0o755)
        self.assertIn("not unbinding", self.call())
        self.assertTrue(self.bound(A))
        self.assertEqual(self.actions(), [])

    def test_nonterminated_state_preserved_on_pre(self):
        self.device(A, driver=None)
        self.device(B)
        self.seed_state(A)
        self.call()
        self.assertEqual(self.state.read_text(), A + "\n" + B + "\n")
        self.call("post")
        self.assertTrue(self.bound(A) and self.bound(B))
        self.assertFalse(self.state.exists())


if __name__ == "__main__":
    unittest.main()
