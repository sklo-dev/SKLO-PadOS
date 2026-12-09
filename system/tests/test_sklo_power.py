# SPDX-License-Identifier: GPL-2.0-or-later
"""Use real Unix sockets, isolated files and a fake power command runner."""
import contextlib
import fcntl
from concurrent.futures import ThreadPoolExecutor
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, mock_open, patch


SYSTEM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYSTEM / "usr/local/lib/sklo"))
import sklo_volume

if Path(sklo_volume.__file__).resolve() != SYSTEM / "usr/local/lib/sklo/sklo_volume.py":
    raise ImportError(f"expected repository sklo_volume, got {sklo_volume.__file__}")


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(SYSTEM / path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


helper = load("sklo_power_helper_fixture", "usr/local/sbin/sklo-power-helper")
cli = load("sklo_power_cli_fixture", "usr/local/bin/sklo-power")
STATUS = b'{"op":"status"}'
MODE = b'{"op":"charge-mode","mode":"perm"}'
FIRMWARE = b'{"op":"power","action":"firmware"}'
GRUB = b'{"op":"reboot-kernel","id":"cp1"}'
SYSTEMD_BOOT = b'{"op":"reboot-kernel","id":"debian"}'
KERNELS = (
    "kernel.cp1=SKLO CP1|grub|advanced_menu>linux_cp1\n"
    "kernel.debian=Debian|systemd-boot|debian_13.conf\n"
)
SOFT_REBOOT = ("/usr/bin/systemctl", "soft-reboot")
REBOOT = ("/usr/bin/systemctl", "reboot")
FIRMWARE_FLAG = (
    "/usr/bin/busctl", "--system", "--allow-interactive-authorization=no", "call",
    "org.freedesktop.login1", "/org/freedesktop/login1", "org.freedesktop.login1.Manager",
    "SetRebootToFirmwareSetup", "b",
)
GRUB_STAGE = ("/usr/sbin/grub-reboot", "advanced_menu>linux_cp1")
GRUB_CLEAR = ("/usr/bin/grub-editenv", "/boot/grub/grubenv", "unset", "next_entry")
SYSTEMD_BOOT_STAGE = ("/usr/bin/bootctl", "set-oneshot", "debian_13.conf")
SYSTEMD_BOOT_CLEAR = ("/usr/bin/bootctl", "set-oneshot", "")
ONESHOTS = ((GRUB, GRUB_STAGE, GRUB_CLEAR), (SYSTEMD_BOOT, SYSTEMD_BOOT_STAGE, SYSTEMD_BOOT_CLEAR))
STORE = ("/usr/sbin/alsactl", "store", "chtbswrt5659")


class UnitTests(unittest.TestCase):
    def test_sandbox_reallows_pipes_and_grants_grub_directory_write_access(self):
        unit = (SYSTEM / "etc/systemd/system/sklo-power@.service").read_text().splitlines()
        filters = [line for line in unit if line.startswith("SystemCallFilter=")]
        self.assertIn("SystemCallFilter=~@resources @keyring @ipc @setuid", filters)
        self.assertEqual(filters[-1], "SystemCallFilter=pipe pipe2")
        self.assertIn("ReadWritePaths=-/boot/grub", unit)
        self.assertNotIn("ReadWritePaths=-/boot/grub/grubenv", unit)

    def test_alsa_sandbox_is_narrow(self):
        unit = (SYSTEM / "etc/systemd/system/sklo-power@.service").read_text().splitlines()
        for value in ("PrivateDevices=no", "DevicePolicy=closed", "DeviceAllow=char-alsa rw",
                      "SystemCallFilter=~@raw-io", "StateDirectory=sklo", "StateDirectoryMode=0755",
                      "User=root", "Group=root", "ReadOnlyPaths=/dev", "NoExecPaths=/dev",
                      "InaccessiblePaths=-/dev/shm",
                      "ProtectSystem=strict", "CapabilityBoundingSet=", "UMask=0077"):
            self.assertIn(value, unit)
        self.assertNotIn("PrivateDevices=yes", unit)
        self.assertNotIn("ReadWritePaths=-/var/lib/sklo", unit)
        self.assertFalse(any(line.startswith("BindPaths=") for line in unit))
        self.assertEqual([x for x in unit if x.startswith("DeviceAllow=")], ["DeviceAllow=char-alsa rw"])

    def test_alsa_write_paths_are_optional(self):
        unit = (SYSTEM / "etc/systemd/system/sklo-power@.service").read_text().splitlines()
        alsa_paths = [path for line in unit if line.startswith("ReadWritePaths=")
                      for path in line.split("=", 1)[1].split()
                      if path.lstrip("-") in ("/var/lib/alsa", "/run/lock")]
        self.assertCountEqual(alsa_paths, ["-/var/lib/alsa", "-/run/lock"])

    def test_alsa_store_child_writes_readable_state_with_restrictive_parent_umask(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "asound.state"
            command = (
                sys.executable, "-c",
                "import os, sys; p = sys.argv[1]; open(p + '.new', 'w').close(); os.replace(p + '.new', p)",
                str(path),
            )
            previous = os.umask(0o077)
            try:
                with patch.object(sklo_volume, "STORE_COMMAND", command):
                    helper.execute(command)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o644)
                other = path.with_name("other-command")
                helper.execute((*command[:-1], str(other)))
                self.assertEqual(stat.S_IMODE(other.stat().st_mode), 0o600)
                parent = path.with_name("parent")
                parent.touch(mode=0o666)
                self.assertEqual(stat.S_IMODE(parent.stat().st_mode), 0o600)
            finally:
                os.umask(previous)


class HelperTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for path, mode in (("etc", 0o755), ("etc/sklo", 0o755), ("run", 0o755),
                           ("run/sklo-charge", 0o755), ("run/sklo-power", 0o700), ("volume", 0o755)):
            directory = root / path
            directory.mkdir()
            directory.chmod(mode)
        self.mode = root / "run/sklo-charge/mode"
        self.mode.write_bytes(b"default")
        self.mode.chmod(0o644)
        self.config = root / "etc/sklo/power.conf"
        self.write_config(KERNELS)
        self.volume = root / "volume/volume"
        self.volume.write_bytes(b"11")
        self.volume.chmod(0o644)
        self.store = helper.Store(etc=root / "etc", run=root / "run",
                                  owner=os.geteuid(), group=os.getegid(), volume_path=self.volume)
        self.log = Mock()
        self.authorize = Mock(return_value=True)
        self.runner = Mock()
        # A test that forgets to inject the runner must still never execute a command.
        guard = patch.object(helper, "execute", side_effect=AssertionError("live command"))
        guard.start()
        self.addCleanup(guard.stop)

    def write_config(self, value):
        self.config.write_text(value, encoding="utf-8")
        self.config.chmod(0o644)

    def serve(self, server, timeout=0.2):
        helper.serve(server, store=self.store, log=self.log, authorize=self.authorize,
                     runner=self.runner, release=lambda: "6.12.118-fixture", timeout=timeout)

    def exchange(self, request, *, eof=True, timeout=0.2):
        client, server = socket.socketpair()
        with client, server:
            client.settimeout(1)
            client.sendall(request)
            if eof:
                client.shutdown(socket.SHUT_WR)
            self.serve(server, timeout)
            with client.makefile("rb") as stream:
                return stream.readline(16385)

    def test_strict_requests(self):
        for request in (
            b'[]', b'null', b'{}', b'\xff', b'{"op":', b'{"op":"unknown"}',
            b'{"op":true}', b'{"op":[]}', b'{"op":{"value":"power"}}',
            b'{"op":"status","op":"status"}', b'{"op":"status","extra":0}',
            b'{"op":"charge-mode"}', b'{"op":"charge-mode","mode":null}',
            b'{"op":"charge-mode","mode":"fast","mode":"fast"}',
            b'{"op":"power","action":1}', b'{"op":"power","action":["reboot"]}',
            b'{"op":"power","action":"poweroff","argv":["override"]}',
            b'{"op":"reboot-kernel","id":{"id":"cp1"}}',
        ):
            with self.subTest(request=request):
                self.assertEqual(self.exchange(request + b"\n"), b"ERR json\n")
        for request in (
            b'{"op":"charge-mode","mode":"urgent"}',
            b'{"op":"power","action":"suspend"}',
            b'{"op":"reboot-kernel","id":"--help"}',
            b'{"op":"reboot-kernel","id":"absent"}',
        ):
            with self.subTest(request=request):
                self.assertEqual(self.exchange(request + b"\n"), b"ERR range\n")
        self.runner.assert_not_called()
        self.assertEqual(self.mode.read_bytes(), b"default")

    def test_line_limit_includes_lf(self):
        line = STATUS.ljust(255, b" ")
        self.assertEqual(json.loads(self.exchange(line + b"\n"))["mode"], "default")
        self.assertEqual(self.exchange(line + b" \n"), b"ERR size\n")
        self.assertEqual(self.exchange(line + b" ", eof=False), b"ERR size\n")
        self.assertEqual(self.exchange(STATUS), b"ERR json\n")
        self.assertEqual(self.exchange(STATUS + b"\n" + MODE + b"\n"), b"ERR json\n")
        self.assertEqual(self.mode.read_bytes(), b"default")

    def test_incomplete_open_request_times_out(self):
        self.assertEqual(self.exchange(STATUS, eof=False, timeout=0.02), b"ERR timeout\n")
        self.runner.assert_not_called()

    def test_reads_real_peer_credentials_before_dispatch(self):
        self.authorize.return_value = False
        self.assertEqual(self.exchange(b'{"op":"power","action":"poweroff"}\n'), b"ERR peer\n")
        self.authorize.assert_called_once_with(os.geteuid(), os.getegid())
        self.runner.assert_not_called()

    def test_uid_gid_and_group_membership_policy(self):
        account = SimpleNamespace(pw_uid=1000, pw_gid=100)
        group = SimpleNamespace(gr_gid=123)
        with (patch.object(helper.pwd, "getpwnam", return_value=account) as lookup,
              patch.object(helper.grp, "getgrnam", return_value=group) as lookup_group,
              patch.object(helper.os, "getgrouplist", return_value=[100, 123]) as memberships):
            for uid, gid, allowed in ((1000, 100, True), (1000, 123, True),
                                      (1000, 234, False), (1001, 123, False), (0, 123, False)):
                with self.subTest(uid=uid, gid=gid):
                    self.assertIs(helper.authorized(uid, gid), allowed)
            lookup.assert_called_with("andriy")
            lookup_group.assert_called_with("sklo-power")
            memberships.assert_called_with("andriy", 100)
            memberships.return_value = [100]
            self.assertFalse(helper.authorized(1000, 100))
            self.authorize.side_effect = KeyError("account unavailable")
            self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR peer\n")

    def test_status_returns_only_public_kernel_fields(self):
        self.assertEqual(json.loads(self.exchange(STATUS + b"\n")), {
            "mode": "default",
            "kernel": "6.12.118-fixture",
            "volume": 11,
            "kernels": [{"id": "cp1", "label": "SKLO CP1"}, {"id": "debian", "label": "Debian"}],
        })
        self.runner.assert_not_called()

    def test_volume_strict_type_range_and_keys(self):
        for obj in ({"op":"volume","level":True},{"op":"volume","level":False},
                    {"op":"volume","level":1.0},{"op":"volume","level":"8"},
                    {"op":"volume","level":None},{"op":"volume"},
                    {"op":"volume","level":8,"extra":0}):
            with self.subTest(obj=obj):
                self.assertEqual(self.exchange(json.dumps(obj).encode()+b"\n"),b"ERR json\n")
        for level in (-1,17,10000000):
            self.assertEqual(self.exchange(json.dumps(dict(op="volume",level=level)).encode()+b"\n"),b"ERR range\n")
        self.assertEqual(self.exchange(b'{"op":"volume","level":1,"level":2}\n'),b"ERR json\n")
        self.runner.assert_not_called()
        self.assertEqual(self.volume.read_bytes(),b"11")

    def test_volume_all_levels_mixer_formula_and_atomic_file(self):
        previous=b"11"
        real_replace=os.replace
        def replace(src,dst,**kwargs):
            self.assertEqual(dst,"volume")
            self.assertEqual(self.volume.read_bytes(),previous)
            self.assertEqual(stat.S_IMODE(os.stat(src,dir_fd=kwargs["src_dir_fd"]).st_mode),0o644)
            return real_replace(src,dst,**kwargs)
        with patch.object(helper.os,"replace",side_effect=replace) as replace_mock:
            for level in range(17):
                expected=-1440 if level==0 else -450+30*(level-1)
                mixer=("/usr/bin/amixer","-q","-c","chtbswrt5659","--","cset",
                       "name=codec_out0 Gain 0 Volume",f"{expected},{expected}")
                def runner(argv):
                    self.assertIn(argv,(mixer,STORE))
                    self.assertEqual(self.volume.read_bytes(),previous if argv==mixer else str(level).encode())
                self.runner.reset_mock()
                self.runner.side_effect=runner
                self.assertEqual(self.exchange(json.dumps(dict(op="volume",level=level)).encode()+b"\n"),b"OK\n")
                self.assertEqual(self.runner.call_args_list,[call(mixer),call(STORE)])
                self.assertEqual(self.volume.read_bytes(),str(level).encode())
                info=self.volume.stat()
                self.assertEqual((stat.S_IMODE(info.st_mode),info.st_uid,info.st_gid),(0o644,os.geteuid(),os.getegid()))
                self.assertEqual(json.loads(self.exchange(STATUS+b"\n"))["volume"],level)
                previous=self.volume.read_bytes()
            self.assertEqual(replace_mock.call_count,17)
        self.assertEqual({p.name for p in self.volume.parent.iterdir()},{"volume","volume.lock"})

    def test_volume_mixer_failure_keeps_old_level_and_store_failure_reports_partial(self):
        req=b'{"op":"volume","level":8}\n'
        self.runner.side_effect=subprocess.CalledProcessError(1,["fixture"])
        self.assertEqual(self.exchange(req),b"ERR command\n")
        self.assertEqual(self.volume.read_bytes(),b"11")
        self.assertEqual(self.runner.call_count,1)
        self.runner.reset_mock()
        self.runner.side_effect=[None,subprocess.CalledProcessError(2,["fixture"])]
        self.assertEqual(self.exchange(req),b"ERR command\n")
        self.assertEqual(self.volume.read_bytes(),b"8")
        self.assertEqual(self.runner.call_count,2)
        self.assertEqual({p.name for p in self.volume.parent.iterdir()},{"volume","volume.lock"})

    def test_volume_replace_failure_and_unsafe_targets(self):
        req=b'{"op":"volume","level":8}\n'
        with patch.object(helper.os,"replace",side_effect=OSError("failure")):
            self.assertEqual(self.exchange(req),b"ERR io\n")
        self.assertEqual(self.volume.read_bytes(),b"11")
        self.assertEqual(self.runner.call_count,1)
        self.runner.reset_mock()
        target=self.volume.with_name("victim")
        target.write_bytes(b"untouched")
        self.volume.unlink()
        self.volume.symlink_to(target)
        self.assertEqual(self.exchange(req),b"ERR io\n")
        self.assertEqual(self.exchange(STATUS+b"\n"),b"ERR io\n")
        self.assertEqual(target.read_bytes(),b"untouched")
        self.volume.unlink()
        os.mkfifo(self.volume)
        self.assertEqual(self.exchange(req),b"ERR io\n")
        self.assertEqual(self.exchange(STATUS+b"\n"),b"ERR io\n")
        self.runner.assert_not_called()
        self.assertFalse(list(self.volume.parent.glob(".sklo-volume-*")))

    def test_volume_lock_shared_with_physical_writer(self):
        req=b'{"op":"volume","level":8}\n'
        fd=os.open(self.volume.parent/"volume.lock",os.O_RDWR|os.O_CREAT,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.exchange(req),b"ERR busy\n")
            self.runner.assert_not_called()
            self.assertEqual(self.volume.read_bytes(),b"11")
        finally:os.close(fd)
        self.assertEqual(self.exchange(req),b"OK\n")

    def test_shared_relative_volume_steps_clamp_and_use_same_lock(self):
        volume=self.store.volume
        for start,delta,expected in ((0,-1,0),(0,1,1),(15,1,16),(16,1,16),(16,-1,15)):
            volume.set(start,self.runner)
            self.runner.reset_mock()
            self.assertEqual(volume.step(delta,self.runner),expected)
            raw=-1440 if expected==0 else -450+30*(expected-1)
            self.assertEqual(self.runner.call_args_list,[
                call(("/usr/bin/amixer","-q","-c","chtbswrt5659","--","cset",
                      "name=codec_out0 Gain 0 Volume",f"{raw},{raw}")),
                call(STORE)])
            self.assertEqual(volume.get(),expected)
        fd=os.open(self.volume.parent/"volume.lock",os.O_RDWR)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.runner.reset_mock()
            with self.assertRaises(helper.VolumeError) as error:volume.step(1,self.runner)
            self.assertEqual(error.exception.args,("busy",))
            self.runner.assert_not_called()
            self.assertEqual(volume.get(),15)
        finally:os.close(fd)

    @patch.object(helper, "has_linux_immutable", return_value=True)
    def test_power_commands_and_kernel_staging_order(self, _capability):
        cases = (
            (b'{"op":"power","action":"poweroff"}', (), ("/usr/bin/systemctl", "poweroff")),
            (b'{"op":"power","action":"reboot"}', (), SOFT_REBOOT),
            (b'{"op":"power","action":"reboot-full"}', (), REBOOT),
            (FIRMWARE, ((*FIRMWARE_FLAG, "true"),), REBOOT),
            (GRUB, (GRUB_STAGE,), REBOOT),
            (SYSTEMD_BOOT, (SYSTEMD_BOOT_STAGE,), REBOOT),
        )
        for request, staging, action in cases:
            client, server = socket.socketpair()
            with self.subTest(request=request), client, server:
                calls = []

                def check_reply(argv):
                    client.setblocking(False)
                    if len(calls) < len(staging):
                        with self.assertRaises(BlockingIOError):
                            client.recv(64)
                    else:
                        self.assertEqual(client.recv(64), b"OK\n")
                    calls.append(argv)

                self.runner.side_effect = check_reply
                client.sendall(request + b"\n")
                self.serve(server)
                self.assertEqual(calls, [*staging, action])
                server.close()
                self.assertEqual(client.recv(64), b"")

    def test_failed_staging_blocks_reboot(self):
        for request, command, binary in ((GRUB, GRUB_STAGE, "grub-reboot"),
                                         (FIRMWARE, (*FIRMWARE_FLAG, "true"), "busctl")):
            with self.subTest(request=request):
                self.runner.reset_mock()
                self.log.reset_mock()
                self.runner.side_effect = subprocess.CalledProcessError(1, command, stderr="private details")
                self.assertEqual(self.exchange(request + b"\n"), b"ERR command\n")
                self.runner.assert_called_once_with(command)
                self.assertEqual(self.log.call_args_list, [
                    call(f"power command binary={binary}; returncode=1"),
                    call(f"power error=command; uid={os.geteuid()}"),
                ])

    def test_systemd_boot_requires_effective_immutable_capability(self):
        for status in ("CapEff:\t0000000000000100\nCapBnd:\t0000000000000200\n", "CapEff:\tbad!\n", ""):
            with self.subTest(status=status), patch("builtins.open", mock_open(read_data=status)):
                self.assertEqual(self.exchange(SYSTEMD_BOOT + b"\n"), b"ERR command\n")
        self.runner.assert_not_called()
        self.log.assert_any_call("power systemd-boot refused; CAP_LINUX_IMMUTABLE unavailable")
        with patch("builtins.open", mock_open(read_data="CapEff:\t0000000000000200\n")):
            self.assertTrue(helper.has_linux_immutable())

    def test_staged_nextroot_refuses_soft_reboot(self):
        nextroot=Path(self.store.run)/"nextroot"
        nextroot.mkdir()
        self.assertEqual(self.exchange(b'{"op":"power","action":"reboot"}\n'),b"ERR command\n")
        self.runner.assert_not_called()
        nextroot.rmdir()
        nextroot.symlink_to(nextroot.with_name("absent"))
        self.assertEqual(self.exchange(b'{"op":"power","action":"reboot"}\n'),b"ERR command\n")
        self.runner.assert_not_called()

    @patch.object(helper, "has_linux_immutable", return_value=True)
    def test_full_reboots_with_nextroot_set_child_environment(self, _capability):
        nextroot = Path(self.store.run) / "nextroot"
        nextroot.mkdir()
        observed_env = nextroot.with_name("env.json")
        base_env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}
        reboot_env = dict(base_env, SYSTEMCTL_SKIP_AUTO_SOFT_REBOOT="1",
                          SYSTEMCTL_SKIP_AUTO_KEXEC="1")
        self.runner = None  # Use the helper's real runner and execute().
        real_run = subprocess.run

        def run_fixture(argv, **kwargs):
            if argv == REBOOT:
                # Substitute a harmless child at the process boundary.
                observer = "import json, os, sys; open(sys.argv[1], 'w').write(json.dumps(dict(os.environ)))"
                real_run((sys.executable, "-c", observer, str(observed_env)), **kwargs)
            else:
                self.assertEqual(kwargs["env"], base_env)

        for request, staging in (
            (b'{"op":"power","action":"reboot-full"}', ()),
            (FIRMWARE, ((*FIRMWARE_FLAG, "true"),)),
            (GRUB, (GRUB_STAGE,)),
            (SYSTEMD_BOOT, (SYSTEMD_BOOT_STAGE,)),
        ):
            with self.subTest(request=request), patch.object(helper, "execute", sklo_volume.execute), \
                 patch.object(subprocess, "run", side_effect=run_fixture) as run, \
                 patch.dict(os.environ, {"SYSTEMCTL_SKIP_AUTO_KEXEC": "0", "SKLO_TEST_PARENT_ENV": "parent"}):
                self.assertEqual(self.exchange(request + b"\n"), b"OK\n")
                self.assertEqual([entry.args[0] for entry in run.call_args_list], [*staging, REBOOT])
                self.assertEqual(json.loads(observed_env.read_text()), reboot_env)
                self.assertEqual(os.environ["SYSTEMCTL_SKIP_AUTO_KEXEC"], "0")
                observed_env.unlink()

    def test_failed_power_ack_blocks_action(self):
        client, server = socket.socketpair()
        with client, server:
            client.sendall(b'{"op":"power","action":"poweroff"}\n')
            client.close()
            self.serve(server)
        self.runner.assert_not_called()

    def test_power_failure_after_ack_only_logs(self):
        self.runner.side_effect = subprocess.TimeoutExpired(SOFT_REBOOT, 5)
        self.assertEqual(self.exchange(b'{"op":"power","action":"reboot"}\n'), b"OK\n")
        self.runner.assert_called_once_with(SOFT_REBOOT)
        self.log.assert_any_call("power command binary=systemctl; timeout")
        self.log.assert_any_call(f"power error=command; uid={os.geteuid()}")

    @patch.object(helper, "has_linux_immutable", return_value=True)
    def test_disconnected_client_clears_oneshot_without_reboot(self, _capability):
        for request, stage, clear in ONESHOTS:
            client, server = socket.socketpair()
            with self.subTest(request=request), client, server:
                self.runner.reset_mock()
                self.log.reset_mock()
                client.sendall(request + b"\n")
                client.close()
                self.serve(server)
                self.assertEqual(self.runner.call_args_list, [call(stage), call(clear)])
                self.log.assert_any_call(f"power rollback completed; uid={os.geteuid()}")

    @patch.object(helper, "has_linux_immutable", return_value=True)
    def test_reboot_failure_clears_staged_target_under_lock(self, _capability):
        cases = (*ONESHOTS, (FIRMWARE, (*FIRMWARE_FLAG, "true"), (*FIRMWARE_FLAG, "false")))
        for request, stage, clear in cases:
            with self.subTest(request=request):
                self.runner.reset_mock()
                self.log.reset_mock()

                def check_lock(argv):
                    if argv == REBOOT:
                        raise subprocess.CalledProcessError(3, argv)
                    if argv == clear:
                        with self.assertRaisesRegex(helper.RequestError, "busy"), self.store.lock():
                            self.fail("rollback ran without the request lock")

                self.runner.side_effect = check_lock
                self.assertEqual(self.exchange(request + b"\n"), b"OK\n")
                self.assertEqual(self.runner.call_args_list, [call(stage), call(REBOOT), call(clear)])
                self.log.assert_any_call("power command binary=systemctl; returncode=3")
                self.log.assert_any_call(f"power rollback completed; uid={os.geteuid()}")

    def test_failed_rollback_logs_both_errors(self):
        self.runner.side_effect = [None, subprocess.CalledProcessError(3, REBOOT),
                                   subprocess.TimeoutExpired(GRUB_CLEAR, 5)]
        self.assertEqual(self.exchange(GRUB + b"\n"), b"OK\n")
        self.assertEqual(self.runner.call_args_list, [call(GRUB_STAGE), call(REBOOT), call(GRUB_CLEAR)])
        self.log.assert_any_call("power command binary=systemctl; returncode=3")
        self.log.assert_any_call("power command binary=grub-editenv; timeout")
        self.log.assert_any_call(f"power rollback failed; uid={os.geteuid()}")

    def test_mode_is_replaced_atomically_with_expected_owner_and_permissions(self):
        for mode in ("travel", "fast", "perm", "default"):
            with self.subTest(mode=mode), self.mode.open("rb") as old:
                before = self.mode.read_bytes()
                request = json.dumps({"op": "charge-mode", "mode": mode}).encode() + b"\n"
                with patch.object(helper.os, "replace", wraps=os.replace) as replace:
                    self.assertEqual(self.exchange(request), b"OK\n")
                replace.assert_called_once()
                self.assertEqual(replace.call_args.args[1], "mode")
                self.assertEqual(replace.call_args.kwargs["src_dir_fd"], replace.call_args.kwargs["dst_dir_fd"])
                self.assertEqual(old.read(), before)
                self.assertEqual(self.mode.read_bytes(), mode.encode())
                info = self.mode.stat()
                self.assertNotEqual(info.st_ino, os.fstat(old.fileno()).st_ino)
                self.assertEqual(stat.S_IMODE(info.st_mode), 0o644)
                self.assertEqual((info.st_uid, info.st_gid), (os.geteuid(), os.getegid()))
                self.assertEqual(list(self.mode.parent.iterdir()), [self.mode])
        self.runner.assert_not_called()

    def test_mode_rejects_symlink_and_fifo_without_touching_target(self):
        outside = self.mode.parent.parent / "other"
        outside.write_bytes(b"untouched")
        self.mode.unlink()
        self.mode.symlink_to(outside)
        self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR io\n")
        self.assertTrue(self.mode.is_symlink())
        self.assertEqual(outside.read_bytes(), b"untouched")
        self.mode.unlink()
        os.mkfifo(self.mode)
        self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR io\n")
        self.assertTrue(stat.S_ISFIFO(self.mode.lstat().st_mode))

    def test_mode_rejects_symlink_charge_directory(self):
        directory = self.mode.parent
        outside = directory.rename(directory.with_name("other-charge"))
        directory.symlink_to(outside, target_is_directory=True)
        self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR io\n")
        self.assertTrue(directory.is_symlink())
        self.assertEqual(list(outside.iterdir()), [outside / "mode"])
        self.assertEqual((outside / "mode").read_bytes(), b"default")

    def test_mode_rejects_multiple_hard_links(self):
        alias = self.mode.parent.with_name("other-mode")
        os.link(self.mode, alias)
        self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR io\n")
        self.assertEqual(self.mode.stat().st_nlink, 2)
        self.assertEqual(alias.read_bytes(), b"default")

    def test_missing_mode_is_not_created(self):
        self.mode.unlink()
        self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR io\n")
        self.assertEqual(list(self.mode.parent.iterdir()), [])

    def test_mode_rejects_foreign_owner_and_writable_group(self):
        def foreign_stat(name, **kwargs):
            info = original_stat(name, **kwargs)
            fields = list(info)
            fields[4] = os.geteuid() + 1
            return os.stat_result(fields)

        original_stat = os.stat
        with patch.object(helper.os, "stat", side_effect=foreign_stat), \
                patch.object(helper.os, "replace") as replace:
            self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        replace.assert_not_called()
        self.mode.chmod(0o664)
        self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        self.assertEqual(self.mode.read_bytes(), b"default")

    def test_failed_replace_preserves_mode_and_removes_temporary_file(self):
        before = self.mode.stat()
        with patch.object(helper.os, "replace", side_effect=PermissionError) as replace:
            self.assertEqual(self.exchange(MODE + b"\n"), b"ERR io\n")
        replace.assert_called_once()
        self.assertEqual(self.mode.stat().st_ino, before.st_ino)
        self.assertEqual(self.mode.read_bytes(), b"default")
        self.assertEqual(list(self.mode.parent.iterdir()), [self.mode])

    def test_write_refused_while_another_request_holds_lock(self):
        with self.store.lock():
            self.assertEqual(self.exchange(MODE + b"\n"), b"ERR busy\n")
            self.assertEqual(self.mode.read_bytes(), b"default")
        self.assertEqual(self.exchange(MODE + b"\n"), b"OK\n")

    def test_config_ignores_invalid_rows_and_discards_duplicate_id(self):
        self.write_config(
            "SCREEN_OFF_AFTER=120\n# comment\n"
            "broken PRIVATE\n"
            "kernel.dup=Original|grub|first\n"
            "kernel.dup=Duplicate|grub|second\n"
            "kernel.bad=Unsupported|other|entry\n"
            "kernel.path=Bad path|systemd-boot|dir/entry\n"
            "kernel.option=Bad option|grub|--help\n"
            "kernel.empty=Empty segment|grub|menu>>entry\n"
            "kernel.fields=Missing target|grub\n"
            "kernel.good=Добре|grub|menu>entry # comment\n"
        )
        self.assertEqual(json.loads(self.exchange(STATUS + b"\n"))["kernels"],
                         [{"id": "good", "label": "Добре"}])
        self.assertEqual([call.args[0] for call in self.log.call_args_list
                          if call.args[0].startswith("power config")], [
            "power config line=3 invalid", "power config line=5 duplicate",
            "power config line=6 invalid", "power config line=7 invalid",
            "power config line=8 invalid", "power config line=9 invalid",
            "power config line=10 invalid",
        ])
        self.assertEqual(self.exchange(b'{"op":"reboot-kernel","id":"dup"}\n'), b"ERR range\n")
        self.runner.assert_not_called()

    def test_config_limits_fields_and_number_of_choices(self):
        valid = f"kernel.{'i' * 32}={'a' * 80}|grub|{'x' * 255}\n"
        self.write_config(
            f"kernel.{'i' * 33}=Long ID|grub|entry\n"
            f"kernel.label={'a' * 81}|grub|entry\n"
            f"kernel.target=Long target|grub|{'x' * 256}\n"
            + valid + "".join(f"kernel.k{i}=Kernel {i}|grub|entry\n" for i in range(16))
        )
        expected = ["i" * 32] + [f"k{i}" for i in range(15)]
        self.assertEqual([item["id"] for item in json.loads(self.exchange(STATUS + b"\n"))["kernels"]],
                         expected)
        self.log.assert_any_call("power config line=20 limit")

    def test_config_byte_limit_and_missing_config(self):
        exact = KERNELS + "#" + "x" * (16384 - len(KERNELS) - 1)
        self.write_config(exact)
        self.assertEqual(len(json.loads(self.exchange(STATUS + b"\n"))["kernels"]), 2)
        self.write_config(exact + "x")
        self.assertEqual(self.exchange(STATUS + b"\n"), b"ERR io\n")
        self.config.unlink()
        self.assertEqual(json.loads(self.exchange(STATUS + b"\n"))["kernels"], [])
        self.assertEqual(self.exchange(b'{"op":"reboot-kernel","id":"cp1"}\n'), b"ERR range\n")
        self.runner.assert_not_called()


class CliTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "power.sock")

    def run_cli(self, args):
        output, error = io.StringIO(), io.StringIO()
        request = cli.request
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(error),
              patch.object(cli, "request", side_effect=lambda obj: request(obj, path=self.path))):
            try:
                code = cli.main(args)
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue(), error.getvalue()

    def exchange(self, args, response, expected_request):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(self.path)
            listener.listen(1)
            listener.settimeout(1)

            def serve_once():
                conn, _ = listener.accept()
                with conn:
                    conn.settimeout(1)
                    with conn.makefile("rb") as stream:
                        data = stream.readline(257)
                    conn.sendall(response)
                return data

            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(serve_once)
                result = self.run_cli(args)
                self.assertEqual(future.result(timeout=2), expected_request + b"\n")
        Path(self.path).unlink()
        return result

    def test_cli_power_choices(self):
        for action in ("reboot","reboot-full","poweroff","firmware"):
            with self.subTest(action=action), patch.object(cli,"request",return_value=0) as request:
                self.assertEqual(cli.main(["power",action]),0)
                request.assert_called_once_with(dict(op="power",action=action))

    def test_cli_status_and_ok(self):
        payload = {"mode": "fast", "kernel": "6.12.118", "volume": 11, "kernels": [{"id": "cp1", "label": "Ядро"}]}
        code, stdout, stderr = self.exchange(["status"], json.dumps(payload).encode() + b"\n", STATUS)
        self.assertEqual((code, json.loads(stdout), stderr), (0, payload, ""))
        self.assertEqual(self.exchange(["charge-mode", "perm"], b"OK\n", MODE), (0, "OK\n", ""))

    def test_cli_volume_values_and_local_rejection(self):
        for level in (0,8,16):
            expected=json.dumps(dict(op="volume",level=level),separators=(",",":")).encode()
            self.assertEqual(self.exchange(["volume",str(level)],b"OK\n",expected),(0,"OK\n",""))
        with patch.object(cli.socket,"socket") as connect:
            for value in ("-1","17","true","1.5","bad"):
                code,out,err=self.run_cli(["volume",value])
                self.assertEqual((code,out),(1,""))
                self.assertTrue(err.endswith("ERR arguments\n"))
        connect.assert_not_called()

    def test_cli_refusal_arguments_and_unavailable_socket(self):
        request = b'{"op":"reboot-kernel","id":"unknown"}'
        self.assertEqual(self.exchange(["reboot-kernel", "unknown"], b"ERR range\n", request),
                         (1, "", "ERR range\n"))
        code, stdout, stderr = self.run_cli(["power", "unknown"])
        self.assertEqual((code, stdout), (1, ""))
        self.assertTrue(stderr.endswith("ERR arguments\n"))
        self.assertEqual(self.run_cli(["status"]), (2, "", "ERR service\n"))

    def test_cli_reboot_kernel_rejects_invalid_id_before_socket(self):
        with patch.object(cli.socket, "socket") as connect:
            for ident in ("", "--override", "a/b", "a b", "a" * 33):
                with self.subTest(ident=ident):
                    self.assertEqual(self.run_cli(["reboot-kernel", "--", ident]), (1, "", "ERR range\n"))
        connect.assert_not_called()

    def test_cli_rejects_malformed_status(self):
        base = {"mode": "fast", "kernel": "6.12.118", "volume": 11, "kernels": [{"id": "cp1", "label": "CP1"}]}
        for value in (
            [], {k: v for k, v in base.items() if k != "volume"},
            dict(base, volume=False), dict(base, volume=1.0), dict(base, volume=-1), dict(base, volume=17),
            dict(base, mode=False), dict(base, mode="unknown"), dict(base, kernel=1),
            dict(base, kernel="bad\nrelease"), dict(base, kernels={}), dict(base, extra=True),
            dict(base, kernels=[{"id": 1, "label": "CP1"}]),
            dict(base, kernels=[{"id": "cp1", "label": 1}]),
            dict(base, kernels=[{"id": "--help", "label": "CP1"}]),
            dict(base, kernels=[{"id": "cp1", "label": "CP1", "loader": "grub"}]),
            dict(base, kernels=base["kernels"] * 2),
            dict(base, kernels=[{"id": f"k{i}", "label": "CP1"} for i in range(17)]),
        ):
            with self.subTest(value=value):
                self.assertEqual(self.exchange(["status"], json.dumps(value).encode() + b"\n", STATUS),
                                 (1, "", "ERR protocol\n"))
        for response in (
            b'OK\n', b'\xff\n', json.dumps(base).encode(),
            b'{"mode":"fast","mode":"fast","kernel":"release","kernels":[]}\n',
            b'{"mode":"fast","kernel":"release","kernels":[{"id":"cp1","id":"cp1","label":"CP1"}]}\n',
        ):
            with self.subTest(response=response):
                self.assertEqual(self.exchange(["status"], response, STATUS), (1, "", "ERR protocol\n"))


if __name__ == "__main__":
    unittest.main()
