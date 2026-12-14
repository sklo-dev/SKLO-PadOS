# SPDX-License-Identifier: GPL-2.0-or-later
import configparser
import subprocess
import sys
from pathlib import Path
import unittest

SYSTEM=Path(__file__).resolve().parents[1]
SCRIPT=SYSTEM/"usr/local/sbin/sklo-print-config"
SAMPLE="""# vendor
LogLevel debug
Port 631
Listen /run/cups/cups.sock
Listen 0.0.0.0:631
Browsing On
WebInterface Yes
IdleExitTimeout 300
DefaultShared Yes
PreserveJobFiles Yes
<Location />
  Order allow,deny
</Location>
<Policy default>
  <Limit All>
    Order deny,allow
  </Limit>
</Policy>
"""

class CupsConfigTests(unittest.TestCase):
    def transform(self,text,ok=True):
        result=subprocess.run([sys.executable,"-B",str(SCRIPT)],input=text,text=True,capture_output=True,timeout=3)
        self.assertEqual(result.returncode==0,ok,result.stderr)
        return result.stdout
    def test_vendor_policy_preserved_and_local_only(self):
        output=self.transform(SAMPLE)
        self.assertEqual([l for l in output.splitlines() if l.startswith("Listen ")],
                         ["Listen /run/cups/cups.sock","Listen localhost:631"])
        self.assertNotIn("Port 631",output)
        self.assertIn("<Policy default>\n  <Limit All>\n    Order deny,allow\n  </Limit>\n</Policy>",output)
        for line in ("Browsing Off","WebInterface No","IdleExitTimeout 60","DefaultShared No","PreserveJobFiles No",'PageLogFormat ""'):
            self.assertIn(line,output)
        self.assertEqual(self.transform(output),output)
    def test_ssl_listeners_removed_case_insensitively(self):
        text = SAMPLE + "SSLListen 0.0.0.0:631\nsslLISTEN [::]:631\nSsLpOrT 443\n"
        output = self.transform(text)
        self.assertNotRegex(output.lower(), r"(?m)^ssl(?:listen|port)\s")
        self.assertEqual(self.transform(output), output)

    def test_ambiguous_remote_or_include_rejected(self):
        for text in ("Include other.conf\n", "<Location />\nAllow @LOCAL\n</Location>\n",
                     "<Policy default>\n", "Port 631\\\n", "x"*1048577):
            self.assertEqual(self.transform(text,False),"")
    def test_socket_overrides_vendor_bindings(self):
        lines=(SYSTEM/"etc/systemd/system/cups.socket.d/049-local.conf").read_text().splitlines()
        self.assertEqual([l for l in lines if l.startswith("ListenStream=")],
            ["ListenStream=","ListenStream=/run/cups/cups.sock","ListenStream=127.0.0.1:631","ListenStream=[::1]:631"])

if __name__=="__main__":unittest.main()
