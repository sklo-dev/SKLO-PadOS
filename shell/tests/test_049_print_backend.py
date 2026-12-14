# SPDX-License-Identifier: GPL-2.0-or-later
"""049: actual child processes, no actual CUPS/SANE or network."""
import base64
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
from threading import Event, Timer
import time
import unittest
from unittest.mock import patch

from print_backend import (Options, PrintError, Cancelled, attributes, discover_printers, discover_scanners,
                           ink_status, printer_state, page_sets, submit, job_state, cancel_job,
                           scan_page, save_scans, run, copy_source, pdf_pages, note_pdf, workspace)
from files_backend import FileStore

CANON = "Canon TS3100 series"
EPSON = "EPSON ET-1810 Series"
CQ = "Canon_TS3100_series"
EQ = "EPSON_ET_1810_Series"
# Real 8x8 JPEG generated once with QImage, including SOS/entropy data.
JPEG = base64.b64decode(
    '/9j/4AAQSkZJRgABAQEAZABkAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0aHBwgJC4nICIsIxwcKDcpLDAx'
    'NDQ0Hyc5PTgyPC4zNDL/2wBDAQkJCQwLDBgNDRgyIRwhMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIyMjIy'
    'MjIyMjIyMjL/wAARCAAIAAgDASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgEDAwIEAwUF'
    'BAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0NTY3ODk6Q0RFRkdISUpTVFVW'
    'V1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi'
    '4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEBAQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAEC'
    'AxEEBSExBhJBUQdhcRMiMoEIFEKRobHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVm'
    'Z2hpanN0dXZ3eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn6Onq'
    '8vP09fb3+Pn6/9oADAMBAAIRAxEAPwD3+iiigD//2Q=='
)

CANON_URI = "ipps://Canon%20TS3100%20series._ipps._tcp.local./"
EPSON_URI = "dnssd://EPSON%20ET-1810%20Series._ipps._tcp.local./?uuid=x"
TOOLS = r'''#!/usr/bin/env python3
import json,os,sys,signal,time
from pathlib import Path
root=Path(os.environ["PRINT_FIXTURE"])
name=Path(sys.argv[0]).name
args=sys.argv[1:]
with (root/"calls").open("a") as out:
    out.write(json.dumps([name,*args],ensure_ascii=False)+"\n")
if name=="lpstat":
    assert os.environ["CUPS_SERVER"]=="/run/cups/cups.sock"
    if args==["-l","-e"]:
        print((root/"destinations").read_text(),end="")
    elif args[:1]==["-v"] and len(args)==2:
        override=root/("uri-"+args[1])
        uri=override.read_text().strip() if override.exists() else next((line.split()[3] for line in (root/"destinations").read_text().splitlines() if line.split()[0]==args[1]),"")
        if not uri:sys.exit(1)
        print("device for "+args[1]+": "+uri)
    elif args[:3]==["-W","not-completed","-o"]:
        if (root/"job-state").read_text().strip() in ("pending","processing","held"):
            print(args[3]+"-42 user 512")
    else:sys.exit(2)
elif name=="ippfind":
    assert args[:3]==["_ipps._tcp.local.","-T","3"]
    print((root/"services").read_text(),end="")
elif name=="ipptool":
    if args[-1].endswith("print_job.test"):
        if (root/"job-slow").exists():
            (root/"job-started").touch()
            time.sleep(120)
        print("    job-state (enum) = "+(root/"job-state").read_text().strip())
        print("    job-state-reasons (keyword) = "+((root/"job-reasons").read_text().strip() if (root/"job-reasons").exists() else "job-completed-successfully"))
    elif "canon.local" in args[-2]:
        print((root/"canon-attrs").read_text(),end="")
    elif "epson.local" in args[-2]:
        print((root/"epson-attrs").read_text(),end="")
    else:sys.exit(2)
elif name=="lp":
    assert args[0]=="-d" and args[-2]=="--"
    assert Path(args[-1]).is_file()
    if (root/"lp-fail").exists():sys.exit(1)
    if (root/"lp-slow").exists():
        (root/"lp-started").touch()
        time.sleep(120)
    print("request id is "+args[1]+"-42 (1 file(s))")
elif name=="cancel":
    assert args==["Canon_TS3100_series-42"]
    if (root/"cancel-fail").exists():sys.exit(1)
    if not (root/"cancel-pending").exists():(root/"job-state").write_text("canceled")
elif name=="scanimage":
    assert os.environ["SANE_CONFIG_DIR"].endswith("sane049")
    if args==["-L"]:
        print((root/"scanners").read_text(),end="")
    else:
        assert args[0].startswith("--device-name=airscan:e0:Canon")
        assert "--format=jpeg" in args
        if (root/"scan-slow").exists():
            def stop(sig,frame):
                (root/"scan-stopped").touch()
                if (root/"scan-graceful").exists():
                    for _ in range(32):os.write(1,b"x"*65536)
                    time.sleep(.5)
                    os.close(1)
                    (root/"scan-grace-finished").touch()
                sys.exit(1)
            signal.signal(signal.SIGTERM,stop)
            (root/"scan-started").touch()
            time.sleep(120)
        sys.stdout.buffer.write((root/"page.jpg").read_bytes())
elif name=="img2pdf":
    assert all(Path(x).suffix==".jpg" and Path(x).is_file() for x in args)
    if (root/"save-slow").exists():
        (root/"save-started").touch()
        time.sleep(1)
        assert all(Path(x).is_file() for x in args)
    sys.stdout.buffer.write(b"%PDF-1.4\nPages: "+str(len(args)).encode()+b"\n")
elif name=="pdfinfo":
    assert Path(args[0]).read_bytes().startswith(b"%PDF-")
    raw=Path(args[0]).read_bytes()
    import re
    match=re.search(rb"Pages: ([0-9]+)",raw)
    print("Pages: "+((root/"pdf-pages").read_text().strip() if (root/"pdf-pages").exists() else match[1].decode() if match else "5")+"\nEncrypted: no")
elif name=="slow":
    time.sleep(120)
else:sys.exit(2)
'''

class Fixture:
    def __init__(self, path):
        self.root=Path(path)
        self.bin=self.root/"bin"
        self.bin.mkdir()
        script=self.bin/"fixture"
        script.write_text(TOOLS)
        script.chmod(0o700)
        for tool in ("lpstat","ippfind","ipptool","lp","cancel","scanimage","img2pdf","pdfinfo","slow"):
            (self.bin/tool).symlink_to("fixture")
        (self.root/"destinations").write_text(
            CQ+" network none ipps://Canon%20TS3100%20series._ipps._tcp.local./\n"+
            EQ+" network none dnssd://EPSON%20ET-1810%20Series._ipps._tcp.local./?uuid=x\n"+
            "other network none ipp://public.example/ipp\n")
        (self.root/"services").write_text(CANON+"\tipps://canon.local./ipp/print\tcanon-id\n"+
                                            EPSON+"\tipps://epson.local./ipp/print\tx\n"+
                                            "Canon TS3100 fake\tipps://outside.example/ipp\tother\n")
        common=("    printer-state (enum) = idle\n"
                "    printer-state-reasons (keyword) = none\n"
                "    print-color-mode-supported (1setOf keyword) = color,monochrome\n"
                "    media-supported (1setOf keyword) = iso_a4_210x297mm,na_letter_8.5x11in\n")
        (self.root/"canon-attrs").write_text("    printer-make-and-model (textWithoutLanguage) = Canon TS3100 series\n"+
                    common+"    marker-names (1setOf name) = Black,Color\n    marker-levels (1setOf integer) = 80,20\n")
        (self.root/"epson-attrs").write_text("    printer-make-and-model (textWithoutLanguage) = EPSON ET-1810 Series\n"+
                    common.replace("idle","processing"))
        (self.root/"job-state").write_text("pending")
        (self.root/"scanners").write_text("device \x60airscan:e0:Canon TS3100 series' is a eSCL Canon scanner\n"
                                          "device \x60net:example' is a scanner\n")
        (self.root/"page.jpg").write_bytes(JPEG)

    def env(self):
        return {"PATH":str(self.bin)+":"+os.environ["PATH"],"PRINT_FIXTURE":str(self.root)}

    def calls(self, name):
        path=self.root/"calls"
        return [r[1:] for l in path.read_text().splitlines() if (r:=json.loads(l))[0]==name] if path.exists() else []


class PrintBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp=self.enterContext(tempfile.TemporaryDirectory())
        self.root=Path(self.temp)
        self.fixture=Fixture(self.root)
        self.enterContext(patch.dict(os.environ,self.fixture.env()))
        self.home=self.root/"home"
        self.home.mkdir(mode=0o700)
        self.store=FileStore(self.home)
        self.pdf=self.root/"file.pdf"
        self.pdf.write_bytes(b"%PDF-1.4\nfixture\n")

    def test_discovery_model_state_and_ink(self):
        rows=discover_printers()
        self.assertEqual([x["queue"] for x in rows],[CQ,EQ])
        self.assertEqual([x["state"] for x in rows],["Готовий","Зайнятий"])
        self.assertEqual(rows[0]["ink"],"Black: 80% · Color: 20%")
        self.assertEqual(rows[1]["ink"],"Рівень не повідомляється")
        self.assertTrue(rows[0]["mono"] and rows[0]["color"])
        self.assertEqual(rows[0]["media"],["A4","Letter"])
        self.assertEqual(len(self.fixture.calls("ipptool")),2)

    def test_attributes_state_reasons_and_unknown_ink(self):
        self.assertEqual(printer_state({"printer-state":"idle","printer-state-reasons":"media-empty-error"}),"Немає паперу")
        self.assertEqual(printer_state({"printer-state":"stopped"}),"Помилка")
        self.assertEqual(printer_state({}),"Стан невідомий")
        self.assertEqual(ink_status({"marker-names":"Black","marker-levels":"-2"}),"Рівень не повідомляється")
        self.assertEqual(ink_status({"marker-names":"Black,Color","marker-levels":"30"}),"Рівень не повідомляється")

    def test_mismatch_and_ambiguous_network_discovery_fail_closed(self):
        p=self.root/"canon-attrs"
        p.write_text(p.read_text().replace("Canon TS3100 series","Other device"))
        self.assertEqual([x["queue"] for x in discover_printers()],[EQ])
        with (self.root/"services").open("a") as f:f.write(EPSON+"\tipps://second.local./ipp/print\tx\n")
        self.assertEqual(discover_printers(),[])

    def test_simplex_argv_range_copies_color(self):
        opts=Options(CQ,3,"monochrome","Letter",2,4,True)
        self.assertEqual(submit(self.pdf,opts,5,expected_uri=CANON_URI),CQ+"-42")
        args=self.fixture.calls("lp")[0]
        self.assertIn("page-ranges=2,3,4",args)
        self.assertIn("media=na_letter_8.5x11in",args)
        self.assertIn("print-color-mode=monochrome",args)
        self.assertEqual(args[args.index("-n")+1],"3")
        self.assertEqual(args[-2:],["--",str(self.pdf)])

    def test_manual_duplex_even_odd_selected_range_and_order(self):
        for first,last,odd,even in ((1,4,[1,3],[2,4]),(1,5,[1,3,5],[2,4]),(2,6,[2,4,6],[3,5])):
            opts=Options(CQ,first=first,last=last,duplex=True)
            self.assertEqual(page_sets(opts),(odd,even))
            submit(self.pdf,opts,6,1,expected_uri=CANON_URI)
            submit(self.pdf,opts,6,2,expected_uri=CANON_URI)
            a,b=self.fixture.calls("lp")[-2:]
            self.assertIn("page-ranges="+",".join(map(str,odd)),a)
            self.assertIn("page-ranges="+",".join(map(str,even)),b)
            self.assertIn("outputorder=normal",a)
            self.assertIn("outputorder=reverse",b)
        with self.assertRaises(PrintError):submit(self.pdf,Options(CQ,copies=2,last=2,duplex=True),5,1,expected_uri=CANON_URI)
        with self.assertRaises(PrintError):submit(self.pdf,Options("-bad"),5,expected_uri=CANON_URI)

    def test_jobs_and_cancel(self):
        job=submit(self.pdf,Options(CQ),5,expected_uri=CANON_URI)
        self.assertEqual(job_state(job),"pending")
        (self.root/"job-state").write_text("completed")
        self.assertEqual(job_state(job),"completed")
        cancel_job(job)
        self.assertEqual(job_state(job),"canceled")
        with self.assertRaises(PrintError):cancel_job("-a")

    def test_submission_failure_never_retries(self):
        (self.root/"lp-fail").touch()
        with self.assertRaisesRegex(PrintError,"Перевірте чергу CUPS"):
            submit(self.pdf,Options(CQ),5,expected_uri=CANON_URI)
        self.assertEqual(len(self.fixture.calls("lp")),1)

    def test_scan_discovery_one_and_multiple_pages(self):
        rows=discover_scanners()
        self.assertEqual(len(rows),1)
        device=rows[0]["device"]
        ws=self.root/"ws";ws.mkdir()
        first,second=ws/"page-1.jpg",ws/"page-2.jpg"
        scan_page(device,300,"Color",first)
        scan_page(device,600,"Gray",second)
        self.assertEqual(first.read_bytes(),JPEG)
        path=Path(save_scans(self.store,[first],"JPEG",ws))
        self.assertEqual(path.parent,self.home/"Pictures"/"Скани")
        self.assertRegex(path.name,r"^Скан_\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d_[a-f0-9]{12}\.jpg$")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
        self.assertEqual(path.read_bytes(),JPEG)
        one=Path(save_scans(self.store,[first],"PDF",ws))
        many=Path(save_scans(self.store,[first,second],"PDF",ws))
        self.assertNotEqual(one,many)
        self.assertEqual(self.fixture.calls("img2pdf"),[[str(first)],[str(first),str(second)]])
        self.assertTrue(many.read_bytes().startswith(b"%PDF-"))
        with self.assertRaises(PrintError):save_scans(self.store,[first,second],"JPEG",ws)
        self.assertFalse(list(ws.glob("result-*")))

    def test_scan_absent_and_cancellation_releases_process(self):
        (self.root/"scanners").write_text("")
        self.assertEqual(discover_scanners(),[])
        with self.assertRaises(PrintError):scan_page("net:remote",300,"Color",self.root/"bad.jpg")
        (self.root/"scan-slow").touch()
        (self.root/"scan-graceful").touch()
        cancel=Event()
        def trigger():
            deadline=time.monotonic()+3
            while not (self.root/"scan-started").exists() and time.monotonic()<deadline:time.sleep(.02)
            cancel.set()
        from threading import Thread
        thread=Thread(target=trigger);thread.start()
        try:
            path=self.root/"partial.jpg"
            with self.assertRaises(Cancelled):
                scan_page("airscan:e0:"+CANON,300,"Color",path,cancel.is_set)
            self.assertFalse(path.exists())
            self.assertTrue((self.root/"scan-stopped").exists())
            self.assertTrue((self.root/"scan-grace-finished").exists())
        finally:thread.join()

    def test_049b1_dnssd_blank_query_cannot_bypass_uuid(self):
        from print_backend import service_name
        alias=EPSON_URI.split("?")[0]
        self.assertEqual(service_name(alias),(EPSON,""))
        self.assertEqual(service_name(alias+"?uuid=x"),(EPSON,"x"))
        for query in ("uuid=","foo=","uuid=x&bar=","uuid=x&uuid=","uuid=x&","uuid"):
            with self.subTest(query=query):
                uri=alias+"?"+query
                self.assertEqual(service_name(uri),("",""))
                (self.root/("uri-"+EQ)).write_text(uri)
                self.assertNotIn(EQ,[row["queue"] for row in discover_printers()])

    def test_049b1_submit_cancel_is_not_generic_print_error(self):
        import print_backend as b
        original=b.run
        def cancelled(argv,*args,**kwargs):
            if argv[0]=="lp":raise Cancelled("Скасовано")
            return original(argv,*args,**kwargs)
        with patch.object(b,"run",side_effect=cancelled):
            with self.assertRaisesRegex(Cancelled,"^Надсилання припинено. Перевірте чергу CUPS перед повтором$"):
                submit(self.pdf,Options(CQ),1,expected_uri=CANON_URI)

    def test_049_2_route_identity_and_second_pass(self):
        # Same instance name, different service protocol: reject IPP.
        (self.root/("uri-"+CQ)).write_text(CANON_URI.replace("ipps", "ipp"))
        self.assertEqual([x["queue"] for x in discover_printers()], [EQ])
        (self.root/("uri-"+CQ)).write_text(CANON_URI+"other")
        self.assertEqual([x["queue"] for x in discover_printers()], [EQ])
        (self.root/("uri-"+EQ)).write_text(EPSON_URI.replace("uuid=x","uuid=other"))
        self.assertEqual(discover_printers(), [])
        (self.root/("uri-"+EQ)).unlink()
        direct="ipps://canon.local./ipp/print"
        (self.root/("uri-"+CQ)).write_text(direct)
        self.assertEqual(discover_printers()[0]["queue_uri"],direct)
        (self.root/("uri-"+CQ)).write_text(CANON_URI)
        row=discover_printers()[0]
        self.assertEqual(row["queue_uri"], CANON_URI)
        opts=Options(CQ,first=1,last=4,duplex=True)
        submit(self.pdf,opts,4,1,expected_uri=row["queue_uri"])
        (self.root/("uri-"+CQ)).write_text("ipps://other.local/ipp")
        with self.assertRaisesRegex(PrintError,"URI черги змінився"):
            submit(self.pdf,opts,4,2,expected_uri=row["queue_uri"])
        self.assertEqual(len(self.fixture.calls("lp")),1)

    def test_049_2_discovery_budget_counts_failed_queues(self):
        import print_backend as b
        calls=[]
        clock=[0.]
        def fake(argv,cancel,timeout,**kwargs):
            calls.append((argv,timeout))
            if argv[0]=="lpstat" and argv[1]=="-l":
                return "".join(f"Q{i} network none {CANON_URI}\n" for i in range(20))
            if argv[0]=="ippfind":
                return CANON+"\tipps://canon.local./ipp/print\tcanon-id\n"
            if argv[0]=="lpstat":
                return "device for "+argv[2]+": "+CANON_URI+"\n"
            clock[0]+=timeout
            raise PrintError("offline")
        with patch.object(b,"run",side_effect=fake), patch.object(b.time,"monotonic",side_effect=lambda:clock[0]):
            rows=b.discover_printers()
        self.assertLessEqual(clock[0],20)
        self.assertLessEqual(len(rows),8)
        self.assertTrue(rows and all(not row["verified"] for row in rows))
        clock[0]=0;calls.clear()
        def failed(argv,cancel,timeout,**kwargs):
            if argv[0]=="ipptool": raise PrintError("offline")
            return fake(argv,cancel,timeout,**kwargs)
        with patch.object(b,"run",side_effect=failed):
            rows=b.discover_printers()
        self.assertEqual(len(rows),8)

    def test_049_2_completed_errors(self):
        (self.root/"job-state").write_text("completed")
        (self.root/"job-reasons").write_text("job-completed-with-errors")
        self.assertEqual(job_state(CQ+"-42"),"completed-errors")

    def test_049_2_output_limit_and_symlink(self):
        target=self.root/"output"
        with self.assertRaisesRegex(PrintError,"завеликий"):
            run([sys.executable,"-c","import os; b=b'x'*65536; exec('while True: os.write(1,b)')"],output=target,maximum=4096,timeout=3)
        self.assertFalse(target.exists())
        target.symlink_to(self.pdf)
        with self.assertRaises(FileExistsError):
            run([sys.executable,"-c","print('bad')"],output=target)
        self.assertTrue(target.is_symlink())
        before=self.pdf.read_bytes()
        with self.assertRaises(FileExistsError):
            scan_page("airscan:e0:"+CANON,300,"Color",target)
        self.assertEqual(self.pdf.read_bytes(),before)
        self.assertTrue(target.is_symlink())

    def test_049_2_exit_after_select_timeout_still_drains_output(self):
        import print_backend as b
        from unittest.mock import Mock
        from types import SimpleNamespace
        proc=Mock(pid=12345,returncode=0)
        proc.stdout.fileno.return_value=7
        proc.poll.side_effect=AssertionError("must not reap leader")
        selector=Mock()
        selector.get_map.return_value={7:True}
        selector.select.side_effect=[[],[(SimpleNamespace(fd=7,fileobj=proc.stdout),1)],[(SimpleNamespace(fd=7,fileobj=proc.stdout),1)]]
        selector.unregister.side_effect=lambda *args: setattr(selector.get_map,"return_value",{})
        selector.__enter__=Mock(return_value=selector)
        selector.__exit__=Mock(return_value=False)
        with patch.object(b.subprocess,"Popen",return_value=proc), patch.object(b.selectors,"DefaultSelector",return_value=selector), patch.object(b.os,"set_blocking"), patch.object(b.os,"read",side_effect=[b"data",b""]), patch.object(b,"kill_group"), patch.object(b,"leader_status",return_value=0):
            self.assertEqual(b.run(["fixture"]),"data")

    def test_049b1_final_nonblocking_drain_after_slow_sink(self):
        import print_backend as b
        from unittest.mock import Mock
        from types import SimpleNamespace
        proc=Mock(pid=12345,returncode=0)
        proc.stdout.fileno.return_value=7
        key=SimpleNamespace(fd=7,fileobj=proc.stdout)
        selector=Mock()
        selector.get_map.return_value={7:key}
        selector.select.return_value=[(key,1)]
        selector.unregister.side_effect=lambda *args: setattr(selector.get_map,"return_value",{})
        selector.__enter__=Mock(return_value=selector)
        selector.__exit__=Mock(return_value=False)
        now=[0.]
        sink=Mock()
        written=[]
        def slow_write(chunk):
            written.append(chunk)
            now[0]+=.6
            return len(chunk)
        sink.write.side_effect=slow_write
        with patch.object(b.subprocess,"Popen",return_value=proc), patch.object(b.selectors,"DefaultSelector",return_value=selector), patch.object(b.os,"set_blocking"), patch.object(b.os,"read",side_effect=[b"data",b"tail",b""]), patch.object(b,"kill_group"), patch.object(b,"leader_status",return_value=0), patch.object(b,"private_file",return_value=sink), patch.object(b.time,"monotonic",side_effect=lambda:now[0]):
            self.assertEqual(b.run(["fixture"],output=self.root/"output",maximum=8),"")
        self.assertEqual(written,[b"data",b"tail"])
        sink.flush.assert_called_once()
        selector.unregister.assert_called_once_with(proc.stdout)

    def test_049_2_descendant_after_leader_exit_is_killed(self):
        marker=self.root/"survived"
        code="import os,sys,time,signal; p=os.fork(); (os._exit(0) if p else None); signal.signal(signal.SIGTERM,signal.SIG_IGN); time.sleep(.2); os.write(1,b\x27late\x27); time.sleep(2); open(sys.argv[1],'w').write('alive')"
        start=time.monotonic()
        with self.assertRaisesRegex(PrintError,"Результат не підтверджено"):
            run([sys.executable,"-c",code,str(marker)],timeout=3)
        self.assertLess(time.monotonic()-start,1.5)
        time.sleep(2.1)
        self.assertFalse(marker.exists())

    def test_049_2_reserve_and_jpeg_dimensions(self):
        import print_backend as b
        from types import SimpleNamespace
        path=self.root/"scan.jpg"
        with patch.object(b.shutil,"disk_usage",return_value=SimpleNamespace(free=100)):
            with self.assertRaisesRegex(PrintError,"Недостатньо місця"):
                scan_page("airscan:e0:"+CANON,300,"Color",path)
        self.assertFalse(path.exists())
        (self.root/"page.jpg").write_bytes(JPEG.replace(b"\x08\x00\x08\x00\x08\x03",b"\x08\xff\xff\xff\xff\x03"))
        with self.assertRaisesRegex(PrintError,"Розміри JPEG"):
            scan_page("airscan:e0:"+CANON,300,"Color",path)
        self.assertFalse(path.exists())

    def test_049_2_post_link_failure_is_not_a_retry(self):
        from unittest.mock import patch
        ws=self.root/"ws";ws.mkdir()
        image=ws/"page.jpg";image.write_bytes(JPEG)
        actual=os.fsync
        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError("fixture")
            actual(fd)
        from print_backend import UnconfirmedSave
        with patch("print_backend.os.fsync",side_effect=fsync):
            result=save_scans(self.store,[image],"JPEG",ws)
        self.assertIsInstance(result,UnconfirmedSave)
        self.assertEqual(len(list(Path(result).parent.glob("*.jpg"))),1)

    def test_049_3_temporary_queue_without_device_uri(self):
        (self.root/("uri-"+CQ)).write_text("")
        row=discover_printers()[0]
        self.assertEqual(row["queue_uri"],CANON_URI)
        self.assertTrue(row["verified"])
        self.assertEqual(submit(self.pdf,Options(CQ),5,expected_uri=CANON_URI),CQ+"-42")
        # A fresh long listing is used before lp, not the discovery snapshot.
        p=self.root/"destinations"
        p.write_text(p.read_text().replace(CANON_URI,"ipps://other.local/ipp"))
        with self.assertRaisesRegex(PrintError,"URI черги змінився"):
            submit(self.pdf,Options(CQ),5,expected_uri=CANON_URI)
        self.assertEqual(len(self.fixture.calls("lp")),1)
        p.write_text(CQ+" temporary none "+CANON_URI+" extra\n")
        with self.assertRaises(PrintError):discover_printers()
        with self.assertRaises(PrintError):submit(self.pdf,Options(CQ),5,expected_uri=CANON_URI)
        self.assertEqual(len(self.fixture.calls("lp")),1)
        p.write_text(CQ+" network none "+CANON_URI+"\n"+CQ+" malformed\n"+EQ+" network none "+EPSON_URI+"\n")
        warnings=[]
        self.assertEqual([r["queue"] for r in discover_printers(warnings=warnings)],[EQ])
        self.assertTrue(warnings)
        with self.assertRaises(PrintError):submit(self.pdf,Options(CQ),5,expected_uri=CANON_URI)

    def test_049_3_waitid_before_reap_and_group_signals(self):
        import print_backend as b
        from unittest.mock import Mock
        from types import SimpleNamespace
        proc=Mock(pid=1234)
        proc.stdout.fileno.return_value=7
        order=[]
        proc.poll.side_effect=AssertionError("poll reaps leader")
        proc.wait.side_effect=lambda **kw:order.append("wait")
        selector=Mock()
        selector.__enter__=Mock(return_value=selector)
        selector.__exit__=Mock(return_value=False)
        selector.get_map.return_value={}
        def waitid(*args):
            self.assertEqual(args,(os.P_PID,1234,os.WEXITED|os.WNOHANG|os.WNOWAIT))
            order.append("waitid")
            return SimpleNamespace(si_status=0,si_code=os.CLD_EXITED)
        def killpg(pid,sig):
            self.assertEqual(pid,1234);order.append(sig)
            self.assertFalse(proc.stdout.close.called)
        import signal
        with patch.object(b.os,"waitid",side_effect=waitid),patch.object(b.os,"killpg",side_effect=killpg),patch.object(b.os,"set_blocking"),patch.object(b.selectors,"DefaultSelector",return_value=selector):
            self.assertEqual(b.leader_status(proc),0)
            b.kill_group(proc,2)
        self.assertEqual(order,["waitid",signal.SIGTERM,"waitid",signal.SIGKILL,"wait"])

    def test_049_3_space_two_copies_and_page_count(self):
        import print_backend as b
        from types import SimpleNamespace
        ws=self.root/"ws";ws.mkdir()
        image=ws/"page.jpg";image.write_bytes(JPEG)
        # Enough for one bounded PDF and reserve, not for two copies.
        free=300*1024*1024+len(JPEG)+1024*1024
        with patch.object(b.shutil,"disk_usage",return_value=SimpleNamespace(free=free)):
            with self.assertRaisesRegex(PrintError,"Недостатньо місця"):
                save_scans(self.store,[image],"PDF",ws)
        self.assertEqual(self.fixture.calls("img2pdf"),[])
        self.assertEqual(image.read_bytes(),JPEG)
        (self.root/"pdf-pages").write_text("2")
        with self.assertRaisesRegex(PrintError,"Кількість сторінок PDF"):
            save_scans(self.store,[image],"PDF",ws)
        self.assertEqual(image.read_bytes(),JPEG)
        self.assertFalse(list(ws.glob("result-*")))
        self.assertFalse(list((self.home/"Pictures"/"Скани").iterdir()))

    def test_049_3_source_open_failure_removes_created_temporary(self):
        import print_backend as b
        import builtins
        ws=self.root/"ws";ws.mkdir()
        image=ws/"page.jpg";image.write_bytes(JPEG)
        original=builtins.open
        def fail(path,*args,**kwargs):
            if path==image:raise OSError("fixture")
            return original(path,*args,**kwargs)
        with patch.object(b,"open",side_effect=fail,create=True):
            with self.assertRaises(OSError):save_scans(self.store,[image],"JPEG",ws)
        self.assertFalse(list((self.home/"Pictures"/"Скани").iterdir()))
        self.assertEqual(image.read_bytes(),JPEG)

    def test_049_3_jpeg_structure(self):
        import print_backend as b
        path=self.root/"page.jpg"
        self.assertEqual(b.jpeg_dimensions(path,300),(8,8))
        sof=JPEG.index(b"\xff\xc0")
        sos=JPEG.index(b"\xff\xda")
        for raw in (JPEG[:sof+2]+b"\x00\x02"+JPEG[sof+4:],
                    JPEG[:sof+5]+b"\x00\x00"+JPEG[sof+7:],
                    JPEG[:sos]+b"\xff\xd9"):
            path.write_bytes(raw)
            with self.assertRaisesRegex(PrintError,"Розміри JPEG"):
                b.jpeg_dimensions(path,300)

    def test_049_3_confirm_publication_identity_and_sync(self):
        import print_backend as b
        ws=self.root/"ws";ws.mkdir()
        image=ws/"page.jpg";image.write_bytes(JPEG)
        original=os.fsync
        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError("fixture")
            original(fd)
        with patch.object(b.os,"fsync",side_effect=fsync):
            result=b.save_scans(self.store,[image],"JPEG",ws)
            with self.assertRaises(PrintError):b.confirm_save(self.store,result)
        self.assertIsInstance(result,b.UnconfirmedSave)
        self.assertEqual(b.confirm_save(self.store,result),str(result))
        path=Path(result)
        old=path.stat()
        path.write_bytes(JPEG)
        os.utime(path,ns=(old.st_atime_ns,old.st_mtime_ns))
        with self.assertRaises(PrintError):b.confirm_save(self.store,result)
        path.rename(path.with_suffix(".old"))
        path.write_bytes(JPEG)
        with self.assertRaises(PrintError):b.confirm_save(self.store,result)
        self.assertEqual(image.read_bytes(),JPEG)

    def test_049b1_confirm_removes_only_matching_temporary_and_retries_sync(self):
        import print_backend as b
        ws=self.root/"ws";ws.mkdir()
        image=ws/"page.jpg";image.write_bytes(JPEG)
        unlink=os.unlink
        def fail_temp(name,*args,**kw):
            if str(name).startswith(".sklo-scan-"):raise OSError("fixture")
            return unlink(name,*args,**kw)
        with patch.object(b.os,"unlink",side_effect=fail_temp):
            result=b.save_scans(self.store,[image],"JPEG",ws)
        self.assertIsInstance(result,b.UnconfirmedSave)
        path=Path(result);temp=path.parent/result.temporary
        self.assertEqual(path.stat().st_nlink,2)
        self.assertEqual(temp.stat().st_ino,path.stat().st_ino)
        fsync=os.fsync
        def fail_sync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError("fixture")
            fsync(fd)
        with patch.object(b.os,"fsync",side_effect=fail_sync):
            with self.assertRaises(PrintError):b.confirm_save(self.store,result)
        self.assertFalse(temp.exists())
        self.assertEqual(path.stat().st_nlink,1)
        self.assertEqual(b.confirm_save(self.store,result),str(path))
        self.assertEqual(path.read_bytes(),JPEG)
        self.assertEqual(image.read_bytes(),JPEG)

    def test_049b1_confirm_rejects_replaced_temp_or_extra_link(self):
        import print_backend as b
        from files_backend import identity
        ws=self.root/"ws";ws.mkdir()
        image=ws/"page.jpg";image.write_bytes(JPEG)
        path=Path(b.save_scans(self.store,[image],"JPEG",ws))
        temp=path.parent/(".sklo-scan-"+"1"*32)
        temp.write_bytes(b"unrelated")
        result=b.UnconfirmedSave(str(path),identity(path.stat()),temp.name)
        with self.assertRaises(PrintError):b.confirm_save(self.store,result)
        self.assertEqual(temp.read_bytes(),b"unrelated")
        extra=path.with_suffix(".extra")
        os.link(path,extra)
        result=b.UnconfirmedSave(str(path),identity(path.stat()))
        with self.assertRaises(PrintError):b.confirm_save(self.store,result)
        self.assertEqual(extra.read_bytes(),JPEG)
        self.assertEqual(path.read_bytes(),JPEG)

    def test_timeout_and_private_workspace(self):
        start=time.monotonic()
        with self.assertRaisesRegex(PrintError,"Перевищено"):
            run(["slow"],timeout=.15)
        self.assertLess(time.monotonic()-start,3)
        with workspace(self.home,"test-") as directory:
            p=Path(directory)
            self.assertTrue(p.is_relative_to(self.home/".cache/sklo-shell/print049"))
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o700)
        self.assertFalse(p.exists())

    def test_file_selection_snapshot_and_rejection(self):
        path=self.home/"a.pdf";path.write_bytes(self.pdf.read_bytes())
        row=next(r for r in self.store.listing(str(self.home),False,"name",lambda:False) if r["name"]=="a.pdf")
        target=self.root/"copy.pdf"
        self.assertEqual(copy_source(self.store,str(self.home),row,target),".pdf")
        self.assertEqual(target.read_bytes(),path.read_bytes())
        path.write_bytes(b"%PDF-1.4\nchanged")
        with self.assertRaises(ValueError):copy_source(self.store,str(self.home),row,self.root/"changed.pdf")
        with self.assertRaisesRegex(PrintError,"PDF, JPEG"):
            copy_source(self.store,str(self.home),{"name":"file.docx"},self.root/"reject")
        self.assertEqual(pdf_pages(target),5)

if __name__=="__main__":
    unittest.main()
