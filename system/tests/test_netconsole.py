# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the installed shell scripts with a synthetic configfs; no real network/root."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SYSTEM = Path(__file__).resolve().parents[1]
HELPER = "usr/local/sbin/sklo-netconsole"
DISPATCH = "etc/NetworkManager/dispatcher.d/90-sklo-netconsole"
PRE_DOWN = "etc/NetworkManager/dispatcher.d/pre-down.d/90-sklo-netconsole"
SLEEP = "usr/lib/systemd/system-sleep/sklo-netconsole"
# RFC1918 addresses and locally administered synthetic MACs only.
ATTRS = {"enabled": "0", "dev_name": "eth0", "local_ip": "0.0.0.0",
         "local_port": "6665", "remote_ip": "0.0.0.0", "remote_port": "6666",
         "remote_mac": "ff:ff:ff:ff:ff:ff"}
MAC = "02:11:22:33:44:55"
TOOLS = r'''#!/usr/bin/python3 -S
import json, os, sys
from pathlib import Path
import subprocess
root=Path(os.environ['SKLO_NETCONSOLE_ROOT'])
fs=root/'sys/kernel/config'
target=fs/'netconsole/sklo'
name=Path(sys.argv[0]).name
args=sys.argv[1:]
def record(*items):
    with (root/'calls').open('a') as f: f.write(json.dumps(items)+'\n')
def put(p,v): p.write_text(str(v)+'\n')
if name=='timeout':
    # Model attribute writes and enforce the real configfs disabled rule.
    if '/bin/sh' in args and args[args.index('/bin/sh')+1]=='-c':
        value,path=args[-2:]; p=Path(path)
        assert p.parent==target and p.is_file()
        record('write',p.name,value)
        if p.name!='enabled' and (target/'enabled').read_text().strip()=='1':sys.exit(1)
        if (root/'fail-write').exists() and (root/'fail-write').read_text().strip()==p.name:sys.exit(1)
        put(p,value);sys.exit(0)
    os.execv(os.environ['REAL_TIMEOUT'],['timeout',*args])
elif name=='findmnt':
    assert args==['-rn','-M',str(fs),'-o','FSTYPE']
    if not (root/'mounted').exists():sys.exit(1)
    print((root/'mounted').read_text().strip())
elif name=='mount':
    assert args==['-t','configfs','configfs',str(fs)]
    record('mount',*args);put(root/'mounted','configfs')
elif name=='modprobe':
    assert args==['netconsole']
    record('modprobe',*args);(fs/'netconsole').mkdir(exist_ok=True)
elif name=='mkdir':
    if args==[str(target)]:
        target.mkdir()
        for k,v in json.loads(os.environ['ATTRS']).items():put(target/k,v)
        record('mkdir',str(target))
    else:os.execv(os.environ['REAL_MKDIR'],['mkdir',*args])
elif name=='rmdir':
    assert args==[str(target)]
    assert (target/'enabled').read_text().strip()=='0'
    for p in target.iterdir():p.unlink()
    target.rmdir();record('rmdir',str(target))
elif name=='ip':
    record('ip',*args)
    if args==['-4','route','show','default']: file='default'
    elif args[:3]==['-4','route','get']:file='route'
    elif args[:4]==['-4','neigh','show','to']:file='neighbor'
    else:sys.exit(2)
    print((root/file).read_text(),end='')
elif name=='ping':
    record('ping',*args)
    sys.exit(1) # an ICMP reply is not necessary for a resolved ARP entry
elif name=='dmesg':
    assert args[0]=='-n'
    record('dmesg',*args);put(root/'proc/sys/kernel/printk',args[1]+' 4 1 7')
elif name=='logger':
    assert args[:3]==['-t','sklo-netconsole','--']
    record('log',args[3])
else:sys.exit(2)
'''


class NetconsoleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.target = self.root / "sys/kernel/config/netconsole/sklo"
        self.target.parent.parent.mkdir(parents=True)
        (self.root / "run").mkdir()
        (self.root / "proc/sys/kernel").mkdir(parents=True)
        (self.root / "proc/sys/kernel/printk").write_text("4 4 1 7\n")
        for rel in (HELPER, DISPATCH, PRE_DOWN, SLEEP):
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(SYSTEM / rel, dst)
            dst.chmod(0o755)
        self.config = self.root / "etc/sklo/netconsole.conf"
        self.config.parent.mkdir(parents=True)
        self.configure()
        self.set_route()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = dict(os.environ, SKLO_NETCONSOLE_ROOT=str(self.root),
                        PATH=str(self.bin)+os.pathsep+os.environ["PATH"],
                        REAL_TIMEOUT=shutil.which("timeout"), REAL_MKDIR=shutil.which("mkdir"),
                        ATTRS=json.dumps(ATTRS))
        for name in ("timeout", "findmnt", "mount", "modprobe", "mkdir", "rmdir", "ip", "ping", "dmesg", "logger"):
            path = self.bin / name
            path.write_text(TOOLS)
            path.chmod(0o755)

    def configure(self, **changes):
        values = dict(ENABLED="1", TARGET_IP="192.168.2.186", TARGET_PORT="6666",
                      LOCAL_PORT="6665", IFACE="", TARGET_MAC="", CONSOLE_LOGLEVEL="7",
                      SLEEP_POLICY="pause")
        values.update(changes)
        self.config.write_text("# fixture\n"+"\n".join(f"{k}={v}" for k,v in values.items())+"\n")
        self.config.chmod(0o644)

    def set_route(self, iface="wlp1s0", source="192.168.2.232", target="192.168.2.186", gateway="", mac=MAC):
        (self.root/"default").write_text(f"default via 192.168.2.1 dev spare0 metric 900\ndefault via 192.168.2.1 dev {iface} metric 100\n")
        via=f" via {gateway}" if gateway else ""
        (self.root/"route").write_text(f"{target}{via} dev {iface} src {source} uid 0\n    cache\n")
        (self.root/"neighbor").write_text(f"{gateway or target} dev {iface} lladdr {mac} REACHABLE\n")

    def call(self, rel=HELPER, *args, success=True):
        p = subprocess.run([str(self.root/rel),*args], env=self.env,
                           text=True, capture_output=True, timeout=20)
        if success: self.assertEqual(p.returncode,0,p.stderr+p.stdout)
        else: self.assertNotEqual(p.returncode,0,p.stdout)
        return p.stdout

    def calls(self, kind):
        path=self.root/"calls"
        return [v[1:] for line in path.read_text().splitlines() if (v:=json.loads(line))[0]==kind] if path.exists() else []

    def clear(self): (self.root/"calls").write_text("")
    def enabled(self): return self.target.exists() and (self.target/"enabled").read_text().strip()=="1"
    def attr(self,key): return (self.target/key).read_text().strip()

    def test_create_idempotent_update_and_down(self):
        self.call(HELPER,"up")
        self.assertTrue(self.enabled())
        self.assertEqual(self.calls("mount")[0][:3],["-t","configfs","configfs"])
        self.assertEqual(self.calls("modprobe"),[["netconsole"]])
        self.assertEqual(self.calls("write"),[["dev_name","wlp1s0"],["local_ip","192.168.2.232"],
            ["local_port","6665"],["remote_ip","192.168.2.186"],["remote_port","6666"],
            ["remote_mac",MAC],["enabled","1"]])
        self.assertEqual(self.calls("dmesg"),[["-n","7"]])
        self.clear();self.call(HELPER,"up")
        self.assertFalse(self.calls("write"));self.assertFalse(self.calls("dmesg"))
        self.set_route(source="192.168.2.234",mac="02:11:22:33:44:66")
        self.clear();self.call(HELPER,"up")
        self.assertEqual(self.calls("write")[0],["enabled","0"])
        self.assertEqual(self.calls("write")[-1],["enabled","1"])
        self.assertEqual(self.attr("local_ip"),"192.168.2.234")
        self.assertEqual(self.attr("remote_mac"),"02:11:22:33:44:66")
        self.assertIn("enabled=1",self.call(HELPER,"status"))
        self.clear();self.call(HELPER,"down");self.call(HELPER,"down")
        self.assertFalse(self.target.exists());self.assertEqual(self.calls("write"),[["enabled","0"]])

    def test_gateway_explicit_interface_and_mac(self):
        self.configure(TARGET_IP="10.8.0.5",IFACE="wifi-test")
        self.set_route(iface="wifi-test",target="10.8.0.5",gateway="192.168.2.1")
        self.call(HELPER,"up")
        self.assertEqual(self.calls("ping"),[["-n","-I","wifi-test","-c","1","-W","1","192.168.2.1"]])
        self.assertIn(["-4","route","get","10.8.0.5","oif","wifi-test"],self.calls("ip"))
        self.assertIn(["-4","neigh","show","to","192.168.2.1","dev","wifi-test"],self.calls("ip"))
        self.configure(TARGET_IP="10.8.0.5",IFACE="wifi-test",TARGET_MAC="02:AB:CD:EF:12:34")
        self.clear();self.call(HELPER,"up")
        self.assertFalse(self.calls("ping"));self.assertEqual(self.attr("remote_mac"),"02:ab:cd:ef:12:34")

    def test_invalid_config_and_injection_do_not_change_target(self):
        self.call(HELPER,"up")
        marker=self.root/"injected"
        bads=[dict(ENABLED="yes"),dict(TARGET_IP="192.168.2.256"),dict(TARGET_IP="8.8.8.8"),
              dict(TARGET_IP=""),dict(TARGET_PORT="65536"),dict(LOCAL_PORT="0"),
              dict(IFACE="../x"),dict(IFACE="-bad"),dict(IFACE="a"*16),
              dict(TARGET_MAC="ff:ff:ff:ff:ff:ff"),dict(TARGET_MAC="00:00:00:00:00:00"),
              dict(TARGET_MAC="zz:11:22:33:44:55"),dict(CONSOLE_LOGLEVEL="9"),dict(SLEEP_POLICY="maybe"),
              dict(TARGET_IP=f"$(touch {marker})"),dict(TARGET_IP=f"192.168.2.186;touch {marker}")]
        for bad in bads:
            with self.subTest(bad=bad):
                self.configure(**bad);self.clear();self.call(HELPER,"up",success=False)
                self.assertTrue(self.enabled());self.assertFalse(self.calls("write"));self.assertFalse(self.calls("ip"))
                self.assertIn("invalid configuration",self.calls("log")[0][0])
        self.configure();self.config.write_text(self.config.read_text()+"ENABLED=0\n")
        self.call(HELPER,"up",success=False)
        self.assertFalse(marker.exists());self.assertTrue(self.enabled())

    def test_disabled_and_missing_configuration(self):
        self.configure(ENABLED="0",TARGET_IP="")
        self.call(HELPER,"up");self.assertFalse(self.target.exists());self.assertFalse(self.calls("mount"))
        self.configure();self.call(HELPER,"up");self.configure(ENABLED="0")
        self.call(HELPER,"up");self.assertFalse(self.target.exists())
        self.config.unlink();self.call(HELPER,"up");self.assertFalse(self.target.exists())

    def test_unavailable_route_neighbor_or_attribute_fail_closed(self):
        self.call(HELPER,"up")
        (self.root/"neighbor").write_text("192.168.2.186 dev wlp1s0 FAILED\n")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())
        self.set_route();(self.root/"fail-write").write_text("remote_mac")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())
        (self.root/"fail-write").unlink();self.call(HELPER,"up");self.assertTrue(self.enabled())
        (self.root/"default").write_text("")
        self.call(HELPER,"up",success=False);self.assertFalse(self.enabled())

    def test_dispatch_events_and_nondefault_interface(self):
        self.call(DISPATCH,"spare0","up");self.assertFalse(self.target.exists())
        self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.clear();self.call(DISPATCH,"spare0","down");self.call(DISPATCH,"wlp1s0","vpn-up")
        self.assertFalse(self.calls("write"));self.assertTrue(self.enabled())
        self.set_route(source="192.168.2.235");self.call(DISPATCH,"wlp1s0","dhcp4-change")
        self.assertEqual(self.attr("local_ip"),"192.168.2.235")
        self.set_route(mac="02:11:22:33:44:77");self.call(DISPATCH,"","connectivity-change")
        self.assertEqual(self.attr("remote_mac"),"02:11:22:33:44:77")
        (self.root/"default").write_text("")
        self.call(PRE_DOWN,"wlp1s0","pre-down");self.assertFalse(self.target.exists())
        self.call(DISPATCH,"wlp1s0","down");self.assertFalse(self.target.exists())
        self.set_route();self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.call(DISPATCH,"wlp1s0","down");self.assertFalse(self.target.exists())
        self.configure(TARGET_IP="invalid");self.call(DISPATCH,"wlp1s0","up")

    def test_sleep_pause_restore_and_dispatch_barrier(self):
        self.call(HELPER,"up");self.call(SLEEP,"pre","suspend");self.assertFalse(self.enabled())
        self.call(DISPATCH,"wlp1s0","up");self.assertFalse(self.enabled())
        self.call(SLEEP,"pre","suspend");self.call(DISPATCH,"wlp1s0","down")
        self.assertFalse(self.target.exists())
        self.set_route(mac="02:11:22:33:44:88");self.call(SLEEP,"post","suspend")
        self.assertTrue(self.enabled());self.assertEqual(self.attr("remote_mac"),"02:11:22:33:44:88")
        self.clear();self.call(SLEEP,"post","suspend");self.assertFalse(self.calls("write"))
        self.call(SLEEP,"pre","suspend");self.call(HELPER,"down");self.call(SLEEP,"post","suspend")
        self.assertFalse(self.target.exists())

    def test_sleep_inactive_keep_and_resume_without_route(self):
        self.call(SLEEP,"pre","suspend");self.call(DISPATCH,"wlp1s0","up")
        self.call(SLEEP,"post","suspend");self.assertFalse(self.target.exists())
        self.call(HELPER,"up");self.configure(SLEEP_POLICY="keep");self.clear()
        self.call(SLEEP,"pre","suspend");self.call(SLEEP,"post","suspend")
        self.assertTrue(self.enabled());self.assertFalse(self.calls("write"))
        self.configure();self.call(SLEEP,"pre","suspend")
        (self.root/"default").write_text("")
        self.call(SLEEP,"post","suspend");self.assertFalse(self.enabled())
        self.set_route();self.call(DISPATCH,"wlp1s0","up");self.assertTrue(self.enabled())
        self.configure(SLEEP_POLICY="invalid");self.call(SLEEP,"pre","suspend")

    def test_lock_excludes_parallel_writes(self):
        self.call(HELPER,"up");self.clear()
        fd=os.open(self.root/"run/sklo-netconsole",os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.call(HELPER,"down",success=False)
            self.assertTrue(self.enabled());self.assertFalse(self.calls("write"))
            self.assertTrue(any("lock busy" in row[0] for row in self.calls("log")))
        finally:os.close(fd)


if __name__ == "__main__":
    unittest.main()
