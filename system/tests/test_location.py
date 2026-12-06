# SPDX-License-Identifier: GPL-2.0-or-later
"""Real Unix socketpair and temporary files, no root or system writes."""
import contextlib
import configparser
import fcntl
import importlib.machinery
import importlib.util
import io
import json
import os
from pathlib import Path
import socket
import stat
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, MagicMock

SYSTEM = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SYSTEM / "usr/local/lib/sklo"))
import sklo_location as reader


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(SYSTEM / path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


helper = load("location_helper_fixture", "usr/local/sbin/sklo-location-helper")
cli = load("location_cli_fixture", "usr/local/bin/sklo-location")
# Synthetic coordinates only, not a person's location.
SET = {"op": "set", "lat": -12.3456789, "lon": 123.4567891, "alt": 15, "acc": 5}


class ValidationTests(unittest.TestCase):
    def assert_code(self, data, code):
        with self.assertRaises(helper.RequestError) as caught:
            helper.decode(data)
        self.assertEqual(caught.exception.args, (code,))

    def test_boundaries_and_default_alt(self):
        for lat, lon, alt, acc in ((-90,-180,-500,1), (90,180,9000,100000)):
            values = dict(op="set",lat=lat,lon=lon,alt=alt,acc=acc)
            self.assertEqual(helper.decode(json.dumps(values).encode()), (lat,lon,alt,acc))
        values = {k:v for k,v in SET.items() if k != "alt"}
        self.assertEqual(helper.decode(json.dumps(values).encode())[2],0)
        self.assertIsNone(helper.decode(b'{"op":"clear"}'))

    def test_ranges_and_nonfinite(self):
        for key, values in (("lat",[-90.1,90.1]),("lon",[-180.1,180.1]),
                            ("alt",[-501,9001]),("acc",[0,100001])):
            for value in [*values,float("nan"),float("inf"),-float("inf"),10**200]:
                with self.subTest(key=key,value=value):
                    self.assert_code(json.dumps(dict(SET,**{key:value})).encode(),"range")

    def test_types_unknown_fields_and_duplicates(self):
        for key in ("lat","lon","alt","acc"):
            for value in (True,False,None,"2",[],{}):
                self.assert_code(json.dumps(dict(SET,**{key:value})).encode(),"json")
        for data in (b'[]',b'null',b'{}',b'{"op":"clear","lat":0}',b'{"op":"other"}',
                     b'{"op":"clear","op":"clear"}',b'\xff',b'{',
                     json.dumps(dict(SET,path="/etc/anything")).encode(),
                     json.dumps({k:v for k,v in SET.items() if k!="acc"}).encode()):
            self.assert_code(data,"json")

    def test_rounding(self):
        self.assertEqual(helper.payloads((-1.235,2.345,0,1)),
                         (b"-1.235000\n2.345000\n0\n1\n",b"-1.24\n2.35\n0\n1000\n"))
        self.assertEqual(helper.payloads((-0.00000001,0,0,4000))[1],
                         b"0.00\n0.00\n0\n4000\n")

    def test_altitude_precision_and_negative_zero(self):
        for alt, rounded in ((15.5, "16"), (-15.5, "-16"), (0.4, "0"), (-0.4, "0")):
            precise, approximate = helper.payloads((1, 2, alt, 5))
            self.assertEqual(precise.decode().splitlines()[2], str(alt))
            self.assertEqual(approximate.decode().splitlines()[2], rounded)
        for payload in helper.payloads((1, 2, -0.0, 5)):
            self.assertEqual(payload.decode().splitlines()[2], "0")


class StoreTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.chmod(tmp.name,0o700)
        self.etc=Path(tmp.name)/"etc"
        self.sklo=self.etc/"sklo"
        # Set each parent before creating its child, even for an all-denying umask.
        for directory in (self.etc,self.sklo):
            directory.mkdir(mode=0o755)
            os.chmod(directory,0o755)
        self.uid,self.gid=os.getuid(),os.getgid()
        self.config=self.sklo/"location.conf"
        self.config.write_text(f"# allowed\n{self.uid}\n")
        self.config.chmod(0o600)
        self.store=helper.Store(str(self.etc),self.uid,self.gid,self.gid)
        self.precise=self.sklo/"location.precise"
        self.approx=self.etc/"geolocation"
        self.logs=[]

    def request(self, obj=SET, *, raw=None, timeout=.2, close_write=False):
        data=raw if raw is not None else (json.dumps(obj)+"\n").encode()
        with contextlib.ExitStack() as stack:
            client,server=socket.socketpair()
            stack.enter_context(client)
            stack.enter_context(server)
            client.settimeout(2)
            if data:
                client.sendall(data)
            if close_write:
                client.shutdown(socket.SHUT_WR)
            helper.serve(server,self.store,self.logs.append,timeout=timeout)
            return client.recv(128)

    def test_real_peer_credentials_and_file_permissions(self):
        # Actual socketpair SO_PEERCRED; real file writes as fixture owner.
        with patch.object(helper.os,"fchown",wraps=os.fchown) as owner:
            self.assertEqual(self.request(),b"OK\n")
        self.assertEqual([x.args[1:] for x in owner.call_args_list],
                         [(self.uid,self.gid),(self.uid,self.gid)])
        self.assertEqual(self.precise.read_text(),"-12.345679\n123.456789\n15\n5\n")
        self.assertEqual(self.approx.read_text(),"-12.35\n123.46\n15\n1000\n")
        for path,mode in ((self.precise,0o640),(self.approx,0o644)):
            info=path.stat()
            self.assertEqual(stat.S_IMODE(info.st_mode),mode)
            self.assertEqual((info.st_uid,info.st_gid),(self.uid,self.gid))
        self.assertEqual(self.logs,[f"location updated; uid={self.uid}"])
        self.assertEqual(reader.read_location(self.approx),(-12.35,123.46,15,1000))

    def test_fchown_groups_and_fsync_before_replace(self):
        # Simulate different production group without acquiring privileges.
        self.store.precise_gid=43210
        with patch.object(helper.os,"fchown") as chown, \
             patch.object(helper.os,"replace",wraps=os.replace) as replace, \
             patch.object(helper.os,"fsync",wraps=os.fsync) as sync:
            def verify(src,dst,**kw):
                self.assertGreaterEqual(sync.call_count,2)
                fd=kw["src_dir_fd"]
                expected=0o640 if dst=="location.precise" else 0o644
                self.assertEqual(stat.S_IMODE(os.stat(src,dir_fd=fd).st_mode),expected)
                return real_replace(src,dst,**kw)
            real_replace=replace._mock_wraps
            replace.side_effect=verify
            self.assertEqual(self.request(),b"OK\n")
            self.assertEqual([c.args[1:] for c in chown.call_args_list],
                             [(self.uid,43210),(self.uid,self.gid)])
            self.assertEqual([c.args[1] for c in replace.call_args_list],
                             ["location.precise","geolocation"])
            self.assertEqual(sync.call_count,4)

    def test_peer_denied(self):
        self.config.write_text(str(self.uid+1)+"\n")
        self.assertEqual(self.request(),b"ERR peer\n")
        self.assertFalse(self.precise.exists())
        self.assertFalse(self.approx.exists())
        self.assertFalse((self.sklo/".location.lock").exists())

    def test_peer_query_error(self):
        with patch.object(helper,"peer_uid",side_effect=OSError("private")):
            self.assertEqual(self.request(),b"ERR peer\n")
        self.assertNotIn("private"," ".join(self.logs))

    def test_unsigned_uid(self):
        fake=MagicMock()
        fake.getsockopt.return_value=struct.pack("iII",123,3000000000,4)
        self.assertEqual(helper.peer_uid(fake),3000000000)

    def test_unsafe_config(self):
        for data in ("abc\n","4294967295\n","1;2\n","9"*4097,"١٠٠٠\n","１０００\n"):
            self.config.write_text(data)
            self.assertEqual(self.request(),b"ERR io\n")
        self.config.write_text(str(self.uid))
        self.config.chmod(0o666)
        self.assertEqual(self.request(),b"ERR io\n")
        self.config.unlink()
        self.config.symlink_to(self.etc/"missing")
        self.assertEqual(self.request(),b"ERR io\n")

    def test_utf8_config_comments(self):
        self.config.write_text(f"# Дозволені користувачі\n{self.uid} # Андрій\n", encoding="utf-8")
        self.assertEqual(self.request(), b"OK\n")
        self.config.write_bytes(b"#\xff\n" + str(self.uid).encode() + b"\n")
        self.assertEqual(self.request(), b"ERR io\n")

    def test_request_size_and_framing(self):
        self.assertEqual(self.request(raw=b" "*256+b"\n"),b"ERR size\n")
        self.assertEqual(self.request(raw=b" "*256),b"ERR size\n")
        line=b'{"op":"clear"}'
        self.assertEqual(self.request(raw=line+b" "*(255-len(line))+b"\n"),b"OK\n")
        self.assertEqual(self.request(raw=line,close_write=True),b"ERR json\n")
        self.assertEqual(self.request(raw=line+b"\n{}\n"),b"ERR json\n")

    def test_timeout(self):
        self.assertEqual(self.request(raw=b'{"op":',timeout=.04),b"ERR timeout\n")

    def test_fragmented_request(self):
        client,server=socket.socketpair()
        first_received=threading.Event()
        parts=[]
        class ObservedConnection:
            def __getattr__(self, name):
                return getattr(server, name)

            def recv(self, size):
                part=server.recv(size)
                parts.append(part)
                if b"".join(parts)==b'{"op":':
                    first_received.set()
                return part
        with client,server:
            client.settimeout(2)
            thread=threading.Thread(target=helper.serve,
                                    args=(ObservedConnection(),self.store,self.logs.append))
            thread.start()
            try:
                client.sendall(b'{"op":')
                self.assertTrue(first_received.wait(2))
                self.assertEqual(b"".join(parts), b'{"op":')
                client.sendall(b'"clear"}\n')
                self.assertEqual(client.recv(128),b"OK\n")
            finally:
                client.shutdown(socket.SHUT_WR)
                thread.join(2)
            self.assertFalse(thread.is_alive())
            self.assertGreaterEqual(len(parts), 2)

    def test_clear_and_idempotence(self):
        self.assertEqual(self.request(),b"OK\n")
        for _ in range(2):
            self.assertEqual(self.request({"op":"clear"}),b"OK\n")
            self.assertFalse(self.precise.exists())
            self.assertFalse(self.approx.exists())
        self.assertTrue(self.config.is_file())

    def test_target_symlinks_refused_before_any_mutation(self):
        victim=self.etc/"victim"
        victim.write_text("unchanged")
        victim.chmod(0o600)
        for target in (self.precise,self.approx):
            with self.subTest(target=target.name):
                target.symlink_to(victim)
                for obj in (SET,{"op":"clear"}):
                    self.assertEqual(self.request(obj),b"ERR io\n")
                    self.assertEqual(victim.read_text(),"unchanged")
                    self.assertTrue(target.is_symlink())
                target.unlink()
        self.assertFalse(self.precise.exists())
        self.assertFalse(self.approx.exists())

    def test_directory_symlink_and_write_permissions_refused(self):
        self.sklo.chmod(0o777)
        self.assertEqual(self.request(),b"ERR io\n")
        self.sklo.chmod(0o755)
        actual=self.sklo.with_name("actual")
        self.sklo.rename(actual)
        self.sklo.symlink_to(actual,target_is_directory=True)
        self.assertEqual(self.request(),b"ERR io\n")

    def test_group_writable_directory_refused(self):
        # A healthy fixture must work before each deliberately unsafe mutation.
        self.assertEqual(self.request(),b"OK\n")
        before=(self.precise.read_bytes(),self.approx.read_bytes())
        for directory in (self.etc,self.sklo):
            with self.subTest(directory=directory.name):
                directory.chmod(0o775)
                try:
                    for obj in (dict(SET,lat=80),{"op":"clear"}):
                        self.assertEqual(self.request(obj),b"ERR io\n")
                        self.assertEqual((self.precise.read_bytes(),self.approx.read_bytes()),before)
                finally:
                    directory.chmod(0o755)
                self.assertEqual(self.request(),b"OK\n")

    def test_nonregular_target_refused(self):
        os.mkfifo(self.approx)
        self.assertEqual(self.request(),b"ERR io\n")
        self.assertEqual(self.request({"op":"clear"}),b"ERR io\n")
        self.assertFalse(self.precise.exists())

    def test_directory_lock_cannot_block_requests(self):
        fd=os.open(self.sklo,os.O_RDONLY|os.O_DIRECTORY)
        try:
            for kind in (fcntl.LOCK_SH, fcntl.LOCK_EX):
                fcntl.flock(fd,kind|fcntl.LOCK_NB)
                self.assertEqual(self.request(),b"OK\n")
                self.assertEqual(self.request({"op":"clear"}),b"OK\n")
        finally:
            os.close(fd)

    def test_concurrent_request_returns_busy(self):
        lock=self.sklo/".location.lock"
        fd=os.open(lock,os.O_CREAT|os.O_RDWR,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            for obj in (SET, {"op":"clear"}):
                self.assertEqual(self.request(obj),b"ERR busy\n")
        finally:
            os.close(fd)
        self.assertFalse(self.precise.exists())
        self.assertEqual(self.request(),b"OK\n")
        self.assertEqual(stat.S_IMODE(lock.stat().st_mode),0o600)
        self.assertEqual(lock.stat().st_uid,self.uid)

    def test_unsafe_lock_refused(self):
        lock=self.sklo/".location.lock"
        victim=self.etc/"victim"
        victim.write_text("unchanged")
        for kind in ("symlink", "directory", "fifo", "readable", "writable", "owner"):
            with self.subTest(kind=kind):
                if kind=="symlink":
                    lock.symlink_to(victim)
                elif kind=="directory":
                    lock.mkdir()
                elif kind=="fifo":
                    os.mkfifo(lock,0o600)
                else:
                    lock.touch(mode=0o600)
                    lock.chmod({"readable":0o644,"writable":0o620,"owner":0o600}[kind])
                original=os.fstat
                def fstat(fd):
                    info=original(fd)
                    if kind=="owner" and info.st_ino==lock.stat().st_ino:
                        fields=list(info)
                        fields[4]=self.uid+1
                        return os.stat_result(fields)
                    return info
                with patch.object(helper.os,"fstat",side_effect=fstat):
                    for obj in (SET,{"op":"clear"}):
                        self.assertEqual(self.request(obj),b"ERR io\n")
                self.assertEqual(victim.read_text(),"unchanged")
                self.assertFalse(self.precise.exists())
                self.assertFalse(self.approx.exists())
                if kind=="directory":
                    lock.rmdir()
                else:
                    lock.unlink()

    def test_group_lookup_success_and_failure(self):
        self.store.precise_gid=None
        with patch.object(helper.grp,"getgrnam",return_value=MagicMock(gr_gid=self.gid)) as lookup:
            self.assertEqual(self.request(),b"OK\n")
            lookup.assert_called_once_with("sklo-location")
        before=(self.precise.read_bytes(),self.approx.read_bytes())
        with patch.object(helper.grp,"getgrnam",side_effect=KeyError("private")):
            self.assertEqual(self.request(dict(SET,lat=80)),b"ERR io\n")
        self.assertEqual((self.precise.read_bytes(),self.approx.read_bytes()),before)
        self.assertNotIn("private"," ".join(self.logs))

    def test_helper_main_serves_inherited_socket(self):
        client,server=socket.socketpair()
        with client,server, \
             patch.object(helper.sys,"argv",["sklo-location-helper"]), \
             patch.object(helper.os,"geteuid",return_value=0), \
             patch.object(helper.socket,"socket",return_value=server) as inherited, \
             patch.object(helper,"Store",return_value=self.store), \
             contextlib.redirect_stderr(io.StringIO()) as err:
            client.settimeout(2)
            client.sendall((json.dumps(SET)+"\n").encode())
            self.assertEqual(helper.main(),0)
            self.assertEqual(client.recv(128),b"OK\n")
            inherited.assert_called_once_with(fileno=0)
            self.assertEqual(err.getvalue(),f"location updated; uid={self.uid}\n")
        self.assertTrue(self.precise.is_file())

    def test_stage_error_keeps_both_old(self):
        self.assertEqual(self.request(),b"OK\n")
        before=(self.precise.read_bytes(),self.approx.read_bytes())
        original=helper.os.fsync
        calls=0
        def fsync(fd):
            nonlocal calls
            calls+=1
            if calls==2:
                raise OSError("private synthetic error")
            original(fd)
        with patch.object(helper.os,"fsync",side_effect=fsync):
            self.assertEqual(self.request(dict(SET,lat=80)),b"ERR io\n")
        self.assertEqual((self.precise.read_bytes(),self.approx.read_bytes()),before)
        self.assertFalse(list(self.etc.glob(".sklo-location-*")))
        self.assertFalse(list(self.sklo.glob(".sklo-location-*")))
        self.assertNotIn("private"," ".join(self.logs))

    def test_second_replace_failure_keeps_old_approx_intact(self):
        self.assertEqual(self.request(),b"OK\n")
        old_approx=self.approx.read_bytes()
        original=os.replace
        def replace(src,dst,**kw):
            if dst=="geolocation":
                raise OSError("synthetic private")
            original(src,dst,**kw)
        with patch.object(helper.os,"replace",side_effect=replace):
            self.assertEqual(self.request(dict(SET,lat=80)),b"ERR io\n")
        self.assertEqual(reader.read_location(self.precise)[0],80)
        self.assertEqual(self.approx.read_bytes(),old_approx)
        self.assertFalse(list(self.etc.glob(".sklo-location-*")))
        self.assertFalse(list(self.sklo.glob(".sklo-location-*")))
        self.assertEqual(self.logs[-1],f"location error=io; uid={self.uid}")
        self.assertNotIn("private"," ".join(self.logs))

    def test_logging_invalid_payload_never_echoed(self):
        self.assertEqual(self.request(raw=b'{"op":"private-marker"}\n'),b"ERR json\n")
        self.assertEqual(self.request(dict(SET,acc=0)),b"ERR range\n")
        oversized=json.dumps(SET).encode()+b" "*256+b"\n"
        self.assertEqual(self.request(raw=oversized),b"ERR size\n")
        self.assertEqual(self.logs,[f"location error={code}; uid={self.uid}"
                                    for code in ("json","range","size")])
        self.assertNotIn("private-marker"," ".join(self.logs))
        for key in ("lat","lon"):
            self.assertNotIn(str(SET[key])," ".join(self.logs))


class ReaderTests(unittest.TestCase):
    def test_symlink_directory_and_invalid_path_types(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)/"location"
            p.write_text("1\n2\n3\n1000\n")
            p.chmod(0o600)
            link=Path(root)/"link"
            link.symlink_to(p)
            self.assertIsNone(reader.read_location(link))
            self.assertIsNone(reader.read_location(root))
        for path in (None, [], {}):
            self.assertIsNone(reader.read_location(path))

    def test_parse_comments_and_blank_lines(self):
        with tempfile.TemporaryDirectory() as root:
            os.chmod(root,0o700)
            p=Path(root)/"location"
            p.touch(mode=0o600)
            p.chmod(0o600)
            p.write_text("# comment\n\n-1.25\n2.5 # lon\n0\n1e3\n")
            self.assertEqual(reader.read_location(p),(-1.25,2.5,0,1000))
            for bad in ("1\n2\n3\n","1\n2\n3\n4\n5\n","NaN\n2\n3\n4\n",
                        "1\n2\n3\nInf\n","91\n2\n3\n4\n","1_0\n2\n3\n4\n",
                        "1 2\n3\n4\n5\n","1\n2\n3\n0\n","#"*4097):
                p.write_text(bad)
                self.assertIsNone(reader.read_location(p),bad[:60])
            p.write_bytes(b"\xff")
            self.assertIsNone(reader.read_location(p))
            p.unlink()
            self.assertIsNone(reader.read_location(p))
            os.mkfifo(p)
            self.assertIsNone(reader.read_location(p))


class CLITests(unittest.TestCase):
    def exchange(self, response, invoke):
        """Use a real listening AF_UNIX socket, including EOF and framing."""
        with tempfile.TemporaryDirectory() as root:
            path=str(Path(root)/"location.sock")
            received=[]
            failures=[]
            with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
                listener.bind(path)
                listener.listen(1)
                listener.settimeout(2)
                def serve():
                    try:
                        conn,_=listener.accept()
                        with conn:
                            conn.settimeout(2)
                            with conn.makefile("rb") as stream:
                                received.append(stream.readline(257))
                            conn.sendall(response)
                    except Exception as error:
                        failures.append(error)
                thread=threading.Thread(target=serve)
                thread.start()
                try:
                    result=invoke(path)
                finally:
                    thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertEqual(failures,[])
                self.assertEqual(len(received),1)
                return result,received[0]

    def test_socket_response_codes(self):
        responses=[(b"OK\n",0),*((f"ERR {c}\n".encode(),1) for c in cli.ERRORS),
                   (b"secret coordinate payload\n",1),(b"",1),(b"x"*100+b"\n",1)]
        for response,code in responses:
            with self.subTest(response=response), \
                 contextlib.redirect_stdout(io.StringIO()) as out, \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                result,received=self.exchange(response,lambda p: cli.request({"op":"clear"},p))
                self.assertEqual(result,code)
                self.assertEqual(received,b'{"op":"clear"}\n')
                self.assertNotIn("secret",out.getvalue()+err.getvalue())
                self.assertEqual(out.getvalue(),"OK\n" if code==0 else "")
                if code:
                    self.assertTrue(err.getvalue().startswith("ERR "))

    def test_service_unavailable(self):
        with tempfile.TemporaryDirectory() as root,contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.request({"op":"clear"},str(Path(root)/"absent.sock")),2)
            self.assertEqual(err.getvalue(),"ERR service\n")

    def test_cli_options_over_real_socket(self):
        real_request=cli.request
        def invoke(path):
            with patch.object(cli,"request",side_effect=lambda obj: real_request(obj,path)), \
                 contextlib.redirect_stdout(io.StringIO()):
                return cli.main(["set","--alt","12.75","--acc","4.5","--","-.5","2"])
        code,data=self.exchange(b"OK\n",invoke)
        self.assertEqual(code,0)
        self.assertEqual(json.loads(data),dict(op="set",lat=-.5,lon=2,alt=12.75,acc=4.5))

    def test_argument_errors_exit_one_and_help_zero(self):
        for argv in ([],["other"],["set","1"],
                     ["set","x","2"],["set","1","2","--alt","x"],
                     ["set","1","2","--acc"],["clear","--unknown"]):
            with self.subTest(argv=argv),patch.object(cli,"request") as request, \
                 contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as caught:
                    cli.main(argv)
                self.assertEqual(caught.exception.code,1)
                request.assert_not_called()
        with contextlib.redirect_stdout(io.StringIO()),self.assertRaises(SystemExit) as caught:
            cli.main(["--help"])
        self.assertEqual(caught.exception.code,0)

    def test_nonfinite_and_option_ranges_rejected_locally(self):
        for argv in (["set","NaN","2"],["set","1","NaN"],
                     ["set","1","2","--alt","NaN"],["set","1","2","--acc","NaN"],
                     ["set","1","2","--alt","9001"],["set","1","2","--acc","0"]):
            with self.subTest(argv=argv),patch.object(cli,"request") as request, \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(cli.main(argv),1)
                self.assertEqual(err.getvalue(),"ERR range\n")
                request.assert_not_called()

    def test_cli_set_clear_and_local_range(self):
        with patch.object(cli,"request",return_value=0) as request:
            self.assertEqual(cli.main(["set","-1.2","2.3"]),0)
            request.assert_called_once_with(dict(op="set",lat=-1.2,lon=2.3,alt=0,acc=1000))
            request.reset_mock()
            self.assertEqual(cli.main(["clear"]),0)
            request.assert_called_once_with({"op":"clear"})
            request.reset_mock()
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["set","91","2"]),1)
            request.assert_not_called()

    def test_show_uses_only_public_reader(self):
        with patch.object(cli,"read_location",return_value=(1,2,0,1000)) as read, \
             patch.object(cli,"request") as request,contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(["show"]),0)
            read.assert_called_once_with()
            request.assert_not_called()
            self.assertEqual(json.loads(out.getvalue()),dict(lat=1,lon=2,alt=0,acc=1000))

    def test_show_missing_file(self):
        with tempfile.TemporaryDirectory() as root, \
             patch.object(cli,"read_location",side_effect=lambda: reader.read_location(Path(root)/"absent")), \
             patch.object(cli,"request") as request, \
             contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(cli.main(["show"]),1)
            self.assertEqual(err.getvalue(),"ERR location\n")
            request.assert_not_called()


class HelperMainTests(unittest.TestCase):
    def test_invalid_invocation(self):
        for argv,uid in ((["helper","arg"],0),(["helper"],1000)):
            with patch.object(helper.sys,"argv",argv), \
                 patch.object(helper.os,"geteuid",return_value=uid), \
                 patch.object(helper.socket,"socket") as create, \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                self.assertEqual(helper.main(),1)
                create.assert_not_called()
                self.assertEqual(err.getvalue(),"location error=invocation\n")

    def test_missing_or_wrong_inherited_socket(self):
        for family,kind in ((socket.AF_INET,socket.SOCK_STREAM),
                            (socket.AF_UNIX,socket.SOCK_DGRAM),(None,None)):
            with self.subTest(family=family,kind=kind), \
                 patch.object(helper.sys,"argv",["helper"]), \
                 patch.object(helper.os,"geteuid",return_value=0), \
                 patch.object(helper.socket,"socket") as create, \
                 patch.object(helper,"serve") as serve, \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                if family is None:
                    create.side_effect=OSError("private")
                else:
                    conn=create.return_value.__enter__.return_value
                    conn.family,conn.type=family,kind
                self.assertEqual(helper.main(),1)
                serve.assert_not_called()
                self.assertEqual(err.getvalue(),"location error=invocation\n")


class UnitPolicyTests(unittest.TestCase):
    def test_socket_has_transient_limits_and_collects_failed_services(self):
        unit=configparser.ConfigParser(interpolation=None)
        unit.read(SYSTEM/"etc/systemd/system/sklo-location.socket")
        sock=unit["Socket"]
        self.assertEqual(sock.getint("Backlog"),8)
        self.assertLessEqual(sock.getint("MaxConnections"),4)
        self.assertEqual(sock.getint("TriggerLimitIntervalSec"),0)
        self.assertEqual(sock.getint("TriggerLimitBurst"),0)
        self.assertEqual(sock["PollLimitIntervalSec"],"2s")
        self.assertEqual(sock.getint("PollLimitBurst"),8)
        service=configparser.ConfigParser(interpolation=None,strict=False)
        service.read(SYSTEM/"etc/systemd/system/sklo-location@.service")
        self.assertEqual(service["Unit"]["CollectMode"],"inactive-or-failed")
        self.assertEqual(service["Service"]["StandardOutput"],"null")


if __name__=="__main__":
    unittest.main()
