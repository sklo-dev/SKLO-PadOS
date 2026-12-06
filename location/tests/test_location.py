# SPDX-License-Identifier: GPL-2.0-or-later
import contextlib
from concurrent.futures import Future
import io
import json
import math
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from mercator import LIMIT,world,geographic,tiles,accuracy
from backend import Cache,cli,locate,parse_geo,fetch,UA,GEO,CLI,WEEK
from queueing import RequestQueue
from PySide6.QtCore import QBuffer,QByteArray,QIODevice
from PySide6.QtGui import QImage


def png(color=0xffdddddd):
    image=QImage(256,256,QImage.Format.Format_RGB32)
    image.fill(color)
    data=QByteArray()
    buf=QBuffer(data)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buf,"PNG")
    return bytes(data)


class MercatorTests(unittest.TestCase):
    def test_roundtrip(self):
        for z in (5,10,13,18):
            for lat,lon in ((0,0),(-12.345678,123.456789),(51,0),(LIMIT,179.9),(-LIMIT,-179.9)):
                actual=geographic(*world(lat,lon,z),z)
                self.assertAlmostEqual(actual[0],lat,9)
                self.assertAlmostEqual(actual[1],lon,9)

    def test_poles_and_wrap(self):
        for z in (5,18):
            self.assertAlmostEqual(geographic(*world(90,180,z),z)[0],LIMIT,9)
            self.assertAlmostEqual(geographic(*world(-90,-180,z),z)[0],-LIMIT,9)
            self.assertEqual(world(0,180,z),world(0,-180,z))
            self.assertGreater(geographic(-1,0,z)[1],179)
            self.assertLess(geographic(256*2**z+1,0,z)[1],-179)
        for lat,lon in ((float("nan"),0),(0,float("inf")),(91,0),(0,181),(True,0)):
            with self.assertRaises(ValueError):
                world(lat,lon,13)

    def test_visible_ring_and_canonical_keys(self):
        for lat,lon,z in ((0,0,13),(0,179.999,18),(LIMIT,-180,5)):
            rows=tiles(lat,lon,z,768,1024)
            self.assertLessEqual(len(rows),42)
            self.assertEqual(len({t["key"] for t in rows}),len(rows))
            for t in rows:
                _,x,y=t["key"]
                self.assertTrue(0<=x<2**z and 0<=y<2**z)
                self.assertTrue(-512<t["x"]<1024 and -512<t["y"]<1280)
        rows=tiles(0,179.999,13,768,1024)
        self.assertIn(0,[t["key"][1] for t in rows])
        self.assertIn(8191,[t["key"][1] for t in rows])

    def test_accuracy(self):
        self.assertGreater(accuracy(0,10),accuracy(0,13))
        self.assertGreater(accuracy(0,13),accuracy(60,13))
        self.assertEqual(accuracy(60,18),5)
        self.assertEqual(accuracy(0,5),39136)
        self.assertTrue(1<=accuracy(0,13)<=100000)


class GeoTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(parse_geo(b'{"latitude":"-12.345","longitude":"123.456","accuracy":25}'),(-12.345,123.456,25))
        self.assertEqual(parse_geo(b'{"latitude":0,"longitude":180}'),(0,180,None))

    def test_bad_values_and_json(self):
        for obj in ({},[],{"latitude":"NaN","longitude":"1"},
                    {"latitude":True,"longitude":0},{"latitude":91,"longitude":0},
                    {"latitude":0,"longitude":"Infinity"},{"latitude":0,"longitude":181},
):
            with self.subTest(obj=obj),self.assertRaises((ValueError,KeyError,TypeError)):
                parse_geo(json.dumps(obj).encode())
        with self.assertRaises(ValueError):
            parse_geo(b"bad")

    def test_single_request_and_failure(self):
        fake=Mock(return_value=b'{"latitude":"1","longitude":"2"}')
        self.assertEqual(locate(fake),(1,2,None))
        fake.assert_called_once_with(GEO,65536)
        fake=Mock(side_effect=TimeoutError)
        with self.assertRaises(TimeoutError):locate(fake)
        fake.assert_called_once()

    def test_identical_user_agent_and_https(self):
        for url in (GEO,"https://tile.openstreetmap.org/13/3/4.png"):
            class Response(io.BytesIO):
                def read1(self,n):return self.read(n)
            opener=Mock()
            opener.open.return_value=Response(b"data")
            self.assertEqual(fetch(url,8,opener),b"data")
            request=opener.open.call_args.args[0]
            self.assertEqual(request.full_url,url)
            self.assertEqual(request.get_header("User-agent"),UA)
            self.assertGreater(opener.open.call_args.kwargs["timeout"],0)
            self.assertLessEqual(opener.open.call_args.kwargs["timeout"],10)
            opener.open.return_value=Response(b"0123456789")
            with self.assertRaises(ValueError):
                fetch(url,8,opener)


class CacheTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)/"sklo-location/tiles"
        self.now=time.time()
        self.cache=Cache(self.root,clock=lambda:self.now)
        self.key=(13,11,12)
        self.data=png()

    def test_path_permissions_atomic_and_fresh(self):
        path=self.cache.put(self.key,self.data)
        self.assertEqual(path,self.root/"13/11/12.png")
        self.assertEqual(path.read_bytes(),self.data)
        for d in (self.root.parent,self.root,path.parent.parent,path.parent):
            self.assertEqual(stat.S_IMODE(d.stat().st_mode),0o700)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(self.cache.get(self.key),(path,True))
        fake=Mock(side_effect=AssertionError("network"))
        self.now=path.stat().st_mtime+WEEK-1
        self.assertEqual(self.cache.tile(self.key,True,fake),path)
        fake.assert_not_called()
        self.assertFalse(list(path.parent.glob(".tile-*")))

    def test_old_offline_and_failed_refresh(self):
        path=self.cache.put(self.key,self.data)
        self.now=path.stat().st_mtime+WEEK+1
        self.assertEqual(self.cache.get(self.key),(path,False))
        fake=Mock(side_effect=OSError)
        self.assertEqual(self.cache.tile(self.key,False,fake),path)
        fake.assert_not_called()
        self.assertEqual(self.cache.tile(self.key,True,fake),path)
        fake.assert_called_once_with("https://tile.openstreetmap.org/13/11/12.png",1024*1024)
        self.assertEqual(self.cache.tile((13,11,13),False,fake),None)

    def test_new_tile_and_validation(self):
        fake=Mock(return_value=self.data)
        self.assertEqual(self.cache.tile(self.key,True,fake),self.cache.path(self.key))
        for key in ((19,0,0),(13,-1,0),(13,8192,0),(13,"../",1)):
            with self.assertRaises(ValueError):self.cache.path(key)
        for data in (b"bad",self.data[:20],self.data[:16]+b"\x00\x00\x02\x00"+self.data[20:]):
            with self.assertRaises(ValueError):self.cache.put(self.key,data)

    def test_prune_oldest_and_preserve_visible(self):
        paths=[self.cache.put((13,11,i),self.data) for i in range(3)]
        for i,p in enumerate(paths):os.utime(p,(100+i,100+i))
        self.cache.limit=len(self.data)*2
        total=self.cache.prune(keep=[(13,11,0)])
        self.assertEqual(total,self.cache.limit)
        self.assertTrue(paths[0].exists())
        self.assertFalse(paths[1].exists())
        self.assertTrue(paths[2].exists())

    def test_symlink_and_replace_error(self):
        path=self.cache.put(self.key,self.data)
        with patch("backend.os.replace",side_effect=OSError):
            with self.assertRaises(OSError):
                self.cache.put(self.key,png(0xff000000))
        self.assertEqual(path.read_bytes(),self.data)
        self.assertFalse(list(path.parent.glob(".tile-*")))
        path.unlink()
        victim=self.root.parent/"victim"
        victim.write_bytes(b"untouched")
        path.symlink_to(victim)
        self.assertEqual(self.cache.get(self.key),(None,False))
        self.cache.put(self.key,self.data)
        self.assertFalse(path.is_symlink())
        self.assertEqual(victim.read_bytes(),b"untouched")


class CLITests(unittest.TestCase):
    def test_set_exact_and_clear(self):
        run=Mock(return_value=SimpleNamespace(returncode=0,stdout="OK\n",stderr=""))
        self.assertEqual(cli("set",(-12.3456789012,123.4567890123,5),run),(True,"OK"))
        args=run.call_args.args[0]
        self.assertEqual(args,[CLI,"set","--acc","5","--","-12.345678901200","123.456789012300"])
        self.assertEqual(run.call_args.kwargs,dict(capture_output=True,text=True,timeout=10,check=False,shell=False))
        self.assertEqual(cli("clear",run=run),(True,"OK"))
        self.assertEqual(run.call_args.args[0],[CLI,"clear"])

    def test_codes_and_no_sensitive_output(self):
        out,err=io.StringIO(),io.StringIO()
        with contextlib.redirect_stdout(out),contextlib.redirect_stderr(err):
            for code,stdout,stderr,expected in ((1,"","ERR peer\n","ERR peer"),
                (2,"","ERR service","служба місця недоступна"),
                (1,"","private -12.3456","ERR protocol"),(0,"unexpected","", "ERR protocol")):
                run=Mock(return_value=SimpleNamespace(returncode=code,stdout=stdout,stderr=stderr))
                self.assertEqual(cli("set",(-12.3456,123,5),run),(False,expected))
            run=Mock(side_effect=subprocess.TimeoutExpired(["private -12.3456"],10))
            self.assertIn("невідомий",cli("clear",run=run)[1])
            self.assertFalse(cli("show",run=Mock(side_effect=FileNotFoundError))[0])
        self.assertEqual(out.getvalue()+err.getvalue(),"")

    def test_show_approximate_and_invalid(self):
        run=Mock(return_value=SimpleNamespace(returncode=0,stdout='{"lat":-12.35,"lon":123.46}',stderr=""))
        self.assertEqual(cli("show",run=run),(True,(-12.35,123.46)))
        self.assertEqual(run.call_args.args[0],[CLI,"show"])
        for bad in ('{"lat":91,"lon":0}','{"lat":true,"lon":0}','{}','bad','[]'):
            run.return_value.stdout=bad
            self.assertEqual(cli("show",run=run),(False,"ERR location"))


class QueueTests(unittest.TestCase):
    def test_two_workers_and_cancel_queued_stale(self):
        started=[]
        lock=threading.Lock()
        release=threading.Event()
        q=RequestQueue()
        def job(i):
            with lock:started.append(i)
            if not release.wait(3):raise TimeoutError
            return i
        def until(predicate):
            deadline=time.monotonic()+2
            while not predicate() and time.monotonic()<deadline:time.sleep(.005)
            self.assertTrue(predicate())
        try:
            q.replace([(i,lambda i=i:job(i)) for i in range(10)])
            until(lambda:len(started)==2)
            self.assertEqual(len(q.active),2)
            q.replace([(20,lambda:job(20))])
            q.priority("geo",lambda:job(30))
            q.replace([(21,lambda:job(21))])
            self.assertEqual(len(q.active),2)
            release.set()
            result=[]
            def collect():
                result.extend(q.collect())
                return not q.active and not q.pending
            until(collect)
            self.assertEqual(set(started),{0,1,21,30})
            self.assertEqual({(k,v) for k,v,e in result},{(21,21),("geo",30)})
            self.assertTrue(all(not e for _,_,e in result))
        finally:
            release.set()
            q.close()
            q.executor.shutdown(wait=True,cancel_futures=True)


class MercatorKnownValueTests(unittest.TestCase):
    def test_known_pixels_and_tiles(self):
        self.assertEqual(world(0,0,1),(256,256))
        self.assertEqual(world(0,-180,0),(0,128))
        x,y=world(0,0,13)
        self.assertAlmostEqual(x,256*2**12)
        self.assertAlmostEqual(y,256*2**12)
        # Public landmark, independent of the implementation's helper maths.
        for z in (10,13,18):
            x,y=world(50.4501,30.5234,z)
            n=2**z
            self.assertEqual(int(x//256),int((30.5234+180)/360*n))
            lat=math.radians(50.4501)
            expected=(1-math.log(math.tan(lat)+1/math.cos(lat))/math.pi)/2*n
            self.assertEqual(int(y//256),int(expected))
        self.assertEqual((int(world(50.4501,30.5234,13)[0]//256),int(world(50.4501,30.5234,13)[1]//256)),(4790,2762))
        for z in (2,10,18):
            self.assertAlmostEqual(world(LIMIT,0,z)[1],0,6)
            self.assertAlmostEqual(world(-LIMIT,0,z)[1],256*2**z,6)
            # Beyond the Mercator limit coordinates are clamped, not rejected.
            self.assertEqual(world(89.9,0,z)[1],world(LIMIT,0,z)[1])

    def test_antimeridian_crossing(self):
        z=13
        x,y=world(0,179.9999,z)
        lat,lon=geographic(x+512,y,z)
        self.assertLess(lon,-179)
        self.assertGreater(lon,-180.0001)
        keys={t["key"][1] for t in tiles(0,-179.999,5,768,1024)}
        self.assertIn(0,keys)
        self.assertIn(31,keys)

    def test_visible_tiles_for_window_exact(self):
        # Window 512×512 centred on a tile corner at z=3: tiles 4..5 visible,
        # plus exactly one ring: 3..6 in both directions.
        z=3
        lat,lon=geographic(256*5,256*5,z)
        rows=tiles(lat,lon,z,512,512)
        self.assertEqual({(t["key"][1],t["key"][2]) for t in rows},
                         {(c,r) for c in range(3,7) for r in range(3,7)})
        by={t["key"]:t for t in rows}
        self.assertAlmostEqual(by[(z,3,3)]["x"],-256,6)
        self.assertAlmostEqual(by[(z,4,4)]["x"],0,6)
        self.assertAlmostEqual(by[(z,6,6)]["y"],512,6)
        first=rows[0]["key"]
        self.assertIn(first[1:],{(4,4),(5,4),(4,5),(5,5)})


class UserAgentCallerTests(unittest.TestCase):
    class Response(io.BytesIO):
        def read1(self,n):
            return self.read(n)

    def test_locate_and_tile_use_same_ua_https_timeout(self):
        seen=[]
        outer=self
        class Opener:
            def open(self,request,timeout=None):
                seen.append((request.full_url,request.get_header("User-agent"),timeout,
                             request.get_method()))
                if request.full_url==GEO:
                    return outer.Response(b'{"latitude":"1","longitude":"2"}')
                return outer.Response(png())
        with tempfile.TemporaryDirectory() as tmp:
            cache=Cache(Path(tmp)/"sklo-location/tiles")
            with patch("backend.urllib.request.build_opener",return_value=Opener()):
                self.assertEqual(locate(),(1,2,None))
                self.assertTrue(cache.tile((13,11,12),True))
        self.assertEqual([(url,agent,method) for url,agent,_,method in seen],
                         [(GEO,UA,"GET"),("https://tile.openstreetmap.org/13/11/12.png",UA,"GET")])
        self.assertTrue(all(0<timeout<=10 for _,_,timeout,_ in seen))
        self.assertEqual(UA,"SKLO-PadOS-location/1.0 (+https://github.com/sklo-dev/SKLO-PadOS)")
        self.assertTrue(all(u.startswith("https://") for u,_,_,_ in seen))

    def test_network_errors_do_not_escape_cache_tile(self):
        import http.client
        import urllib.error
        with tempfile.TemporaryDirectory() as tmp:
            cache=Cache(Path(tmp)/"sklo-location/tiles")
            for error in (urllib.error.URLError("x"),TimeoutError(),
                          http.client.IncompleteRead(b""),ConnectionResetError()):
                fake=Mock(side_effect=error)
                self.assertIsNone(cache.tile((13,1,1),True,fake))
        with self.assertRaises(OSError):
            locate(Mock(side_effect=urllib.error.URLError("x")))


class CacheLocationAndLimitTests(unittest.TestCase):
    def test_limit_applies_after_each_write_without_batch_completion(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=png()
            cache=Cache(Path(tmp)/"sklo-location/tiles",limit=len(data)*3)
            for i in range(10):
                path=cache.put((13,11,i),data)
                self.assertTrue(path.exists())
                on_disk=sum(path.stat().st_size for path in cache.root.rglob("*.png"))
                self.assertLessEqual(on_disk,cache.limit)
                self.assertEqual(cache.total,on_disk)

    def test_protected_set_cannot_exceed_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache=Cache(Path(tmp)/"sklo-location/tiles")
            keys=[(13,11,i) for i in range(3)]
            for key in keys:
                cache.put(key,png())
            cache.limit=len(png())
            self.assertLessEqual(cache.prune(keys),cache.limit)

    def test_default_root_and_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.dict(os.environ,{"HOME":tmp}):
                cache=Cache()
            self.assertEqual(cache.root,Path(tmp)/".cache/sklo-location/tiles")
            self.assertEqual(cache.limit,50*1024*1024)
            self.assertEqual(cache.path((13,11,12)),Path(tmp)/".cache/sklo-location/tiles/13/11/12.png")

    def test_private_directories_independent_of_umask(self):
        old=os.umask(0)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                cache=Cache(Path(tmp)/"sklo-location/tiles")
                path=cache.put((13,11,12),png())
                for d in (cache.root.parent,cache.root,path.parent.parent,path.parent):
                    self.assertEqual(stat.S_IMODE(d.stat().st_mode),0o700)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        finally:
            os.umask(old)

    def test_foreign_open_directory_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache=Cache(Path(tmp)/"sklo-location/tiles")
            path=cache.put((13,11,12),png())
            os.chmod(path.parent,0o755)
            self.assertEqual(cache.get((13,11,12)),(None,False))
            with self.assertRaises(OSError):
                cache.put((13,11,12),png())
            os.chmod(path.parent,0o700)

    def test_size_limit_enforced_on_many_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=png()
            cache=Cache(Path(tmp)/"sklo-location/tiles",limit=len(data)*20)
            for i in range(12):
                os.utime(cache.put((13,11,i),data),(1000+i,1000+i))
            cache.limit=len(data)*5
            self.assertEqual(len(list(cache.root.rglob("*.png"))),12)
            total=cache.prune()
            self.assertLessEqual(total,len(data)*5)
            left=sorted(int(p.stem) for p in cache.root.rglob("*.png"))
            self.assertEqual(left,list(range(7,12)))


class ParallelCacheFetchTests(unittest.TestCase):
    def test_never_more_than_two_concurrent_tile_requests(self):
        data=png()
        lock=threading.Lock()
        state=dict(now=0,peak=0,calls=0)
        def fetcher(url,limit):
            with lock:
                state["now"]+=1
                state["calls"]+=1
                state["peak"]=max(state["peak"],state["now"])
            time.sleep(.03)
            with lock:
                state["now"]-=1
            return data
        with tempfile.TemporaryDirectory() as tmp:
            cache=Cache(Path(tmp)/"sklo-location/tiles")
            q=RequestQueue()
            try:
                q.replace([((13,5,i),lambda i=i:cache.tile((13,5,i),True,fetcher))
                           for i in range(16)])
                got=[]
                deadline=time.monotonic()+5
                while (q.active or q.pending) and time.monotonic()<deadline:
                    got.extend(q.collect())
                    time.sleep(.005)
                got.extend(q.collect())
            finally:
                q.close()
                q.executor.shutdown(wait=True,cancel_futures=True)
        self.assertEqual(state["calls"],16)
        self.assertLessEqual(state["peak"],2)
        self.assertEqual(len(got),16)
        self.assertTrue(all(v is not None and not e for _,v,e in got))


class SaveForgetMoreTests(unittest.TestCase):
    def test_set_timeout_and_service_down_and_ranges(self):
        run=Mock(side_effect=subprocess.TimeoutExpired([CLI],10))
        ok,text=cli("set",(1.5,2.5,10),run)
        self.assertFalse(ok)
        self.assertIn("невідомий",text)
        self.assertEqual(run.call_args.kwargs["timeout"],10)
        run=Mock(return_value=SimpleNamespace(returncode=2,stdout="",stderr="ERR service\n"))
        self.assertEqual(cli("clear",run=run),(False,"служба місця недоступна"))
        run=Mock(return_value=SimpleNamespace(returncode=1,stdout="",stderr="ERR range\n"))
        self.assertEqual(cli("set",(1,2,10),run),(False,"ERR range"))
        for bad in ((91,0,10),(0,181,10),(float("nan"),0,10),(0,0,0),(0,0,100001)):
            run=Mock()
            with self.assertRaises(ValueError):
                cli("set",bad,run)
            run.assert_not_called()
        with self.assertRaises(ValueError):
            cli("rm",run=Mock())

    def test_cli_args_never_use_a_shell_and_keep_negative_numbers_positional(self):
        run=Mock(return_value=SimpleNamespace(returncode=0,stdout="OK\n",stderr=""))
        cli("set",(-0.5,-179.5,40),run)
        args=run.call_args.args[0]
        self.assertIsInstance(args,list)
        self.assertIs(run.call_args.kwargs["shell"],False)
        self.assertEqual(args[:5],[CLI,"set","--acc","40","--"])
        self.assertEqual([float(a) for a in args[5:]],[-0.5,-179.5])


class AccuracyScaleTests(unittest.TestCase):
    def test_acc_formula_is_eight_pixels_in_metres_with_floor(self):
        for z in range(10,19):
            expected=8*40075016.68557849/(256*2**z)
            self.assertEqual(accuracy(0,z),max(5,math.ceil(expected)))
        self.assertEqual(accuracy(0,18),max(5,math.ceil(8*40075016.68557849/(256*2**18))))
        for z in range(10,18):
            self.assertGreaterEqual(accuracy(50,z),accuracy(50,z+1))
        self.assertGreaterEqual(accuracy(50,18),5)


if __name__=="__main__":
    unittest.main()
