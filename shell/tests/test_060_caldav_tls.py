# SPDX-License-Identifier: GPL-2.0-or-later
"""Loopback-only HTTPS fixture; never install a CA in the system trust store."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
from pathlib import Path
import unittest
from unittest.mock import patch
from caldav_client import Budget,CalDAVError,Client,transport,tls_context

XML=b'<D:multistatus xmlns:D="DAV:"/>'


class Handler(BaseHTTPRequestHandler):
    protocol_version="HTTP/1.1"
    def log_message(self,*_args):pass
    def do_PROPFIND(self):
        self.rfile.read(int(self.headers.get("Content-Length","0")))
        self.send_response(207)
        self.send_header("Content-Length",str(len(XML)))
        self.send_header("Connection","close")
        self.end_headers()
        try:
            if self.path=="/slow":
                for byte in XML:
                    self.wfile.write(bytes([byte]))
                    self.wfile.flush()
                    time.sleep(.15)
            else:
                self.wfile.write(XML)
        except OSError:
            pass


@unittest.skipUnless(shutil.which("openssl"),"Потрібний openssl для синтетичного сертифіката")
class TLSTests(unittest.TestCase):
    def test_verified_hostname_and_absolute_deadline(self):
        with tempfile.TemporaryDirectory() as tmp:
            cert=Path(tmp)/"cert.pem"
            key=Path(tmp)/"key.pem"
            subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes",
                            "-keyout",str(key),"-out",str(cert),"-days","1",
                            "-subj","/CN=CalDAV test only","-addext","subjectAltName=IP:127.0.0.1"],
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True,timeout=10)
            server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
            server.daemon_threads=True
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(cert,key)
            server.socket=ctx.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            base="https://127.0.0.1:"+str(server.server_port)
            headers={"Connection":"close"}
            try:
                # The real system trust store must reject our self-signed cert.
                with self.assertRaises(CalDAVError):
                    transport("PROPFIND",base+"/",headers,b"",Budget(seconds=3))
                keylog=Path(tmp)/"tls-keys.log"
                with patch.dict(os.environ,{"SSL_CERT_FILE":str(cert),"SSLKEYLOGFILE":str(keylog)}):
                    trusted=tls_context()
                    self.assertTrue(trusted.check_hostname)
                    self.assertEqual(trusted.verify_mode,ssl.CERT_REQUIRED)
                    self.assertGreaterEqual(trusted.minimum_version,ssl.TLSVersion.TLSv1_2)
                    self.assertIsNone(trusted.keylog_filename)
                    self.assertFalse(keylog.exists())
                    status,_,data=transport("PROPFIND",base+"/",headers,b"",Budget(seconds=3))
                    self.assertEqual((status,data),(207,XML))
                    self.assertFalse(keylog.exists())
                    keylog.write_bytes(b"synthetic-existing-content\n")
                    status,_,data=transport("PROPFIND",base+"/",headers,b"",Budget(seconds=3))
                    self.assertEqual((status,data),(207,XML))
                    self.assertEqual(keylog.read_bytes(),b"synthetic-existing-content\n")
                    with self.assertRaises(CalDAVError):
                        transport("PROPFIND",base.replace("127.0.0.1","localhost")+"/",headers,b"",Budget(seconds=3))
                    before=time.monotonic()
                    with self.assertRaises(CalDAVError):
                        transport("PROPFIND",base+"/slow",headers,b"",Budget(seconds=.35))
                    self.assertLess(time.monotonic()-before,2)
                    # Screen off cancels an already-running read.
                    stop=threading.Event()
                    timer=threading.Timer(.25,stop.set)
                    timer.start()
                    try:
                        before=time.monotonic()
                        with self.assertRaises(CalDAVError):
                            transport("PROPFIND",base+"/slow",headers,b"",Budget(lambda:not stop.is_set(),seconds=3))
                        self.assertLess(time.monotonic()-before,2)
                    finally:timer.cancel();timer.join()
                    self.assertEqual(keylog.read_bytes(),b"synthetic-existing-content\n")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(2)
