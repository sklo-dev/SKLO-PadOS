# SPDX-License-Identifier: GPL-2.0-or-later
"""057: verify the boot units and execute their shell snippets only with fake commands."""
import configparser
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
UNITS = SYSTEM / "etc/systemd/system"
SWAY = SYSTEM.parent / "shell/config/sway.conf"


def unit(name):
    config = configparser.ConfigParser(interpolation=None, strict=False)
    config.optionxform = str
    config.read(UNITS / name, encoding="utf-8")
    return config


class StartupUnits(unittest.TestCase):
    def test_graph_no_wait_cycle_and_recovery(self):
        conf = unit("sklo-shell.service")
        section = conf["Unit"]
        self.assertIn("getty@tty1.service", section["Conflicts"].split())
        self.assertIn("getty@tty1.service", section["After"].split())
        self.assertIn("plymouth-start.service", section["After"].split())
        self.assertNotIn("plymouth-quit-wait.service", section["After"].split())
        self.assertNotIn("plymouth-quit.service", section["After"].split())
        self.assertIn("plymouth-quit.service", section["Before"].split())
        self.assertNotIn("plymouth-quit.service", section["Conflicts"].split())
        self.assertIn("getty@tty2.service", section["Wants"].split())
        self.assertNotIn("getty@tty2.service", section["After"].split())
        self.assertIn("seatd.service", section["Wants"].split())
        self.assertEqual(section["OnFailure"], "sklo-shell-recovery.service")
        self.assertEqual(section["StartLimitBurst"], "3")
        self.assertEqual(section["StartLimitIntervalSec"], "180s")
        self.assertEqual(conf["Service"]["RestartMode"], "direct")
        self.assertEqual(conf["Service"]["TimeoutStartSec"], "40s")
        self.assertEqual(section["OnFailureJobMode"], "fail")
        self.assertEqual(conf["Install"]["WantedBy"], "graphical.target")
        timer = unit("sklo-splash-guard.timer")
        self.assertEqual(timer["Timer"]["OnActiveSec"], "35s")
        self.assertEqual(timer["Timer"]["Unit"], "sklo-splash-guard.service")
        self.assertEqual(timer["Timer"]["RemainAfterElapse"], "no")
        for name in ("sklo-splash-guard.timer", "sklo-splash-guard.service"):
            guard = unit(name)["Unit"]
            for target in ("plymouth-poweroff.service", "plymouth-reboot.service",
                           "plymouth-halt.service", "plymouth-kexec.service"):
                self.assertIn(target, guard["Before"].split())
                self.assertIn(target, guard["Conflicts"].split())
        self.assertEqual(unit("sklo-splash-guard.service")["Service"]["TimeoutStartSec"], "8s")

    def test_original_service_identity_and_audio_override(self):
        service = unit("sklo-shell.service")["Service"]
        for key, value in {
            "User": "andriy", "Group": "andriy", "SupplementaryGroups": "video render",
            "RuntimeDirectory": "sklo-shell", "RuntimeDirectoryMode": "0700",
            "WorkingDirectory": "/opt/sklo-shell",
            "ExecStart": "/usr/bin/dbus-run-session -- /usr/bin/sway -c /opt/sklo-shell/sway.conf",
            "Restart": "always", "RestartSec": "5",
        }.items():
            self.assertEqual(service[key], value)
        text = (UNITS / "sklo-shell.service").read_text()
        self.assertIn("Environment=LIBSEAT_BACKEND=seatd XDG_RUNTIME_DIR=/run/sklo-shell HOME=/home/andriy LANG=uk_UA.UTF-8 LANGUAGE=uk:en", text)
        self.assertIn("Environment=XCURSOR_PATH=/opt/sklo-shell/shell/cursors:", text)
        audio = (UNITS / "sklo-shell.service.d/025-audio.conf").read_text()
        self.assertIn("ExecStart=\nExecStart=/usr/bin/dbus-run-session -- /usr/bin/python3 /opt/sklo-shell/shell/bin/audio-session.py /usr/bin/sway -c /opt/sklo-shell/sway.conf", audio)
        self.assertIn("KillMode=control-group", audio)

    def test_sway_start_order(self):
        lines = [line.strip() for line in SWAY.read_text().splitlines()
                 if line.strip() and not line.startswith("#")]
        self.assertEqual(lines[0], "seat seat0 xcursor_theme sklo-start-transparent 24")
        self.assertEqual(lines[1], "output * bg /opt/sklo-shell/shell/startup/splash.png fill #000000")
        self.assertTrue((SWAY.parent.parent / "startup/splash.png").is_file())
        self.assertIn("seat seat0 hide_cursor 1000", lines)
        self.assertFalse(any("cursor move" in line for line in lines))
        watcher = lines.index("exec_always /usr/bin/python3 -B /opt/sklo-shell/shell/bin/startup-display.py --cursor")
        keyboard = lines.index("exec /opt/sklo-shell/shell/bin/osk-start.sh")
        osk = (SWAY.parent.parent / "bin/osk-start.sh").read_text()
        self.assertIn("exec env XCURSOR_THEME=default XCURSOR_SIZE=24 squeekboard", osk)
        main = next(i for i, line in enumerate(lines) if "/shell/main.py" in line)
        self.assertLess(watcher, keyboard)
        self.assertLess(keyboard, main)
        self.assertIn("XCURSOR_THEME=default XCURSOR_SIZE=24", lines[main])
        self.assertIn("QT_QPA_PLATFORM=wayland SKLO_LAYER_SHELL=1", lines[main])


class StartupCommands(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp)
        self.log = self.root / "calls"
        scripts = {
            "timeout": '#!/bin/sh\n[ "$1" = -k ] && [ "$2" = 1s ] || exit 99\nshift 3\nexec "$@"\n',
            "plymouth": '''#!/bin/sh
printf 'plymouth %s\\n' "$*" >> "$CALLS"
case "$*" in
    --ping) exit "${PING:-0}";;
    deactivate) exit "${DEACTIVATE:-0}";;
    'quit --retain-splash') exit "${RETAIN:-0}";;
    quit) exit 0;;
    *) exit 99;;
esac
''',
            "systemctl": '''#!/bin/sh
printf 'systemctl %s\\n' "$*" >> "$CALLS"
case "$*" in
    '--job-mode=fail start sklo-splash-guard.timer') exit "${GUARD:-0}";;
    'show -p ActiveState --value sklo-shell.service') printf '%s\n' "${STATE:-failed}";;
    '--job-mode=fail start getty@tty1.service') exit "${GETTY:-0}";;
    *) exit 99;;
esac
''',
            "chvt": '#!/bin/sh\nprintf "chvt %s\\n" "$*" >> "$CALLS"\n',
            "setlogcons": '#!/bin/sh\nprintf "setlogcons %s\\n" "$*" >> "$CALLS"\nexit "${LOGCONS:-0}"\n',
            "setterm": '#!/bin/sh\nprintf "setterm %s\\n" "$*" >> "$CALLS"\nprintf cleared\n',
            "setpriv": '''#!/bin/sh
printf 'setpriv %s\\n' "$*" >> "$CALLS"
exit "${READY:-0}"
''',
        }
        for name, script in scripts.items():
            path = self.root / name
            path.write_text(script)
            path.chmod(0o700)

    def execute(self, name, key, success=True, index=-1, **values):
        # Parse the actual service command; redirect every system command
        # to a fixture before executing the shell. Never invoke live units.
        lines = (UNITS / name).read_text().splitlines()
        value = [line.split("=", 1)[1] for line in lines if line.startswith(key + "=")][index]
        args = shlex.split(value)
        self.assertEqual(args[0].lstrip("-+"), "/bin/sh")
        self.assertEqual(args[1], "-c")
        self.assertEqual(len(args), 3)
        body = args[2].replace("$$", "$").replace("%%", "%")
        body = body.replace("/run/sklo-powerkey", str(self.root / "powerkey"))
        body = body.replace("/dev/tty1", str(self.root / "tty1"))
        for tool in ("timeout", "plymouth", "systemctl", "setpriv", "chvt", "setlogcons", "setterm"):
            body = body.replace("/usr/bin/" + tool, str(self.root / tool))
        self.log.write_text("")
        result = subprocess.run(["/bin/sh", "-c", body],
                                env=dict(os.environ, CALLS=str(self.log), **values),
                                capture_output=True, text=True, timeout=5)
        if success: self.assertEqual(result.returncode, 0, result.stderr)
        else: self.assertNotEqual(result.returncode, 0)
        return self.log.read_text().splitlines()

    def test_hidden_console_is_silenced_and_cleared_first(self):
        for code in ("0", "1"):
            self.assertEqual(self.execute("sklo-shell.service", "ExecStartPre", index=0, LOGCONS=code),
                             ["setterm --clear all", "setlogcons 12", "setterm --clear all"])
            self.assertEqual((self.root / "tty1").read_text(), "cleared")
            self.assertEqual((self.root / "tty12").read_text(), "cleared")

    def test_pre_no_daemon_skips_guard_and_deactivate(self):
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPre", PING="1"),
                         ["plymouth --ping"])

    def test_pre_deactivate_and_fallback(self):
        expected = ["plymouth --ping", "systemctl --job-mode=fail start sklo-splash-guard.timer",
                    "plymouth deactivate"]
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPre"), expected)
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPre", DEACTIVATE="1"),
                         expected + ["plymouth quit"])

    def test_guard_failure_never_deactivates(self):
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPre", GUARD="1"),
                         ["plymouth --ping", "systemctl --job-mode=fail start sklo-splash-guard.timer", "plymouth quit"])

    READY = "setpriv --reuid=andriy --regid=andriy --clear-groups --no-new-privs /usr/bin/python3 -I -B /opt/sklo-shell/shell/bin/startup-display.py --wait-output"

    def test_post_no_daemon_requires_readiness_on_restart(self):
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPost", PING="1"),
                         [self.READY, "plymouth --ping"])
        for code in ("1", "124"):
            self.assertEqual(self.execute("sklo-shell.service", "ExecStartPost", PING="1",
                                          READY=code, success=False), [self.READY, "plymouth quit"])

    def test_post_success_and_fallbacks(self):
        expected = [self.READY, "plymouth --ping"]
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPost"),
                         expected + ["plymouth quit --retain-splash"])
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPost", RETAIN="1"),
                         expected + ["plymouth quit --retain-splash", "plymouth quit"])
        self.assertEqual(self.execute("sklo-shell.service", "ExecStartPost", READY="124", success=False),
                         [self.READY, "plymouth quit"])

    def test_terminal_failure_restores_getty_after_plymouth(self):
        show = "systemctl show -p ActiveState --value sklo-shell.service"
        expected = [show, "plymouth quit", show, "systemctl --job-mode=fail start getty@tty1.service"]
        self.assertEqual(self.execute("sklo-shell-recovery.service", "ExecStart"), expected + ["chvt 1"])
        self.assertEqual(self.execute("sklo-shell-recovery.service", "ExecStart", STATE="activating"), [show])
        self.assertEqual(self.execute("sklo-shell-recovery.service", "ExecStart", GETTY="1", success=False), expected)

    def test_recovery_requests_backlight_only_after_successful_vt_switch(self):
        directory = self.root / "powerkey"
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
        self.execute("sklo-shell-recovery.service", "ExecStart", STATE="activating")
        self.assertFalse((directory/"wake").exists())
        self.execute("sklo-shell-recovery.service", "ExecStart", GETTY="1", success=False)
        self.assertFalse((directory/"wake").exists())
        self.execute("sklo-shell-recovery.service", "ExecStart")
        self.assertTrue((directory/"wake").is_file())
        self.assertFalse((directory/"wake").is_symlink())

    def test_stop_failure_and_independent_guard(self):
        self.assertEqual(self.execute("sklo-shell.service", "ExecStopPost",
                                      SERVICE_RESULT="success"), [])
        self.assertEqual(self.execute("sklo-shell.service", "ExecStopPost",
                                      SERVICE_RESULT="exit-code"), ["plymouth quit"])
        self.assertEqual(self.execute("sklo-splash-guard.service", "ExecStart"),
                         ["plymouth --ping", "plymouth quit"])
        self.assertEqual(self.execute("sklo-splash-guard.service", "ExecStart", PING="1"),
                         ["plymouth --ping"])


if __name__ == "__main__":
    unittest.main()
