# SPDX-License-Identifier: GPL-2.0-or-later
"""Run the real hook on synthetic sysfs, /dev/dri and /proc only."""
import os
from pathlib import Path
import shlex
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
        self.jobs = self.root / "jobs"
        self.jobs.write_text("42 reboot.target start waiting\n")
        self.env = dict(os.environ, SKLO_GPU_ROOT=str(self.root),
                        SKLO_GPU_WAIT_S="5", TEST_GPU_LOG=str(self.log),
                        PATH=str(self.bin)+os.pathsep+os.environ["PATH"])
        self.tool("systemctl", f'''#!/bin/sh
[ "$*" = "--system --no-pager --no-legend --full --plain list-jobs" ] || exit 1
cat {shlex.quote(str(self.jobs))}
''')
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

    def start(self, wait=5, relative_root=False):
        root = self.root.name if relative_root else str(self.root)
        env = dict(self.env, SKLO_GPU_WAIT_S=str(wait), SKLO_GPU_ROOT=root)
        self.assertNotEqual(self.root, Path("/"))
        p = subprocess.Popen([str(HOOK)], env=env, cwd=self.root.parent,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True)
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
        self.assertNotIn("unbinding i915 before shutdown",log)
        self.assertNotIn("proceeding with i915 unbind",log)
        self.assertEqual(self.unbind.read_text(),"")

    def test_stalled_scan_is_bounded_and_not_claimed_free(self):
        self.holder(101,"sway","card0")
        self.tool("find", "#!/bin/sh\ntrap '' TERM\nexec sleep 10\n")
        started=time.monotonic()
        log=self.call(1)
        elapsed = time.monotonic() - started
        self.assertGreaterEqual(elapsed, 1.75)
        self.assertLess(elapsed, 3)
        self.assertIn("no completed scan",log)
        self.assertIn("WARNING:",log)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")

    def test_failed_scan_is_not_treated_as_free(self):
        self.holder(101,"sway","card0")
        self.tool("find","#!/bin/sh\nexit 1\n")
        started = time.monotonic()
        log=self.call(1)
        self.assertGreaterEqual(time.monotonic() - started, .85)
        self.assertIn("scan incomplete",log)
        self.assertEqual(self.unbind.read_text(),BDF+"\n")

    def test_proc_without_pid_directories_is_incomplete(self):
        for empty in (True, False):
            with self.subTest(empty=empty):
                if not empty:
                    (self.proc / "sys").mkdir()
                    (self.proc / "123").touch()
                log = self.call(1)
                self.assertIn("(scan incomplete)", log)
                self.assertEqual(self.unbind.read_text(), BDF + "\n")
                self.log.unlink()
                self.unbind.write_text("")

    def test_invalid_wait_uses_five_seconds(self):
        args = self.root / "timeout.args"
        self.tool("timeout", f'''#!/bin/sh
printf '%s\\n' "$@" > {shlex.quote(str(args))}
''')
        for wait in ("0", "99", "abc"):
            with self.subTest(wait=wait):
                self.call(wait)
                self.assertEqual(args.read_text().splitlines(),
                                 ["-k", "1s", "5s", "/bin/sh", str(HOOK), "--wait"])
                args.unlink()

    def test_relative_root_exits_without_unbinding(self):
        self.holder(123, "unrelated", "not-a-drm-node")
        self.assertEqual(self.complete(self.start(relative_root=True)), "")
        self.assertEqual(self.unbind.read_text(), "")

    def test_disappearing_fd_directory_does_not_invalidate_scan(self):
        link = self.holder(101, "exiting", "card0")
        fd_dir = shlex.quote(str(link.parent))
        real_find = shlex.quote(shutil.which("find"))
        first_scan = shlex.quote(str(self.root / "first-scan"))
        self.tool("find", f'''#!/bin/sh
if [ ! -e {first_scan} ]; then
    touch {first_scan}
    exec {real_find} "$@"
fi
# Drop fd after the worker has chosen its find arguments.
rm -r {fd_dir} || exit 1
{real_find} "$@"
status=$?
mkdir {fd_dir} || exit 1
exit "$status"
''')
        started = time.monotonic()
        log = self.call(2)
        self.assertLess(time.monotonic() - started, 1.5)
        self.assertEqual(log, "unbinding i915 before shutdown\n")
        self.assertEqual(self.unbind.read_text(), BDF + "\n")

    def test_deleted_card1_target_counts_as_held(self):
        link = self.holder(101, "sway", "card1")
        link.unlink()
        link.symlink_to(self.dri / "card1 (deleted)")
        log = self.call(1)
        self.assertIn("PID=101 comm=sway", log)
        self.assertIn("proceeding with i915 unbind", log)
        self.assertEqual(self.unbind.read_text(), BDF + "\n")

    def test_missing_comm_and_unbind_failure(self):
        self.holder(303,"gone","renderD128")
        (self.proc/"303/comm").unlink()
        self.unbind.unlink()
        self.unbind.mkdir()
        log=self.call(1)
        self.assertIn("PID=303 comm=?",log)
        self.assertIn("WARNING: i915 unbind write failed",log)

    def test_hardware_targets_only(self):
        self.holder(123,"unrelated","not-a-drm-node")
        for target in ("reboot", "poweroff", "halt", "kexec"):
            with self.subTest(target=target):
                self.jobs.write_text(f"42 {target}.target start waiting\n")
                self.call()
                self.assertEqual(self.unbind.read_text(),BDF+"\n")
                self.unbind.write_text("")

    def test_soft_unknown_ambiguous_and_manual_stop_keep_driver(self):
        self.holder(123,"unrelated","not-a-drm-node")
        for jobs in ("42 soft-reboot.target start waiting\n",
                     "42 systemd-soft-reboot.service start running\n",
                     "42 reboot.target start waiting\n43 soft-reboot.target start waiting\n",
                     "42 reboot.target start waiting\n43 poweroff.target start waiting\n",
                     "42 reboot.target stop waiting\n",
                     "42 reboot.target start unknown\n",
                     "42 not-reboot.target start waiting\n",
                     "bad reboot.target start waiting\n",
                     "42 shutdown.target start waiting\n",
                     ""):
            with self.subTest(jobs=jobs):
                self.jobs.write_text(jobs)
                self.assertIn("keeping i915 attached", self.call())
                self.assertEqual(self.unbind.read_text(),"")
        self.tool("systemctl", "#!/bin/sh\nexit 1\n")
        self.assertIn("keeping i915 attached",self.call())
        self.assertEqual(self.unbind.read_text(),"")

    def test_manager_timeout_keeps_driver(self):
        self.tool("systemctl", "#!/bin/sh\ntrap '' TERM\nexec sleep 10\n")
        started=time.monotonic()
        self.assertIn("keeping i915 attached",self.call())
        self.assertLess(time.monotonic()-started,4.5)
        self.assertEqual(self.unbind.read_text(),"")

    def test_rechecks_jobs_after_drm_wait(self):
        link=self.holder(101,"sway","card0")
        p=self.start()
        time.sleep(.5)
        self.assertIsNone(p.poll())
        self.jobs.write_text("42 soft-reboot.target start waiting\n")
        link.unlink()
        self.assertIn("hardware shutdown no longer confirmed",self.complete(p))
        self.assertEqual(self.unbind.read_text(),"")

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
                         {"sklo-shell.service", "seatd.service", "shutdown.target",
                          "plymouth-poweroff.service", "plymouth-reboot.service",
                          "plymouth-halt.service", "plymouth-kexec.service"})
        self.assertEqual(unit["After"],["systemd-modules-load.service"])
        self.assertNotIn("Wants",unit)
        self.assertNotIn("Requires",unit)
        self.assertEqual(sections["Service"]["TimeoutStopSec"],["20"])
        self.assertEqual(sections["Install"]["WantedBy"],["multi-user.target"])


if __name__=="__main__":
    unittest.main()
