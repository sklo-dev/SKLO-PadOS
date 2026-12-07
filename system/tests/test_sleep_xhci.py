# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the actual shell hook with a synthetic PCI tree, never live sysfs."""
from contextlib import ExitStack
import fcntl
import json
import os
from pathlib import Path
import select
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
# log each attempted operation, and emulate driver and power state changes.
# The explicit root/path assertions prevent touching real sysfs even if
# a test or the hook passes the wrong argument.
KERNEL = r'''
import json
import os
from pathlib import Path
import subprocess
import sys
import time

args = sys.argv[1:]
assert args[:3] == ["-k", "1s", "5s"], args
root = Path(os.environ["SKLO_SLEEP_ROOT"]).resolve()
assert root != Path("/")
pci = root / "sys/bus/pci"
driver = pci / "drivers/xhci_hcd"
real_timeout = os.environ["TEST_REAL_TIMEOUT"]
failures = json.loads(os.environ.get("TEST_FAILURES", "{}"))

def record(operation, bdf):
    with (root / "actions.jsonl").open("a") as out:
        out.write(json.dumps([operation, bdf]) + "\n")

if args[3] in ("od", "dd", "cat"):
    tool = args[3]
    path = Path(args[4].removeprefix("of=") if tool == "dd" else args[-1])
    assert path.resolve() == path and path.parent.parent == pci / "devices", path
    device = path.parent
    if tool == "od":
        assert path.name == "config", path
        os.execv(real_timeout, [real_timeout, *args])
    if tool == "cat":
        assert path.name == "power_state", path
        record("verify:" + path.read_text().strip(), device.name)
        os.execv(real_timeout, [real_timeout, *args])

    assert path.name == "config", path
    assert args[5:7] == ["bs=1", "count=1"], args
    offset = int(args[7].removeprefix("seek="))
    assert args[8:] == ["conv=nocreat,notrunc", "oflag=nofollow", "status=none"], args
    assert (device / "class").read_text().strip() == "0x0c0330"
    assert not (device / "driver").is_symlink()
    assert not (device / "driver").exists()
    assert device.name in (root / "run/sklo-sleep-xhci/unbound").read_text().splitlines()
    assert offset == int((device / "expected_pmcsr_offset").read_text())
    data = sys.stdin.buffer.read()
    assert len(data) == 1, data
    expected = {0: "D0", 3: "D3hot"}[data[0] & 3]
    record("write:" + expected, device.name)
    failure = failures.get(expected + ":" + device.name)
    if failure == "error":
        sys.exit(1)
    if failure == "no_change":
        sys.exit(0)
    subprocess.run([real_timeout, *args], input=data, check=True)
    if failure != "stale":
        (device / "power_state").write_text(expected + "\n")
    sys.exit(0)

assert args[:5] == ["-k", "1s", "5s", "sh", "-c"], args
assert len(args) == 9 and args[6] == "sh", args
assert args[5] == 'printf "%s\\n" "$1" > "$2"', args
bdf, target = args[-2], Path(args[-1])
assert target in (driver / "unbind", driver / "bind"), target
device = pci / "devices" / bdf
assert device.parent == pci / "devices" and device.exists()
assert (device / "class").read_text().strip() == "0x0c0330"
link = device / "driver"
operation = target.name
try:
    os.fstat(9)
    lock_closed = False
except OSError:
    lock_closed = True
with (root / "write-fds.jsonl").open("a") as out:
    out.write(json.dumps([operation, lock_closed,
                          os.readlink("/proc/self/fd/0") == "/dev/null"]) + "\n")
record(operation, bdf)
if os.environ.get("TEST_PAUSE_OPERATION") == operation:
    (root / "writer-ready").touch()
    deadline = time.monotonic() + 8
    while not (root / "writer-release").exists():
        assert time.monotonic() < deadline, "writer release timed out"
        time.sleep(0.01)
failure = failures.get(operation + ":" + bdf)
if failure == "error":
    sys.exit(1)
if failure == "timeout":
    sys.exit(124)
result = subprocess.run([real_timeout, *args], check=False, close_fds=False)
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

    def power_config(self, device, cap=0x70, power_state="D0"):
        config = bytearray(256)
        config[0x06] = 0x10  # Status: Capability List
        config[0x34] = 0x40
        config[0x40:0x42] = bytes([0x05, 0x60])
        config[0x60:0x62] = bytes([0x09, cap])
        config[cap:cap + 4] = bytes([0x01, 0, 0x02, 0])
        offset = cap + 4
        config[offset:offset + 2] = bytes([0xAC, 0xDB])  # PME_Status and PME_Enable set
        if power_state == "D3hot":
            config[offset] |= 3
        (device / "config").write_bytes(config)
        (device / "power_state").write_text(power_state + "\n")
        (device / "expected_pmcsr_offset").write_text(str(offset))
        return config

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

    def tool(self, name, body):
        path = self.bin / name
        path.write_text("#!" + sys.executable + "\n" + textwrap.dedent(body))
        path.chmod(0o755)

    def start(self, phase="pre", extra_env=None):
        env = dict(self.env, **(extra_env or {}))
        process = subprocess.Popen([str(HOOK), phase, "suspend"], env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True)
        def finish():
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=16)
        self.addCleanup(finish)
        return process

    def completed(self, process):
        _, stderr = process.communicate(timeout=16)
        self.assertEqual(process.returncode, 0, stderr)
        return stderr

    def wait_for(self, marker):
        deadline = time.monotonic() + 8
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(marker.exists(), str(marker))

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

    def test_pci_power_cycle_follows_capability_chain(self):
        device = self.device(A)
        self.env["TEST_REAL_SLEEP"] = shutil.which("sleep")
        self.tool("sleep", '''
            import json
            import os
            from pathlib import Path
            import sys
            assert len(sys.argv) == 2 and float(sys.argv[1]) >= 0.01, sys.argv
            root = Path(os.environ["SKLO_SLEEP_ROOT"])
            with (root / "actions.jsonl").open("a") as out:
                out.write(json.dumps(["settle", sys.argv[1]]) + "\\n")
            os.execv(os.environ["TEST_REAL_SLEEP"], ["sleep", *sys.argv[1:]])
        ''')
        for cap in (0x70, 0x90):
            with self.subTest(cap=cap):
                before = self.power_config(device, cap)
                first_action = len(self.actions())
                d3hot = before.copy()
                d3hot[cap + 4] |= 3
                self.assertIn("D3hot verified", self.call())
                self.assertEqual((device / "config").read_bytes(), d3hot)
                self.assertEqual(self.recorded(), [A])
                self.assertIn("D0 verified", self.call("post"))
                self.assertEqual((device / "config").read_bytes(), before)
                self.assertEqual(self.actions()[first_action:], [
                    ("unbind", A), ("write:D3hot", A), ("settle", "0.01"),
                    ("verify:D3hot", A), ("write:D0", A), ("settle", "0.01"),
                    ("verify:D0", A), ("bind", A),
                ])
                self.assertTrue(self.bound(A))
                self.assertFalse(self.state.exists())

    def test_d3hot_write_error_and_no_readback_change_do_not_veto_sleep(self):
        a = self.device(A)
        b = self.device(B)
        before_a = self.power_config(a)
        before_b = self.power_config(b)
        stderr = self.call(failures={"D3hot:" + A: "error", "D3hot:" + B: "no_change"})
        self.assertIn(A + ": PMCSR write for D3hot failed", stderr)
        self.assertIn(B + ": PMCSR verification for D3hot failed", stderr)
        self.assertEqual((a / "config").read_bytes(), before_a)
        self.assertEqual((b / "config").read_bytes(), before_b)
        self.assertEqual(self.recorded(), [A, B])
        self.call("post")
        self.assertEqual(self.actions(), [("unbind", A), ("write:D3hot", A),
                                          ("unbind", B), ("write:D3hot", B),
                                          ("bind", A), ("bind", B)])
        self.assertTrue(self.bound(A) and self.bound(B))

    def test_stale_sysfs_d0_does_not_skip_d0_write_on_post(self):
        device = self.device(A)
        before = self.power_config(device)
        stderr = self.call(failures={"D3hot:" + A: "stale"})
        self.assertIn("PMCSR verified D3hot; power_state verification failed (D0)", stderr)
        self.assertEqual((device / "config").read_bytes()[0x74] & 3, 3)
        self.assertIn("D0 verified", self.call("post"))
        self.assertEqual((device / "config").read_bytes(), before)
        self.assertEqual(self.actions(), [("unbind", A), ("write:D3hot", A),
                                          ("verify:D0", A), ("write:D0", A),
                                          ("verify:D0", A), ("bind", A)])

    def test_d0_write_and_sysfs_verification_failures_still_bind(self):
        for bdf in (A, B):
            self.power_config(self.device(bdf, driver=None), power_state="D3hot")
        self.seed_state(A + "\n" + B + "\n")
        stderr = self.call("post", failures={"D0:" + A: "error", "D0:" + B: "stale"})
        self.assertIn(A + ": PMCSR write for D0 failed", stderr)
        self.assertIn(B + ": PMCSR verified D0; power_state verification failed (D3hot)", stderr)
        self.assertEqual(self.actions(), [("write:D0", A), ("bind", A),
                                          ("write:D0", B), ("verify:D3hot", B), ("bind", B)])
        self.assertTrue(self.bound(A) and self.bound(B))
        self.assertFalse(self.state.exists())

    def test_power_config_is_untouched_without_recorded_detachment(self):
        a = self.device(A)
        b = self.device(B, driver=None)
        before_a = self.power_config(a)
        before_b = self.power_config(b, power_state="D3hot")
        self.call(failures={"unbind:" + A: "no_change"})
        self.assertFalse(self.state.exists())
        self.call("post")
        self.assertEqual(self.actions(), [("unbind", A)])
        self.assertEqual((a / "config").read_bytes(), before_a)
        self.assertEqual((b / "config").read_bytes(), before_b)

    def test_power_config_is_untouched_on_state_save_failure(self):
        device = self.device(A)
        before = self.power_config(device)
        self.tool("mv", "import sys\nsys.exit(1)\n")
        self.assertIn("attempting rollback", self.call())
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])
        self.assertEqual((device / "config").read_bytes(), before)
        self.assertTrue(self.bound(A))

    def test_cyclic_capability_chain_does_not_write_config(self):
        device = self.device(A)
        config = self.power_config(device)
        config[0x61] = 0x40
        (device / "config").write_bytes(config)
        self.assertIn("cannot locate PCI PM capability for D3hot", self.call())
        self.assertIn("cannot locate PCI PM capability for D0", self.call("post"))
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])
        self.assertEqual((device / "config").read_bytes(), config)
        self.assertTrue(self.bound(A))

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

    def test_lock_wait_is_bounded(self):
        self.device(A)
        self.state_dir.mkdir(mode=0o700)
        fd = os.open(self.state_dir, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            started = time.monotonic()
            self.assertIn("another hook", self.call())
            self.assertGreaterEqual(time.monotonic() - started, 4.5)
            self.assertLess(time.monotonic() - started, 9)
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

    def test_post_waits_for_pre_before_first_state_save(self):
        self.device(A)
        # Announce entry into flock, so post is known to have reached the
        # lock while pre has not yet published any state.
        self.env["TEST_REAL_FLOCK"] = shutil.which("flock")
        self.tool("flock", '''
            import os
            from pathlib import Path
            import sys
            assert sys.argv[1:] == ["-w", "5", "9"], sys.argv
            if os.environ.get("TEST_NOTIFY_FLOCK"):
                (Path(os.environ["SKLO_SLEEP_ROOT"]) / "post-lock-ready").touch()
            os.execv(os.environ["TEST_REAL_FLOCK"], ["flock", *sys.argv[1:]])
        ''')
        pre = self.start(extra_env={"TEST_PAUSE_OPERATION": "unbind"})
        self.wait_for(self.root / "writer-ready")
        self.assertFalse(self.state.exists())
        post = self.start("post", {"TEST_NOTIFY_FLOCK": "1"})
        self.wait_for(self.root / "post-lock-ready")
        self.assertFalse(self.state.exists())
        (self.root / "writer-release").touch()
        self.assertIn("unbound", self.completed(pre))
        self.assertIn("bound", self.completed(post))
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])
        self.assertTrue(self.bound(A))
        self.assertFalse(self.state.exists())

    def test_post_state_disappears_while_waiting_for_lock(self):
        self.device(A, driver=None)
        self.seed_state(A + "\n")
        self.env["TEST_REAL_FLOCK"] = shutil.which("flock")
        self.tool("flock", '''
            import os
            from pathlib import Path
            import sys
            (Path(os.environ["SKLO_SLEEP_ROOT"]) / "post-lock-ready").touch()
            os.execv(os.environ["TEST_REAL_FLOCK"], ["flock", *sys.argv[1:]])
        ''')
        fd = os.open(self.state_dir, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            post = self.start("post")
            self.wait_for(self.root / "post-lock-ready")
            self.state.unlink()
        finally:
            os.close(fd)
        self.assertEqual(self.completed(post), "")
        self.assertEqual(self.actions(), [])

    def test_parallel_first_pre_tolerates_mkdir_eexist(self):
        self.device(A)
        self.env["TEST_REAL_MKDIR"] = shutil.which("mkdir")
        self.tool("mkdir", '''
            import os
            from pathlib import Path
            import select
            import subprocess
            import sys
            root = Path(os.environ["SKLO_SLEEP_ROOT"])
            assert root.is_absolute() and root != Path("/")
            assert sys.argv[1:] == ["-m", "700", "--", str(root / "run/sklo-sleep-xhci")]
            role = os.environ["TEST_MKDIR_ROLE"]
            with (root / (role + "-gate")).open("rb", buffering=0) as gate, \
                    (root / (role + "-reply")).open("wb", buffering=0) as reply:
                reply.write(b"R")
                assert select.select([gate], [], [], 8)[0], "mkdir release timed out"
                assert gate.read(1) == b"M", "mkdir not released"
                result = subprocess.run([os.environ["TEST_REAL_MKDIR"], *sys.argv[1:]])
                (root / ("mkdir-result-" + str(os.getpid()))).write_text(str(result.returncode))
                reply.write(str(result.returncode).encode("ascii"))
                assert select.select([gate], [], [], 8)[0], "hook release timed out"
                assert gate.read(1) == b"X", "hook not released"
            sys.exit(result.returncode)
        ''')

        def receive(reply):
            self.assertTrue(select.select([reply], [], [], 8)[0], "mkdir barrier timed out")
            return reply.read(1)

        with ExitStack() as stack:
            channels = {}
            for role in ("creator", "contender"):
                for channel in ("gate", "reply"):
                    path = self.root / (role + "-" + channel)
                    os.mkfifo(path, mode=0o600)
                    channels[role, channel] = stack.enter_context(
                        os.fdopen(os.open(path, os.O_RDWR), "r+b", buffering=0))
            first = self.start(extra_env={"TEST_MKDIR_ROLE": "creator"})
            second = self.start(extra_env={"TEST_MKDIR_ROLE": "contender"})
            for role in ("creator", "contender"):
                self.assertEqual(receive(channels[role, "reply"]), b"R")
            self.assertFalse(self.state_dir.exists())
            # Both hooks passed the absent-directory check. Order the real
            # utility calls: uutils mkdir can return 0 for both if its own
            # existence checks race, even when one mkdir syscall got EEXIST.
            # Hold both wrappers here until the 0/1 results are observed.
            for role, expected in (("creator", b"0"), ("contender", b"1")):
                channels[role, "gate"].write(b"M")
                self.assertEqual(receive(channels[role, "reply"]), expected)
            for role in ("creator", "contender"):
                channels[role, "gate"].write(b"X")
        for process in (first, second):
            stderr = self.completed(process)
            self.assertNotIn("cannot create runtime directory", stderr)
            self.assertNotIn("another hook", stderr)
        self.assertEqual(sorted(p.read_text() for p in self.root.glob("mkdir-result-*")),
                         ["0", "1"])
        self.assertEqual(self.actions(), [("unbind", A)])
        self.assertEqual(self.recorded(), [A])
        self.assertEqual(stat.S_IMODE(self.state_dir.stat().st_mode), 0o700)
        self.assertEqual(self.state_dir.stat().st_uid, os.getuid())

    def test_sysfs_writer_does_not_inherit_lock_fd(self):
        self.device(A)
        # Also inspect the shell launched by the real timeout, beyond the
        # fixture wrapper. Preserve inherited descriptors in that fixture.
        self.tool("sh", '''
            import json
            import os
            from pathlib import Path
            import sys
            try:
                os.fstat(9)
                lock_closed = False
            except OSError:
                lock_closed = True
            with (Path(os.environ["SKLO_SLEEP_ROOT"]) / "child-fds.jsonl").open("a") as out:
                out.write(json.dumps([lock_closed,
                                      os.readlink("/proc/self/fd/0") == "/dev/null"]) + "\\n")
            os.execv("/bin/sh", ["sh", *sys.argv[1:]])
        ''')
        self.call()
        self.call("post")
        records = [json.loads(line) for line in
                   (self.root / "write-fds.jsonl").read_text().splitlines()]
        self.assertEqual(records, [["unbind", True, True], ["bind", True, True]])
        records = [json.loads(line) for line in
                   (self.root / "child-fds.jsonl").read_text().splitlines()]
        self.assertEqual(records, [[True, True], [True, True]])
        self.assertTrue(self.bound(A))
        self.assertFalse(self.state.exists())

    def test_missing_flock_has_distinct_message(self):
        self.device(A)
        for command in ("mkdir", "stat", "id"):
            (self.bin / command).symlink_to(shutil.which(command))
        stderr = self.call(extra_env={"PATH": str(self.bin)})
        self.assertIn("flock unavailable", stderr)
        self.assertNotIn("another hook", stderr)
        self.assertNotIn("state retained", stderr)
        self.assertEqual(self.actions(), [])
        self.assertTrue(self.bound(A))

    def test_runtime_directory_symlink_or_file_is_rejected(self):
        self.device(A)
        target = self.root / "outside"
        target.mkdir(mode=0o700)
        sentinel = target / "unbound"
        sentinel.write_text(A + "\n")
        for kind in ("symlink", "dangling_symlink", "file"):
            with self.subTest(kind=kind):
                if kind == "file":
                    self.state_dir.write_text("untouched")
                else:
                    self.state_dir.symlink_to(target if kind == "symlink" else target / "absent")
                for phase in ("pre", "post"):
                    self.assertIn("unsafe runtime directory", self.call(phase))
                if kind == "file":
                    self.assertEqual(self.state_dir.read_text(), "untouched")
                self.state_dir.unlink()
        self.assertEqual(sentinel.read_text(), A + "\n")
        self.assertEqual(self.actions(), [])

    def test_dangling_symlink_or_fifo_state_is_rejected(self):
        self.device(A)
        self.state_dir.mkdir(mode=0o700)
        for kind in ("dangling_symlink", "fifo", "directory"):
            with self.subTest(kind=kind):
                if kind == "dangling_symlink":
                    self.state.symlink_to(self.root / "absent")
                elif kind == "fifo":
                    os.mkfifo(self.state)
                else:
                    self.state.mkdir()
                for phase in ("pre", "post"):
                    stderr = self.call(phase)
                    self.assertIn("unsafe state file", stderr)
                    self.assertNotIn("state retained", stderr)
                if kind == "directory":
                    self.state.rmdir()
                else:
                    self.state.unlink()
        self.assertEqual(self.actions(), [])

    def test_runtime_mode_allows_setgid_but_no_group_or_other_access(self):
        self.device(A)
        # Reproduce inherited setgid on the first mkdir, not just on a
        # directory manually created before invoking the hook.
        (self.root / "run").chmod(0o2700)
        self.call()
        self.assertEqual(stat.S_IMODE(self.state_dir.stat().st_mode), 0o2700)
        self.assertEqual(self.recorded(), [A])
        self.call("post")
        self.assertTrue(self.bound(A))
        for mode in (0o701, 0o710, 0o770, 0o2701, 0o2710):
            with self.subTest(mode=oct(mode)):
                self.state_dir.chmod(mode)
                self.assertIn("0700", self.call())
                self.assertTrue(self.bound(A))
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])

    def test_wrong_runtime_owner_is_rejected(self):
        self.device(A)
        self.state_dir.mkdir(mode=0o700)
        self.env["TEST_REAL_STAT"] = shutil.which("stat")
        # No chown privileges needed: alter only the ownership reported
        # for the synthetic directory, while retaining the real mode.
        self.tool("stat", '''
            import os
            import subprocess
            import sys
            result = subprocess.check_output([os.environ["TEST_REAL_STAT"], *sys.argv[1:]], text=True)
            print(str(os.getuid() + 1) + ":" + result.strip().split(":")[1])
        ''')
        self.assertIn("correct owner", self.call())
        self.assertTrue(self.bound(A))
        self.assertEqual(self.actions(), [])

    def test_mkdir_eexist_rechecks_directory_safety(self):
        self.device(A)
        target = self.root / "outside"
        target.mkdir(mode=0o700)
        self.tool("mkdir", '''
            import os
            from pathlib import Path
            import sys
            root = Path(os.environ["SKLO_SLEEP_ROOT"])
            state_dir = root / "run/sklo-sleep-xhci"
            if os.environ["TEST_RACING_DIRECTORY"] == "symlink":
                state_dir.symlink_to(root / "outside")
            else:
                state_dir.mkdir(mode=0o755)
                state_dir.chmod(0o755)  # bypass the hook's inherited umask 077
            sys.exit(1)  # EEXIST after another creator won the race
        ''')
        for kind, diagnostic in (("symlink", "unsafe runtime directory"),
                                 ("permissions", "0700")):
            with self.subTest(kind=kind):
                stderr = self.call(extra_env={"TEST_RACING_DIRECTORY": kind})
                self.assertIn(diagnostic, stderr)
                self.assertNotIn("cannot create runtime directory", stderr)
                if self.state_dir.is_symlink():
                    self.state_dir.unlink()
                else:
                    self.state_dir.rmdir()
        self.assertEqual(list(target.iterdir()), [])
        self.assertEqual(self.actions(), [])
        self.assertTrue(self.bound(A))

    def test_invalid_device_names_are_ignored(self):
        self.device(A)
        for name in ("-n", "0000:00:14.8", "0000:00:14.0;touch marker",
                     "$(touch marker)", "0000:00:1A.0", "not-a-bdf"):
            self.device(name)
        self.call()
        self.assertEqual(self.actions(), [("unbind", A)])
        self.assertEqual(self.recorded(), [A])
        self.assertEqual((self.driver / "unbind").read_text(), A + "\n")

    def test_missing_driver_directory_keeps_post_state(self):
        self.device(A, driver=None)
        self.seed_state(A + "\n")
        shutil.rmtree(self.driver)
        for phase in ("pre", "post"):
            self.assertIn("xhci_hcd driver unavailable", self.call(phase))
            self.assertEqual(self.state.read_text(), A + "\n")
        self.assertEqual(self.actions(), [])

    def test_bind_success_without_change_keeps_state(self):
        self.device(A, driver=None)
        self.seed_state(A + "\n")
        stderr = self.call("post", failures={"bind:" + A: "no_change"})
        self.assertIn("not bound; keeping state", stderr)
        self.assertFalse(self.bound(A))
        self.assertEqual(self.recorded(), [A])
        self.assertEqual(self.actions(), [("bind", A)])

    def test_atomic_pre_failure_and_failed_rollback_are_reported(self):
        self.device(A)
        self.device(B, driver=None)
        self.seed_state(B + "\n")
        self.tool("mv", "import sys\nsys.exit(1)\n")
        stderr = self.call(failures={"bind:" + A: "error"})
        self.assertIn("cannot atomically replace state", stderr)
        self.assertIn("rollback failed; manual recovery needed", stderr)
        self.assertFalse(self.bound(A))
        self.assertEqual(self.recorded(), [B])
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])
        self.assertEqual(list(self.state_dir.iterdir()), [self.state])

    def test_atomic_partial_post_failure_retains_original_for_retry(self):
        self.device(A, driver=None)
        self.device(B, driver=None)
        original = A + "\n" + B + "\n"
        self.seed_state(original)
        self.tool("mv", "import sys\nsys.exit(1)\n")
        stderr = self.call("post", failures={"bind:" + B: "error"})
        self.assertIn("cannot atomically replace state", stderr)
        self.assertTrue(self.bound(A))
        self.assertFalse(self.bound(B))
        self.assertEqual(self.state.read_text(), original)
        self.assertEqual(list(self.state_dir.iterdir()), [self.state])
        # The second post skips A and removes state after restoring B;
        # there is no replacement to perform in the all-success case.
        self.call("post")
        self.assertFalse(self.state.exists())
        self.assertEqual(self.actions(), [("bind", A), ("bind", B), ("bind", B)])

    def test_zero_or_one_argument_is_noop(self):
        self.device(A)
        for args in ([], ["pre"], ["post"]):
            with self.subTest(args=args):
                result = subprocess.run([str(HOOK), *args], env=self.env,
                                        capture_output=True, text=True, timeout=16)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("unknown", result.stderr)
        self.assertEqual(self.actions(), [])
        self.assertFalse(self.state_dir.exists())

    def test_relative_root_is_rejected(self):
        self.device(A)
        for phase in ("pre", "post"):
            self.assertIn("invalid root", self.call(phase, extra_env={"SKLO_SLEEP_ROOT": "."}))
        self.assertEqual(self.actions(), [])
        self.assertFalse(self.state_dir.exists())

    def test_root_with_multiple_trailing_slashes(self):
        self.device(A)
        env = {"SKLO_SLEEP_ROOT": str(self.root) + "////"}
        self.call(extra_env=env)
        self.assertEqual(self.recorded(), [A])
        self.call("post", extra_env=env)
        self.assertTrue(self.bound(A))
        self.assertFalse(self.state.exists())
        self.assertEqual(self.actions(), [("unbind", A), ("bind", A)])

    def test_empty_state_and_existing_directory_without_state_are_noops(self):
        self.device(A, driver=None)
        self.seed_state("")
        self.assertEqual(self.call("post"), "")
        self.assertFalse(self.state.exists())
        self.assertEqual(self.call("post"), "")
        shutil.rmtree(self.driver)
        self.assertEqual(self.call("post"), "")
        self.assertEqual(self.actions(), [])
        self.assertEqual(list(self.state_dir.iterdir()), [])

    def test_duplicate_state_does_not_repeat_bind_or_remaining_address(self):
        self.device(A, driver=None)
        self.device(B, driver=None)
        self.seed_state(A + "\n" + A + "\n" + B + "\n" + B + "\n")
        self.call("post", failures={"bind:" + B: "error"})
        self.assertEqual(self.actions(), [("bind", A), ("bind", B), ("bind", B)])
        self.assertEqual(self.recorded(), [B])
        self.call("post")
        self.assertFalse(self.state.exists())
        self.assertTrue(self.bound(A) and self.bound(B))

    def test_blank_state_lines_are_rejected_before_any_write(self):
        self.device(A)
        for contents in ("\n", A + "\n\n", "\n" + A + "\n"):
            with self.subTest(contents=contents):
                self.seed_state(contents)
                for phase in ("pre", "post"):
                    stderr = self.call(phase)
                    self.assertIn("invalid device address", stderr)
                    self.assertNotIn("state retained", stderr)
                self.assertEqual(self.state.read_text(), contents)
        self.assertEqual(self.actions(), [])


if __name__ == "__main__":
    unittest.main()
