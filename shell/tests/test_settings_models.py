# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline settings contracts, without a system bus, radio or power service."""
from contextlib import contextmanager,redirect_stdout,redirect_stderr
import io,json,os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
from rfkill_model import RfkillModel,EVENT,RadioError
from power_model import PowerModel,PowerError,MODES
from dbus_adapter import GioAdapter,BusError
from bluez_model import BluezModel,ADAPTER,DEVICE
from bluez_agent import PairingPrompt
from nm_model import NmModel,NAME,ROOT,DEV,WIFI,AP,IP4,SETTINGS,CONNECTION,FALLBACK,fallback_network

class RadioTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.devices=self.root/"sys/class/rfkill"
        self.devices.mkdir(parents=True)
        for i,kind,soft,hard in ((0,"wlan",0,0),(1,"bluetooth",1,0),(2,"wwan",0,1)):
            p=self.devices/f"rfkill{i}";p.mkdir()
            for k,v in (("type",kind),("soft",soft),("hard",hard)):
                (p/k).write_text(str(v))
        self.writes=[]
        self.model=RfkillModel(self.root,self.write)
    def write(self,data):
        event=EVENT.unpack(data);self.writes.append(event)
        idx,kind,op,soft,hard=event
        for p in self.devices.iterdir():
            if (op==2 and int(p.name[6:])==idx) or (op==3 and
                    (kind==0 or (p/"type").read_text()=={1:"wlan",2:"bluetooth"}.get(kind))):
                (p/"soft").write_text(str(soft))
    def test_airplane_restore_and_manual_exception(self):
        before=self.model.read()
        self.model.airplane(True)
        self.assertEqual(self.writes,[(0,0,3,1,0)])
        self.assertTrue(all(v[1]==1 for v in self.model.read().values()))
        self.assertTrue(self.model.snapshot()["airplane"])
        self.model.set_radio("bluetooth",True)
        self.assertTrue(self.model.snapshot()["bluetooth"])
        self.assertTrue(self.model.snapshot()["airplane"])
        self.model.airplane(True)
        self.model.airplane(False)
        self.assertEqual(self.model.read(),before)
        self.assertFalse(self.model.snapshot()["airplane"])
    def test_device_file_event_and_hard_block(self):
        dev=self.root/"dev";dev.mkdir();(dev/"rfkill").touch()
        model=RfkillModel(self.root)
        model.set_radio("wlan",False)
        self.assertEqual((dev/"rfkill").read_bytes(),EVENT.pack(0,1,3,1,0))
        (self.devices/"rfkill0/hard").write_text("1")
        self.assertFalse(model.snapshot()["wifi"])
        self.assertTrue(model.snapshot()["wifiHard"])
    def test_failed_restore_retains_snapshot(self):
        self.model.airplane(True)
        with patch.object(self.model,"writer",side_effect=OSError):
            with self.assertRaises(OSError):self.model.airplane(False)
        self.assertTrue(self.model.snapshot()["airplane"])
        self.model.airplane(False)
        self.assertFalse(self.model.snapshot()["airplane"])
    def test_absent_invalid_and_fallback(self):
        with self.assertRaises(RadioError):self.model.set_radio("wwan",True)
        (self.devices/"rfkill0/soft").write_text("bad")
        with self.assertRaises(RadioError):self.model.snapshot()
        self.assertIn("невідомий",fallback_network(self.root)["current"].lower())
        path=self.root/"sys/class/net/example0"
        (path/"wireless").mkdir(parents=True)
        (path/"operstate").write_text("up")
        self.assertEqual(fallback_network(self.root)["current"],"example0 (SSID невідомий)")

class PowerTests(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.log=self.root/"calls"
        script=self.root/"sklo-power"
        # This executable records argv and returns synthetic responses only.
        script.write_text("#!/usr/bin/python3\nimport json,sys\nfrom pathlib import Path\n"
            "p=Path(__file__).with_name('calls')\n"
            "with p.open('a') as f: f.write(json.dumps(sys.argv[1:])+'\\n')\n"
            "if sys.argv[1:]==['status']: print(json.dumps(dict(mode='default',kernel='6.12.118-sklocp1',kernels=[dict(id='cp1',label='SKLO CP1'),dict(id='debian',label='Debian')])))\n"
            "else: print('OK')\n")
        script.chmod(0o700)
        self.env=patch.dict(os.environ,PATH=str(self.root)+os.pathsep+os.environ.get("PATH",""))
        self.env.start();self.addCleanup(self.env.stop)
        self.model=PowerModel("sklo-power")
    def calls(self):
        return [json.loads(v) for v in self.log.read_text().splitlines()] if self.log.exists() else []
    def test_confirmation_all_actions_and_kernel_labels(self):
        s=self.model.refresh()
        self.assertEqual([x["id"] for x in s["kernels"]],["cp1","debian"])
        for action,ident,argv in (("poweroff","",["power","poweroff"]),("reboot","",["power","reboot"]),
               ("firmware","",["power","firmware"]),("kernel","cp1",["reboot-kernel","cp1"]),
               ("kernel","debian",["reboot-kernel","debian"])):
            before=self.calls()
            self.assertFalse(self.model.confirm(True))
            title=self.model.prepare(action,ident)
            self.assertIn("?",title)
            self.assertEqual(self.calls(),before)
            self.assertFalse(self.model.confirm(False))
            self.assertEqual(self.calls(),before)
            self.model.prepare(action,ident)
            self.assertTrue(self.model.confirm(True))
            self.assertEqual(self.calls(),before+[argv])
            self.assertFalse(self.model.confirm(True))
        with self.assertRaises(PowerError):self.model.prepare("kernel","missing")
        self.assertFalse(self.model.confirm(True))
    def test_modes_and_failure_codes(self):
        for mode in MODES:
            self.model.charge(mode)
            self.assertEqual(self.calls()[-2:],[["charge-mode",mode],["status"]])
        with self.assertRaises(PowerError):self.model.charge("wrong")
        with patch("power_model.subprocess.run",return_value=SimpleNamespace(returncode=2,stdout=b"",stderr=b"secret")):
            with self.assertRaisesRegex(PowerError,"недоступний"):self.model.refresh()
        self.assertIsNone(self.model.status)

class FakeBus:
    def __init__(self):
        self.calls=[]
        self.objects={}
        self.props={}
        self.answers={}
        self.unavailable=False
    def begin(self,seconds=15):pass
    def variant(self,sig,value):return (sig,value)
    def call(self,name,path,iface,method,signature="",args=(),**kwargs):
        self.calls.append((name,path,iface,method,signature,args))
        if self.unavailable:raise BusError("offline")
        return self.answers.get(method,())
    def managed(self,name):
        if self.unavailable:raise BusError("offline")
        return self.objects
    def properties(self,name,path,iface):return self.props[path,iface]
    def set(self,name,path,iface,key,sig,value):
        self.calls.append(("set",name,path,iface,key,sig,value))
        self.objects[path][iface][key]=value
    @contextmanager
    def pairing(self,device,prompt):
        self.calls.append(("agent",device))
        yield SimpleNamespace(cancellable=None)

class BluezTests(unittest.TestCase):
    def test_list_scan_power_and_actions(self):
        bus=FakeBus()
        bus.objects={"/a":{ADAPTER:{"Powered":True}},
                     "/d":{DEVICE:{"Adapter":"/a","Alias":"Навушники","Paired":True,"Connected":False}},
                     "/x":{DEVICE:{"Adapter":"/b","Alias":"Інший"}}}
        model=BluezModel(bus)
        self.assertEqual([d["id"] for d in model.refresh()["devices"]],["/d"])
        self.assertTrue(model.scan(True)["discovering"])
        model.stop_discovery()
        model.power(False)
        for action,method in (("pair","Pair"),("connect","Connect"),("disconnect","Disconnect"),("forget","RemoveDevice")):
            model.action(action,"/d",PairingPrompt())
            self.assertTrue(any(len(c)>3 and c[3]==method for c in bus.calls))
        self.assertIn(("agent","/d"),bus.calls)
        self.assertTrue(any(len(c)>3 and c[3]=="StopDiscovery" for c in bus.calls))
        with self.assertRaises(BusError):model.action("connect","/x",PairingPrompt())
    def test_prompt_confirmation_and_cancel(self):
        prompt=PairingPrompt()
        answers=[]
        thread=threading.Thread(target=lambda:answers.append(prompt.request("pin","PIN")))
        thread.start()
        self.addCleanup(prompt.cancel)
        self.addCleanup(lambda:thread.join(2))
        import time
        deadline=time.monotonic()+2
        while not prompt.snapshot() and time.monotonic()<deadline:time.sleep(.005)
        token=prompt.snapshot()["token"]
        prompt.respond(token+1,True,"wrong")
        self.assertTrue(thread.is_alive())
        prompt.respond(token,True,"1234")
        thread.join(2)
        self.assertEqual(answers,[(True,"1234")])
        self.assertFalse(prompt.snapshot())
        hook=[]
        prompt.attach_cancel(lambda:hook.append(True))
        prompt.cancel()
        self.assertEqual(hook,[True])

class NmTests(unittest.TestCase):
    def setUp(self):
        self.bus=FakeBus()
        b=self.bus
        b.answers.update(GetDevices=(["/w"],),GetAllAccessPoints=(["/ap","/open"],),
                         ListConnections=(["/saved"],),GetSettings=({"connection":{"type":"802-11-wireless"},"802-11-wireless":{"ssid":[115]}},))
        b.props.update({("/w",DEV):{"DeviceType":2,"Ip4Config":"/ip"},
                        ("/w",WIFI):{"ActiveAccessPoint":"/open"},
                        ("/ap",AP):{"Ssid":list(b"new"),"Strength":74,"Flags":1,"RsnFlags":0x100},
                        ("/open",AP):{"Ssid":[115],"Strength":88,"Flags":0},
                        ("/ip",IP4):{"AddressData":[{"address":"192.0.2.10"}]}})
        self.model=NmModel(b,lambda:{"current":"fixture0","ip":""})
    def test_password_only_in_variant_and_saved_profile(self):
        rows=self.model.refresh()
        self.assertEqual(rows["current"],"s")
        self.assertEqual(rows["ip"],"192.0.2.10")
        self.assertEqual(rows["networks"][1]["strength"],74)
        secret="fixture-not-a-real-password"
        out,err=io.StringIO(),io.StringIO()
        with patch("subprocess.run") as process,redirect_stdout(out),redirect_stderr(err):
            self.model.connect("/ap",secret)
            process.assert_not_called()
        self.assertNotIn(secret,out.getvalue()+err.getvalue())
        call=next(c for c in self.bus.calls if c[3]=="AddAndActivateConnection")
        self.assertEqual(call[4],"a{sa{sv}}oo")
        cfg,device,ap=call[5]
        self.assertEqual(cfg["802-11-wireless-security"]["psk"],("s",secret))
        self.assertEqual(cfg["802-11-wireless"]["ssid"],("ay",list(b"new")))
        self.assertEqual((device,ap),("/w","/ap"))
        self.assertNotIn(secret,json.dumps(self.model.refresh(),ensure_ascii=False))
        self.model.connect("/open")
        self.assertTrue(any(c[3]=="ActivateConnection" and c[5]==("/saved","/w","/open") for c in self.bus.calls))
        self.model.forget("/saved")
        self.model.scan()
        self.assertTrue(any(c[3]=="Delete" for c in self.bus.calls))
        self.assertTrue(any(c[3]=="RequestScan" for c in self.bus.calls))
    def test_unavailable_and_invalid(self):
        self.model.refresh()
        with self.assertRaises(BusError):self.model.connect("/ap")
        with self.assertRaises(BusError):self.model.connect("/missing")
        self.bus.unavailable=True
        s=self.model.refresh()
        self.assertFalse(s["available"])
        self.assertEqual(s["message"],FALLBACK)
        self.assertEqual(s["current"],"fixture0")
    def test_missing_gi_does_not_crash(self):
        import builtins
        original=builtins.__import__
        def unavailable(name,*args,**kwargs):
            if name=="gi":raise ImportError
            return original(name,*args,**kwargs)
        model=NmModel(GioAdapter(),lambda:{"current":"fixture0","ip":""})
        with patch("builtins.__import__",side_effect=unavailable):
            self.assertFalse(model.refresh()["available"])
            with self.assertRaises(BusError):BluezModel(GioAdapter()).refresh()

if __name__=="__main__":unittest.main()
