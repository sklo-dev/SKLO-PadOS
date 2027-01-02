# SPDX-License-Identifier: GPL-2.0-or-later
"""Regression cases from review 1. All transports and services are local fakes."""
import email.message
from concurrent.futures import CancelledError
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
import urllib.response
from types import SimpleNamespace
from unittest.mock import Mock, patch

from backend import Cache, NoRedirect, cli, fetch, parse_geo, run_cli, GEO
from test_location import png
from tilemodel import TileImages, TileModel


class TransportReviewTests(unittest.TestCase):
    def test_real_redirect_handler_blocks_301_302_and_downgrade(self):
        for code in (301,302):
            for target in ("https://elsewhere.invalid/tile","http://elsewhere.invalid/tile"):
                class SyntheticHTTPS(urllib.request.HTTPSHandler):
                    def __init__(self):
                        super().__init__()
                        self.calls=[]
                    def https_open(self,request):
                        self.calls.append(request.full_url)
                        headers=email.message.Message()
                        headers["Location"]=target
                        response=urllib.response.addinfourl(io.BytesIO(b""),headers,request.full_url,code)
                        response.msg="Redirect"
                        return response
                handler=SyntheticHTTPS()
                opener=urllib.request.build_opener(handler,NoRedirect())
                with self.subTest(code=code,target=target):
                    with patch("socket.create_connection",side_effect=AssertionError("real transport forbidden")):
                        with self.assertRaises(urllib.error.HTTPError) as raised:
                            fetch(GEO,100,opener)
                    self.assertEqual(raised.exception.code,code)
                    self.assertEqual(handler.calls,[GEO])

    def test_deadline_reduces_socket_timeout_and_rejects_late_read(self):
        now=[0.0]
        sock=Mock()
        slots=threading.BoundedSemaphore(2)
        class Slots:
            def acquire(self,timeout):
                now[0]+=3
                return slots.acquire(timeout=timeout)
            def release(self):
                slots.release()
        class Response(io.BytesIO):
            fp=SimpleNamespace(raw=SimpleNamespace(_sock=sock))
            def read1(self,n):
                now[0]+=2
                return b"x"
        class Opener:
            def open(self,request,*,timeout):
                self.timeout=timeout
                now[0]=9
                return Response()
        opener=Opener()
        with patch("backend.time.monotonic",side_effect=lambda:now[0]), patch("backend.TRANSPORTS",Slots()):
            with self.assertRaises(TimeoutError):fetch(GEO,100,opener)
        self.assertEqual(opener.timeout,7)
        sock.settimeout.assert_called_once_with(1)

    def test_cancel_while_waiting_for_transport_slot(self):
        waiting=threading.Event()
        cancel=threading.Event()
        class Slots:
            def acquire(self,timeout):
                waiting.set()
                cancel.wait(timeout)
                return False
        opener=Mock()
        def finish():
            if waiting.wait(1):
                cancel.set()
        trigger=threading.Thread(target=finish)
        trigger.start()
        try:
            with patch("backend.TRANSPORTS",Slots()), patch("backend.FETCH_TIMEOUT",1):
                start=time.monotonic()
                with self.assertRaises(CancelledError):
                    fetch(GEO,100,opener,cancel=cancel)
                self.assertLess(time.monotonic()-start,.5)
        finally:
            trigger.join(1)
        opener.open.assert_not_called()

    def test_dns_or_open_stall_has_total_deadline(self):
        release=threading.Event()
        finished=threading.Event()
        class Opener:
            def open(self,*args,**kwargs):
                try:
                    release.wait(1)
                    raise TimeoutError
                finally:finished.set()
        start=time.monotonic()
        try:
            with patch("backend.FETCH_TIMEOUT",.04):
                with self.assertRaises(TimeoutError):fetch(GEO,100,Opener())
            self.assertLess(time.monotonic()-start,.3)
        finally:
            release.set()
            self.assertTrue(finished.wait(1))

    def test_reject_plain_http_without_transport(self):
        opener=Mock()
        with self.assertRaises(ValueError):fetch("http://invalid",10,opener)
        opener.open.assert_not_called()


class CacheReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cache=Cache(Path(self.tmp.name)/"sklo-location/tiles")
        self.data=png()

    def test_put_accounts_incrementally_without_walk_or_prune(self):
        cache=self.cache
        cache.put((13,1,1),self.data)
        walk=os.walk
        def scan(*args,**kwargs):
            self.assertFalse(cache.lock._is_owned())
            return walk(*args,**kwargs)
        with patch("backend.os.walk",side_effect=scan) as traversals:
            cache.prune()
            cache.limit=len(self.data)*5
            cache.keep={(13,1,1)}
            for i in range(2,30):cache.put((13,1,i),self.data)
            self.assertEqual(traversals.call_count,1)
        self.assertTrue(cache.path((13,1,1)).exists())
        self.assertEqual(cache.total,sum(p.stat().st_size for p in cache.root.rglob("*.png")))
        self.assertLessEqual(cache.total,cache.limit)

    def test_directory_symlinks_refused_at_each_owned_level(self):
        path=self.cache.put((13,1,1),self.data)
        for directory in (path.parent,path.parent.parent,self.cache.root,self.cache.root.parent):
            backup=directory.with_name(directory.name+"-real")
            directory.rename(backup)
            directory.symlink_to(backup,target_is_directory=True)
            try:
                self.assertEqual(self.cache.get((13,1,1)),(None,False))
                with self.assertRaises(OSError):self.cache.put((13,1,1),self.data)
            finally:
                directory.unlink()
                backup.rename(directory)
        self.assertEqual(path.read_bytes(),self.data)

    def test_trim_removes_empty_numeric_directories(self):
        path=self.cache.put((13,1,1),self.data)
        self.cache.limit=0
        self.assertEqual(self.cache.trim(),0)
        self.assertFalse(path.parent.exists())
        self.assertFalse(path.parent.parent.exists())

    def test_trim_removes_missing_file_from_index(self):
        path=self.cache.put((13,1,1),self.data)
        path.unlink()
        self.cache.limit=0
        self.assertEqual(self.cache.trim(),0)
        self.assertNotIn(path,self.cache.entries)

    def test_prune_preserves_writes_and_evictions_during_scan(self):
        key=(13,1,1)
        path=self.cache.put(key,self.data)
        evicted=self.cache.put((13,1,2),self.data)
        scan=self.cache._scan
        updated=png(0xff000000)
        self.assertNotEqual(len(updated),len(self.data))
        def concurrent_changes():
            snapshot=scan()
            self.cache.limit=len(updated)
            self.cache.put(key,updated)
            return snapshot
        with patch.object(self.cache,"_scan",side_effect=concurrent_changes):
            self.assertEqual(self.cache.prune(),len(updated))
        self.assertEqual(path.read_bytes(),updated)
        self.assertFalse(evicted.exists())
        self.assertEqual(self.cache.entries,{path:(path.stat().st_mtime,path.stat().st_size)})

    def test_read_reloads_tile_evicted_after_lookup(self):
        key=(13,1,1)
        path=self.cache.put(key,self.data)
        original=Path.read_bytes
        def read(candidate):
            if not fetcher.called:
                path.unlink()
            return original(candidate)
        fetcher=Mock(return_value=self.data)
        with patch.object(Path,"read_bytes",read):
            self.assertEqual(self.cache.load_tile(key,True,fetcher),self.data)
        fetcher.assert_called_once()

    def test_backoff_after_429_and_three_errors(self):
        for error,count in ((urllib.error.HTTPError(GEO,429,"busy",{},None),1),(OSError(),3)):
            self.cache.retry_after=0
            self.cache.failures=0
            fetcher=Mock(side_effect=error)
            for i in range(count+5):self.cache.tile((13,1,i),True,fetcher)
            self.assertEqual(fetcher.call_count,count)
            self.assertGreater(self.cache.retry_after,time.monotonic())

    def test_close_before_publication_preserves_previous_file(self):
        key=(13,1,1)
        path=self.cache.put(key,self.data)
        with patch("backend.os.fsync",side_effect=lambda fd:self.cache.close()):
            self.assertIsNone(self.cache.put(key,png(0xff000000)))
        self.assertEqual(path.read_bytes(),self.data)
        self.assertFalse(list(path.parent.glob(".tile-*")))

    def test_close_during_fetch_never_validates_or_writes(self):
        entered=threading.Event()
        release=threading.Event()
        def fetcher(*args):
            entered.set()
            release.wait(1)
            return self.data
        result=[]
        thread=threading.Thread(target=lambda:result.append(self.cache.tile((13,1,1),True,fetcher)))
        with patch.object(self.cache,"validate",wraps=self.cache.validate) as validate:
            thread.start()
            self.assertTrue(entered.wait(1))
            self.cache.close()
            release.set()
            thread.join(1)
            self.assertFalse(thread.is_alive())
            validate.assert_not_called()
        self.assertEqual(result,[None])
        self.assertFalse(self.cache.root.exists())
        self.assertIsNone(self.cache.put((13,1,1),b"invalid"))


class LocalShutdownTests(unittest.TestCase):
    def test_running_helper_is_reaped_on_cancel(self):
        processes=[]
        cancel=threading.Event()
        popen=subprocess.Popen
        def start(*args,**kwargs):
            process=popen(*args,**kwargs)
            processes.append(process)
            communicate=process.communicate

            def cancel_after_poll(*,timeout):
                try:
                    return communicate(timeout=timeout)
                except subprocess.TimeoutExpired:
                    cancel.set()
                    raise

            process.communicate=cancel_after_poll
            return process
        args=[sys.executable,"-c","import time; time.sleep(10)"]
        with patch("backend.subprocess.Popen",side_effect=start):
            before=time.monotonic()
            with self.assertRaises(CancelledError):
                run_cli(args,cancel)
            self.assertLess(time.monotonic()-before,2)
        process,=processes
        self.assertTrue(cancel.is_set())
        self.assertEqual(process.returncode,-9)

    def test_write_cancellation_allows_grace_then_escalates_with_bounded_waits(self):
        for op in ("set","clear"):
            for exit_at in ("grace","term","kill","stalled"):
                with self.subTest(op=op,exit_at=exit_at):
                    self.check_write_cancellation(op,exit_at)

    def check_write_cancellation(self,op,exit_at):
        cancel=threading.Event()
        args=["sklo-location",op]
        timeout=subprocess.TimeoutExpired(args,0.05)
        process=Mock(stdout=io.StringIO(),stderr=io.StringIO())

        def first_poll():
            cancel.set()
            yield timeout
            yield ("OK\n","") if exit_at=="grace" else timeout

        process.communicate.side_effect=first_poll()
        process.poll.return_value=0 if exit_at in ("grace","term") else None
        if exit_at in ("kill","stalled"):
            process.wait.side_effect=[timeout,timeout if exit_at=="stalled" else -9]
        with patch("backend.subprocess.Popen",return_value=process):
            with self.assertRaises(CancelledError):
                run_cli(args,cancel)
        self.assertTrue(process.stdout.closed and process.stderr.closed)
        calls=[("communicate",0.05),("communicate",0.4)]
        if exit_at!="grace":
            calls.extend([("terminate",None),("wait",0.2)])
        if exit_at in ("kill","stalled"):
            calls.extend([("kill",None),("wait",0.2)])
        self.assertEqual(
            [(call[0],call.kwargs.get("timeout")) for call in process.method_calls if call[0]!="poll"],
            calls,
        )

    def test_cli_deadline_kills_and_reaps_show(self):
        args=["sklo-location","show"]
        process=Mock(stdout=io.StringIO(),stderr=io.StringIO())
        process.poll.return_value=None
        with patch("backend.subprocess.Popen",return_value=process), \
                patch("backend.time.monotonic",side_effect=[0,10]):
            with self.assertRaises(subprocess.TimeoutExpired):
                run_cli(args,threading.Event())
        process.communicate.assert_not_called()
        process.terminate.assert_not_called()
        process.kill.assert_called_once_with()
        process.wait.assert_called_once_with(timeout=0.2)


class ModelAndProtocolReviewTests(unittest.TestCase):
    def test_small_pans_and_source_updates_preserve_rows(self):
        model=TileModel()
        rows=[dict(key=(13,1,i),x=i*256,y=0,source="") for i in range(5)]
        model.update(rows)
        removed=[]; inserted=[]; resets=[]; changed=[]
        model.rowsRemoved.connect(lambda *args:removed.append(args))
        model.rowsInserted.connect(lambda *args:inserted.append(args))
        model.modelReset.connect(lambda:resets.append(1))
        model.dataChanged.connect(lambda *args:changed.append(args))
        for i in range(20):
            model.update([{**r,"x":r["x"]-i,"source":"new" if r["key"]==(13,1,2) else ""} for r in rows])
        self.assertFalse(removed or inserted or resets)
        self.assertTrue(changed)
        model.update([{**r,"source":""} for r in rows[1:]]+[dict(key=(13,1,6),x=6,y=0,source="")])
        self.assertEqual(len(removed),1)
        self.assertEqual(len(inserted),1)

    def test_decode_once_until_content_changes_and_bound_memory(self):
        images=TileImages()
        first=images.publish((13,1,1),png())
        for _ in range(20):self.assertEqual(images.publish((13,1,1),png()),first)
        self.assertEqual(images.decodes,1)
        self.assertNotEqual(images.publish((13,1,1),png(0xff000000)),first)
        self.assertEqual(images.decodes,2)
        images.publish((13,1,2),png())
        images.retain({(13,1,2)})
        self.assertEqual(set(images.images),{(13,1,2)})

    def test_optional_accuracy_bad_values_do_not_reject_location(self):
        import json
        for acc in (None,"",True,[],{},-1,"NaN","Infinity",20041,1e100):
            self.assertEqual(parse_geo(json.dumps(dict(latitude="1",longitude="2",accuracy=acc))),(1,2,None))
        self.assertEqual(parse_geo('{"latitude":1,"longitude":2,"accuracy":20040}'),(1,2,20040))

    def test_cli_rejects_bool_float_accuracy_and_preserves_unknown_error(self):
        for acc in (True,False,5.0):
            run=Mock()
            with self.assertRaises(ValueError):cli("set",(1,2,acc),run)
            run.assert_not_called()
        run=Mock(return_value=SimpleNamespace(returncode=1,stdout="",stderr="ERR future_code\n"))
        self.assertEqual(cli("clear",run=run),(False,"ERR future_code"))
        run.return_value.stderr="ERR secret 50.12345 30.12345"
        self.assertEqual(cli("clear",run=run),(False,"ERR protocol"))
