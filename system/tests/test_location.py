# SPDX-License-Identifier: GPL-2.0-or-later
"""Real Unix socketpair and temporary files, no root or system writes."""
import contextlib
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

    def test_peer_query_error(self):
        with patch.object(helper,"peer_uid",side_effect=OSError("private")):
            self.assertEqual(self.request(),b"ERR peer\n")
        self.assertNotIn("private"," ".join(self.logs))

    def test_unsigned_uid(self):
        fake=MagicMock()
        fake.getsockopt.return_value=struct.pack("iII",123,3000000000,4)
        self.assertEqual(helper.peer_uid(fake),3000000000)

    def test_unsafe_config(self):
        for data in ("abc\n","4294967295\n","1;2\n","9"*4097):
            self.config.write_text(data)
            self.assertEqual(self.request(),b"ERR io\n")
        self.config.write_text(str(self.uid))
        self.config.chmod(0o666)
        self.assertEqual(self.request(),b"ERR io\n")
        self.config.unlink()
        self.config.symlink_to(self.etc/"missing")
        self.assertEqual(self.request(),b"ERR io\n")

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
        with client,server:
            client.settimeout(2)
            thread=threading.Thread(target=helper.serve,
                                    args=(server,self.store,self.logs.append))
            thread.start()
            try:
                client.sendall(b'{"op":')
                client.sendall(b'"clear"}\n')
                self.assertEqual(client.recv(128),b"OK\n")
            finally:
                client.shutdown(socket.SHUT_WR)
                thread.join(2)
            self.assertFalse(thread.is_alive())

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

    def test_concurrent_request_returns_busy(self):
        fd=os.open(self.sklo,os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.assertEqual(self.request(),b"ERR busy\n")
        finally:
            os.close(fd)
        self.assertFalse(self.precise.exists())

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
        self.assertNotIn("private-marker"," ".join(self.logs))
        self.assertNotIn(str(SET["lat"])," ".join(self.logs))


class ReaderTests(unittest.TestCase):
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
    def test_socket_response_codes(self):
        for response,code in ((b"OK\n",0),(b"ERR peer\n",1),(b"ERR io\n",1),
                              (b"secret coordinate payload\n",1),(b"",1)):
            with self.subTest(response=response), \
                 patch.object(cli.socket,"socket") as create, \
                 contextlib.redirect_stdout(io.StringIO()) as out, \
                 contextlib.redirect_stderr(io.StringIO()) as err:
                conn=create.return_value.__enter__.return_value
                conn.makefile.return_value.__enter__.return_value.readline.return_value=response
                self.assertEqual(cli.request({"op":"clear"}),code)
                conn.connect.assert_called_once_with("/run/sklo-location.sock")
                conn.sendall.assert_called_once_with(b'{"op":"clear"}\n')
                self.assertNotIn("secret",out.getvalue()+err.getvalue())

    def test_service_unavailable(self):
        with patch.object(cli.socket,"socket",side_effect=OSError),contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli.request({"op":"clear"}),2)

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


if __name__=="__main__":
    unittest.main()
