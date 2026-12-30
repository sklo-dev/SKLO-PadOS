# SPDX-License-Identifier: GPL-2.0-or-later
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
SCRIPT = SYSTEM / "usr/local/sbin/sklo-coredump"


class CoredumpFilter(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = self.root / "var/lib/systemd/coredump"
        self.store.mkdir(parents=True)
        self.collector = self.root / "collector"
        self.collector.write_text('#!/bin/sh\necho "$*" > "$OUT"\ncat >> "$OUT"\n'
                                  '[ -z "${NEW:-}" ] || (sleep 1; echo x > "$NEW") > /dev/null 2>&1 &\n'
                                  'exit "${CODE:-0}"\n')
        self.collector.chmod(0o755)

    def run_for(self, comm, *args, code=0, new=""):
        (self.root / "proc/42").mkdir(parents=True, exist_ok=True)
        (self.root / "proc/42/comm").write_text(comm + "\n")
        out = self.root / "out"
        out.unlink(missing_ok=True)
        subprocess.run([SCRIPT, *(args or "42 1000 1000 11 123 0 pad 1 3".split())], input=b"CORE", check=not code,
                       timeout=10, env=dict(os.environ, SKLO_COREDUMP_ROOT=str(self.root),
                                           SKLO_COREDUMP_COLLECTOR=str(self.collector), OUT=str(out),
                                           SKLO_COREDUMP_WAIT="5" if new else "0", CODE=str(code),
                                           NEW=str(self.store / new) if new else ""))
        return out.read_text() if out.exists() else None

    def test_only_sway_is_collected_without_core_limit(self):
        self.assertEqual(self.run_for("sway"), "42 1000 1000 11 123 18446744073709551615 pad 1 3\nCORE")
        for comm in ("swaybg", "chrome", "python3", "sway "):
            self.assertIsNone(self.run_for(comm))
        self.assertIsNone(self.run_for("sway", "../1", *"1 1 11 1 0 h 1 3".split()))
        self.assertIsNone(self.run_for("sway", "42"))

    def test_removes_old_dumps_only_after_a_new_one_is_saved(self):
        for age, name in enumerate(("core.sway.new", "core.sway.mid", "core.sway.old", "core.other.x")):
            (self.store / name).write_text("x")
            os.utime(self.store / name, (1000 - age, 1000 - age))
        self.run_for("chrome")
        self.assertEqual(len(list(self.store.iterdir())), 4)
        self.run_for("sway", code=1)
        self.run_for("sway")  # the collector succeeded, but no file appeared
        self.assertEqual(len(list(self.store.iterdir())), 4)
        self.run_for("sway", new="core.sway.next")
        self.assertEqual({p.name for p in self.store.iterdir()}, {"core.sway.next", "core.sway.new", "core.other.x"})

    def test_kernel_rule_uses_the_filter(self):
        rule = (SYSTEM / "etc/sysctl.d/50-coredump.conf").read_text()
        self.assertIn("kernel.core_pattern=|/usr/local/sbin/sklo-coredump %P %u %g %s %t %c %h %d %F\n", rule)


if __name__ == "__main__":
    unittest.main()
