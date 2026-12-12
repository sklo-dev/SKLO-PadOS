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
JPEG = b"\xff\xd8\xff\xe0\x00\x02\xff\xd9"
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
    elif args[:3]==["-W","not-completed","-o"]:
        if (root/"job-state").read_text().strip() in ("pending","processing","held"):
            print(args[3]+"-42 user 512")
    else:sys.exit(2)
elif name=="ippfind":
    assert args[:3]==["_ipps._tcp.local.","-T","3"]
    print((root/"services").read_text(),end="")
elif name=="ipptool":
    if args[-1].endswith("print_job.test"):
        print("    job-state (enum) = "+(root/"job-state").read_text().strip())
    elif "canon.local" in args[-2]:
        print((root/"canon-attrs").read_text(),end="")
    elif "epson.local" in args[-2]:
        print((root/"epson-attrs").read_text(),end="")
    else:sys.exit(2)
elif name=="lp":
    assert args[0]=="-d" and args[-2]=="--"
    assert Path(args[-1]).is_file()
    if (root/"lp-fail").exists():sys.exit(1)
    print("request id is "+args[1]+"-42 (1 file(s))")
elif name=="cancel":
    assert args==["Canon_TS3100_series-42"]
    (root/"job-state").write_text("canceled")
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
                sys.exit(1)
            signal.signal(signal.SIGINT,stop)
            (root/"scan-started").touch()
            time.sleep(120)
        sys.stdout.buffer.write((root/"page.jpg").read_bytes())
elif name=="img2pdf":
    assert all(Path(x).suffix==".jpg" and Path(x).is_file() for x in args)
    sys.stdout.buffer.write(b"%PDF-1.4\nfixture\n")
elif name=="pdfinfo":
    assert Path(args[0]).read_bytes().startswith(b"%PDF-")
    print("Pages: 5\nEncrypted: no")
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
        (self.root/"services").write_text(CANON+"\tipps://canon.local./ipp/print\n"+
                                            EPSON+"\tipps://epson.local./ipp/print\n"+
                                            "Canon TS3100 fake\tipps://outside.example/ipp\n")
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
        with (self.root/"services").open("a") as f:f.write(EPSON+"\tipps://second.local./ipp/print\n")
        self.assertEqual(discover_printers(),[])

    def test_simplex_argv_range_copies_color(self):
        opts=Options(CQ,3,"monochrome","Letter",2,4,True)
        self.assertEqual(submit(self.pdf,opts,5),CQ+"-42")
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
            submit(self.pdf,opts,6,1)
            submit(self.pdf,opts,6,2)
            a,b=self.fixture.calls("lp")[-2:]
            self.assertIn("page-ranges="+",".join(map(str,odd)),a)
            self.assertIn("page-ranges="+",".join(map(str,even)),b)
            self.assertIn("outputorder=normal",a)
            self.assertIn("outputorder=reverse",b)
        with self.assertRaises(PrintError):submit(self.pdf,Options(CQ,copies=2,last=2,duplex=True),5,1)
        with self.assertRaises(PrintError):submit(self.pdf,Options("-bad"),5)

    def test_jobs_and_cancel(self):
        job=submit(self.pdf,Options(CQ),5)
        self.assertEqual(job_state(job),"pending")
        (self.root/"job-state").write_text("completed")
        self.assertEqual(job_state(job),"completed")
        cancel_job(job)
        self.assertEqual(job_state(job),"canceled")
        with self.assertRaises(PrintError):cancel_job("-a")

    def test_submission_failure_never_retries(self):
        (self.root/"lp-fail").touch()
        with self.assertRaisesRegex(PrintError,"Перевірте чергу CUPS"):
            submit(self.pdf,Options(CQ),5)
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
        finally:thread.join()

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
