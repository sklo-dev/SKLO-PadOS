# SPDX-License-Identifier: GPL-2.0-or-later
"""Use real Unix sockets, isolated files and a fake power command runner."""
import contextlib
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
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, mock_open, patch


SYSTEM = Path(__file__).resolve().parents[1]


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


class UnitTests(unittest.TestCase):
    def test_sandbox_reallows_pipes_and_grants_grub_directory_write_access(self):
        unit = (SYSTEM / "etc/systemd/system/sklo-power@.service").read_text().splitlines()
        filters = [line for line in unit if line.startswith("SystemCallFilter=")]
        self.assertIn("SystemCallFilter=~@resources @keyring @ipc @setuid", filters)
        self.assertEqual(filters[-1], "SystemCallFilter=pipe pipe2")
        self.assertIn("ReadWritePaths=-/boot/grub", unit)
        self.assertNotIn("ReadWritePaths=-/boot/grub/grubenv", unit)


class HelperTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        for path, mode in (("etc", 0o755), ("etc/sklo", 0o755), ("run", 0o755),
                           ("run/sklo-charge", 0o755), ("run/sklo-power", 0o700)):
            directory = root / path
            directory.mkdir()
            directory.chmod(mode)
        self.mode = root / "run/sklo-charge/mode"
        self.mode.write_bytes(b"default")
        self.mode.chmod(0o644)
        self.config = root / "etc/sklo/power.conf"
        self.write_config(KERNELS)
        self.store = helper.Store(etc=root / "etc", run=root / "run",
                                  owner=os.geteuid(), group=os.getegid())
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
            "kernels": [{"id": "cp1", "label": "SKLO CP1"}, {"id": "debian", "label": "Debian"}],
        })
        self.runner.assert_not_called()

    @patch.object(helper, "has_linux_immutable", return_value=True)
    def test_power_commands_and_kernel_staging_order(self, _capability):
        cases = (
            (b'{"op":"power","action":"poweroff"}', (), ("/usr/bin/systemctl", "poweroff")),
            (b'{"op":"power","action":"reboot"}', (), REBOOT),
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

    def test_failed_power_ack_blocks_action(self):
        client, server = socket.socketpair()
        with client, server:
            client.sendall(b'{"op":"power","action":"poweroff"}\n')
            client.close()
            self.serve(server)
        self.runner.assert_not_called()

    def test_power_failure_after_ack_only_logs(self):
        self.runner.side_effect = subprocess.TimeoutExpired(REBOOT, 5)
        self.assertEqual(self.exchange(b'{"op":"power","action":"reboot"}\n'), b"OK\n")
        self.runner.assert_called_once_with(REBOOT)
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

    def test_cli_status_and_ok(self):
        payload = {"mode": "fast", "kernel": "6.12.118", "kernels": [{"id": "cp1", "label": "Ядро"}]}
        code, stdout, stderr = self.exchange(["status"], json.dumps(payload).encode() + b"\n", STATUS)
        self.assertEqual((code, json.loads(stdout), stderr), (0, payload, ""))
        self.assertEqual(self.exchange(["charge-mode", "perm"], b"OK\n", MODE), (0, "OK\n", ""))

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
        base = {"mode": "fast", "kernel": "6.12.118", "kernels": [{"id": "cp1", "label": "CP1"}]}
        for value in (
            [], dict(base, mode=False), dict(base, mode="unknown"), dict(base, kernel=1),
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
