# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the real hook on synthetic sysfs, /dev/dri and /proc only."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
HOOK = SYSTEM / "usr/local/sbin/sklo-gpu-release"
UNIT = SYSTEM / "etc/systemd/system/sklo-gpu-release.service"
BDF = "0000:00:02.0"


class GpuReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.driver = self.root / "sys/bus/pci/drivers/i915"
        self.driver.mkdir(parents=True)
        self.device = self.driver / BDF
        self.device.mkdir()
        self.unbind = self.driver / "unbind"
        self.unbind.touch()
        self.dri = self.root / "dev/dri"
        self.dri.mkdir(parents=True)
        self.proc = self.root / "proc"
        self.proc.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.log = self.root / "log"
        self.env = dict(os.environ, SKLO_GPU_ROOT=str(self.root),
                        SKLO_GPU_WAIT_S="5", TEST_GPU_LOG=str(self.log),
                        PATH=str(self.bin)+os.pathsep+os.environ["PATH"])
        self.tool("logger", '''#!/bin/sh
[ "$1" = -t ] && [ "$2" = sklo-gpu-release ] && [ "$3" = -- ] || exit 1
printf '%s\\n' "$4" >> "$TEST_GPU_LOG"
''')

    def tool(self, name, content):
        path = self.bin / name
        path.write_text(content)
        path.chmod(0o755)

    def holder(self, pid, comm, name, fd=3):
        process = self.proc / str(pid)
        (process / "fd").mkdir(parents=True, exist_ok=True)
        (process / "comm").write_text(comm + "\n")
        target = self.dri / name
        target.touch()
        link = process / "fd" / str(fd)
        link.symlink_to(target)
        return link

    def start(self, wait=5):
        env = dict(self.env, SKLO_GPU_WAIT_S=str(wait))
        self.assertEqual(Path(env["SKLO_GPU_ROOT"]), self.root)
        self.assertNotEqual(self.root, Path("/"))
        p = subprocess.Popen([str(HOOK)], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        def finish():
            if p.poll() is None:
                p.kill()
            p.communicate(timeout=10)
        self.addCleanup(finish)
        return p

    def complete(self,p):
        out,err = p.communicate(timeout=10)
        self.assertEqual(p.returncode,0,err)
        self.assertEqual(out,"")
        return self.log.read_text() if self.log.exists() else ""

    def call(self,wait=5):
        return self.complete(self.start(wait))

    def test_free_immediate_and_unrelated_fd(self):
        self.holder(123,"unrelated","not-a-drm-node")
        started=time.monotonic()
        log=self.call()
        self.assertLess(time.monotonic()-started,2.0)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")
        self.assertEqual(log,"unbinding i915 before shutdown\n")

    def test_wait_for_release_without_warning(self):
        link=self.holder(101,"sway","card0")
        started=time.monotonic()
        p=self.start()
        time.sleep(1)
        self.assertIsNone(p.poll())
        self.assertEqual(self.unbind.read_text(),"")
        link.unlink()
        log=self.complete(p)
        self.assertGreaterEqual(time.monotonic()-started,1)
        self.assertLess(time.monotonic()-started,4.5)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")
        self.assertEqual(log,"unbinding i915 before shutdown\n")

    def test_timeout_logs_card_render_and_unique_pids_then_unbind(self):
        self.holder(101,"sway","card0")
        self.holder(101,"sway","renderD128",4)
        self.holder(202,"seatd","renderD129")
        started=time.monotonic()
        log=self.call(1)
        elapsed=time.monotonic()-started
        self.assertGreaterEqual(elapsed,.85)
        self.assertLess(elapsed,3)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")
        self.assertEqual(log.count("WARNING:"),1)
        self.assertEqual(log.count("PID=101 comm=sway"),1)
        self.assertIn("PID=202 comm=seatd",log)
        self.assertTrue(log.endswith("unbinding i915 before shutdown\n"))

    def test_absent_driver_and_already_detached(self):
        self.device.rmdir()
        self.assertEqual(self.call(),"")
        self.assertEqual(self.unbind.read_text(),"")
        shutil.rmtree(self.driver)
        self.assertEqual(self.call(),"")
        self.assertFalse(self.driver.exists())

    def test_detaches_elsewhere_during_wait(self):
        self.holder(101,"sway","card0")
        p=self.start(1)
        time.sleep(.25)
        self.device.rmdir()
        log=self.complete(p)
        self.assertNotIn("\nunbinding i915 before shutdown",log)
        self.assertEqual(self.unbind.read_text(),"")

    def test_stalled_scan_is_bounded_and_not_claimed_free(self):
        self.holder(101,"sway","card0")
        self.tool("find","#!/bin/sh\nsleep 10\n")
        started=time.monotonic()
        log=self.call(1)
        self.assertLess(time.monotonic()-started,3)
        self.assertIn("no completed scan",log)
        self.assertIn("WARNING:",log)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")

    def test_failed_scan_is_not_treated_as_free(self):
        self.holder(101,"sway","card0")
        self.tool("find","#!/bin/sh\nexit 1\n")
        log=self.call(1)
        self.assertIn("scan incomplete",log)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")

    def test_missing_comm_and_unbind_failure(self):
        self.holder(303,"gone","renderD128")
        (self.proc/"303/comm").unlink()
        self.unbind.unlink()
        self.unbind.mkdir()
        log=self.call(1)
        self.assertIn("PID=303 comm=?",log)
        self.assertIn("WARNING: i915 unbind write failed",log)

    def test_service_order_only(self):
        sections={}
        for line in UNIT.read_text().splitlines():
            line=line.strip()
            if line.startswith("[") and line.endswith("]"):
                section=line[1:-1]
                sections[section]={}
            elif line and not line.startswith("#"):
                key,value=line.split("=",1)
                sections[section].setdefault(key,[]).append(value)
        unit=sections["Unit"]
        self.assertEqual(set(" ".join(unit["Before"]).split()),
                         {"sklo-shell.service","seatd.service"})
        self.assertEqual(unit["After"],["systemd-modules-load.service"])
        self.assertNotIn("Wants",unit)
        self.assertNotIn("Requires",unit)
        self.assertEqual(sections["Service"]["TimeoutStopSec"],["20"])
        self.assertEqual(sections["Install"]["WantedBy"],["multi-user.target"])


if __name__=="__main__":
    unittest.main()
