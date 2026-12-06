# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline settings contracts, without a system bus, radio or power service."""
from contextlib import contextmanager,redirect_stdout,redirect_stderr
import io,json,os,stat,subprocess
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import MagicMock,patch
from types import SimpleNamespace
from rfkill_model import RfkillModel,EVENT,RadioError
from power_model import PowerModel,PowerError,MODES
from dbus_adapter import GioAdapter,BusError,BLUEZ,NM,DBUS,PROPERTIES,OBJECT_MANAGER
from bluez_model import BluezModel,ADAPTER,DEVICE
from bluez_agent import PairingPrompt,PairingAgent,PATH
from nm_model import NmModel,NAME,ROOT,DEV,WIFI,AP,IP4,SETTINGS,CONNECTION,FALLBACK,NO_WIFI,ACCESS_DENIED,fallback_network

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
        self.state_path=self.root/"state"/"airplane.json"
        self.model=RfkillModel(self.root,self.write,state_path=self.state_path)
    def write(self,data):
        event=EVENT.unpack(data);self.writes.append(event)
        idx,kind,op,soft,hard=event
        self.assertEqual(op,2)
        self.assertEqual(hard,0)
        radio=self.devices/f"rfkill{idx}"
        self.assertEqual((radio/"type").read_text(),{1:"wlan",2:"bluetooth"}[kind])
        (radio/"soft").write_text(str(soft))
    def test_airplane_restore_and_manual_exception(self):
        before=self.model.read()
        self.model.airplane(True)
        self.assertEqual(self.writes,[(0,1,2,1,0)])
        self.assertEqual([row[1] for row in self.model.read().values()],[1,1,0])
        self.assertEqual(stat.S_IMODE(self.state_path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.state_path.parent.stat().st_mode),0o700)
        self.assertEqual(list(self.state_path.parent.iterdir()),[self.state_path])
        self.model=RfkillModel(self.root,self.write,state_path=self.state_path)
        self.assertTrue(self.model.snapshot()["airplane"])
        self.model.set_radio("bluetooth",True)
        self.assertTrue(self.model.snapshot()["bluetooth"])
        self.assertTrue(self.model.snapshot()["airplane"])
        self.model.airplane(True)
        self.model.airplane(False)
        self.assertEqual(self.model.read(),before)
        self.assertFalse(self.model.snapshot()["airplane"])
        self.assertFalse(self.state_path.exists())
        self.assertEqual(self.writes,[(0,1,2,1,0),(1,2,2,0,0),(0,1,2,0,0),(1,2,2,1,0)])

    def test_hotplug_is_not_changed_and_active_switch_survives_removal(self):
        self.model.airplane(True)
        (self.devices/"rfkill0").rename(self.root/"unplugged-wifi")
        (self.devices/"rfkill1").rename(self.root/"unplugged-bluetooth")
        self.assertTrue(self.model.snapshot()["airplaneAvailable"])
        (self.root/"unplugged-wifi").rename(self.devices/"rfkill3")
        (self.devices/"rfkill3/soft").write_text("0")
        self.model.airplane(False)
        self.assertEqual(self.writes,[(0,1,2,1,0)])
        self.assertTrue(self.model.snapshot()["wifi"])

    def test_write_error_is_wrapped_and_snapshot_can_be_recovered(self):
        model=RfkillModel(self.root,state_path=self.state_path)
        with self.assertRaisesRegex(RadioError,"радіомодуля"):
            model.airplane(True)
        self.assertTrue(model.snapshot()["airplane"])
        self.assertTrue(model.snapshot()["wifi"])
        model.airplane(False)
        self.assertFalse(self.state_path.exists())

    def test_device_file_event_and_hard_block(self):
        dev=self.root/"dev";dev.mkdir();(dev/"rfkill").touch()
        model=RfkillModel(self.root,state_path=self.state_path)
        model.set_radio("wlan",False)
        self.assertEqual((dev/"rfkill").read_bytes(),EVENT.pack(0,1,2,1,0))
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
        for code,message in ((1,"відхилив запит"),(2,"недоступний")):
            with self.subTest(code=code),patch("power_model.subprocess.Popen") as popen:
                process=popen.return_value.__enter__.return_value
                process.returncode=code
                process.communicate.return_value=(b"",None)
                with self.assertRaisesRegex(PowerError,message):
                    self.model.refresh()
                self.assertIsNone(self.model.status)

    def test_timeout_terminates_helper(self):
        with patch("power_model.subprocess.Popen") as popen:
            process=popen.return_value.__enter__.return_value
            process.communicate.side_effect=subprocess.TimeoutExpired("fixture",16)
            with self.assertRaisesRegex(PowerError,"не відповідає"):
                self.model.refresh()
            process.communicate.assert_called_once_with(timeout=16)
            process.kill.assert_called_once()
            self.assertIsNone(self.model.status)

    def test_stop_cancels_running_helper(self):
        entered=threading.Event()
        killed=threading.Event()

        def communicate(timeout):
            entered.set()
            killed.wait(2)
            return b"",None

        with patch("power_model.subprocess.Popen") as popen:
            process=popen.return_value.__enter__.return_value
            process.returncode=-9
            process.communicate.side_effect=communicate
            process.kill.side_effect=killed.set
            errors=[]
            def run():
                try:
                    self.model.refresh()
                except PowerError as exc:
                    errors.append(exc)
            worker=threading.Thread(target=run)
            worker.start()
            try:
                self.assertTrue(entered.wait(1))
                self.model.stop()
                self.assertTrue(killed.is_set())
            finally:
                worker.join(2)
            self.assertEqual(len(errors),1)
            with self.assertRaises(PowerError):
                self.model.refresh()
            popen.assert_called_once()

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
        if self.unavailable:raise BusError("offline",name=DBUS+".ServiceUnknown")
        if method in ("StartDiscovery","StopDiscovery"):
            self.objects[path][ADAPTER]["Discovering"]=method=="StartDiscovery"
        answer=self.answers.get(method,())
        if isinstance(answer,BusError):
            raise answer
        return answer
    def managed(self,name):
        if self.unavailable:raise BusError("offline")
        return self.objects
    def properties(self,name,path,iface):
        value=self.props[path,iface]
        if isinstance(value,BusError):
            raise value
        return value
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
    def test_discovery_ownership_clears_on_external_stop_or_failed_stop(self):
        bus=FakeBus()
        bus.objects={"/a":{ADAPTER:{"Powered":True,"Discovering":False}}}
        model=BluezModel(bus)
        self.assertTrue(model.scan(True)["discovering"])
        bus.objects["/a"][ADAPTER]["Discovering"]=False
        self.assertFalse(model.refresh()["discovering"])
        self.assertTrue(model.scan(True)["discovering"])
        with patch.object(bus,"call",side_effect=BusError("StopDiscovery failed")):
            with self.assertRaises(BusError):
                model.scan(False)
        self.assertFalse(model.discovery_owned)
        self.assertFalse(model.refresh()["discovering"])


class AgentTests(unittest.TestCase):
    def setUp(self):
        self.prompt=PairingPrompt()
        self.addCleanup(self.prompt.cancel)
        self.agent=PairingAgent(SimpleNamespace(GLib=SimpleNamespace(Variant=lambda *value:value)),
                                "/device",self.prompt)
        self.agent.owner=":1.42"

    def invoke(self,method,args=("/device",),sender=":1.42",path=PATH,iface=BLUEZ+".Agent1"):
        replies=[]
        invocation=SimpleNamespace(
            return_value=lambda value:replies.append(("value",value)),
            return_dbus_error=lambda name,message:replies.append(("error",name)))
        self.agent._method(None,sender,path,iface,method,SimpleNamespace(unpack=lambda:args),invocation)
        return replies

    def assert_rejected(self,replies):
        self.assertEqual(replies,[("error","org.bluez.Error.Rejected")])

    def test_reject_foreign_sender_device_path_interface_and_service(self):
        self.assert_rejected(self.invoke("RequestPinCode",sender=":1.50"))
        self.assert_rejected(self.invoke("RequestPinCode",args=("/other",)))
        self.assert_rejected(self.invoke("RequestPinCode",path="/other"))
        self.assert_rejected(self.invoke("RequestPinCode",iface="example.Foo"))
        self.assert_rejected(self.invoke("AuthorizeService",args=("/device","fixture-uuid")))
        self.assertFalse(self.prompt.snapshot())

    def test_cancel_or_release_while_waiting(self):
        for method in ("Cancel","Release"):
            with self.subTest(method=method):
                self.prompt=PairingPrompt()
                self.agent.prompt=self.prompt
                hook=[]
                self.prompt.attach_cancel(lambda:hook.append(True))
                pending=self.invoke("RequestConfirmation",("/device",123456))
                self.assertEqual(pending,[])
                token=self.prompt.snapshot()["token"]
                self.assert_rejected(self.invoke(method,(),sender=":1.50"))
                self.assertEqual(pending,[])
                self.assertEqual(self.invoke(method,()),[("value",None)])
                self.assert_rejected(pending)
                self.assertFalse(self.prompt.snapshot())
                self.assertEqual(hook,[True])
                self.prompt.respond(token,True)
                self.assert_rejected(pending)

    def test_pin_and_passkey_validation_and_malformed_request(self):
        cases=(("RequestPinCode","я"*8,("(s)",("я"*8,))),
               ("RequestPinCode","я"*9,None),("RequestPinCode","",None),
               ("RequestPasskey","000042",("(u)",(42,))),("RequestPasskey","１２",None),
               ("RequestPasskey","1234567",None))
        for method,value,expected in cases:
            with self.subTest(method=method,value=value):
                pending=self.invoke(method)
                token=self.prompt.snapshot()["token"]
                self.prompt.respond(token+1,True,"stale")
                self.assertEqual(pending,[])
                self.prompt.respond(token,True,value)
                if expected is None:
                    self.assert_rejected(pending)
                else:
                    self.assertEqual(pending,[("value",expected)])
                self.assertFalse(self.prompt.snapshot())
        self.assert_rejected(self.invoke("RequestConfirmation",("/device",)))
        pending=self.invoke("RequestAuthorization")
        self.prompt.respond(self.prompt.snapshot()["token"],False,"discarded")
        self.assert_rejected(pending)

    def test_timer_expiry_rejects_pending_invocation(self):
        with patch("bluez_agent.threading.Timer") as timer:
            pending=self.invoke("RequestPinCode")
            seconds,resolve=timer.call_args.args
            self.assertEqual(seconds,45)
            resolve(*timer.call_args.kwargs["args"])
            self.assert_rejected(pending)
            self.assertFalse(self.prompt.snapshot())


class AdapterTests(unittest.TestCase):
    def test_signal_filters_and_dispatch(self):
        adapter=GioAdapter()
        adapter.Gio=SimpleNamespace(DBusSignalFlags=SimpleNamespace(NONE=0))
        connection=MagicMock()
        seen=[]
        adapter._subscribe(connection,seen.append)
        handlers={(sender,iface,member,arg0):callback for sender,iface,member,_,arg0,_,callback
                  in (call.args for call in connection.signal_subscribe.call_args_list)}
        expected={(BLUEZ,PROPERTIES,"PropertiesChanged",None),
                  (BLUEZ,OBJECT_MANAGER,"InterfacesAdded",None),
                  (BLUEZ,OBJECT_MANAGER,"InterfacesRemoved",None),
                  (NM,PROPERTIES,"PropertiesChanged",None),(NM,NM,"StateChanged",None),
                  (NM,WIFI,"AccessPointAdded",None),(NM,WIFI,"AccessPointRemoved",None)}
        self.assertTrue(expected.issubset(handlers))
        handlers[BLUEZ,PROPERTIES,"PropertiesChanged",None](
            None,None,None,None,None,SimpleNamespace(unpack=lambda:(DEVICE,{"RSSI":-40},[])))
        self.assertEqual(seen,[])
        handlers[NM,PROPERTIES,"PropertiesChanged",None](
            None,None,None,None,None,SimpleNamespace(unpack=lambda:(AP,{},["Strength"])))
        handlers[BLUEZ,OBJECT_MANAGER,"InterfacesRemoved",None](None,None,None,None,None,None)
        self.assertEqual(seen,[NM,BLUEZ])

    def test_shared_cancellable_and_pairing_cancellation(self):
        adapter=GioAdapter()
        shared=MagicMock()
        adapter.cancellable=shared
        connection=MagicMock()
        connection.call_sync.return_value.unpack.return_value=("result",)
        adapter.Gio=SimpleNamespace(BusType=SimpleNamespace(SYSTEM=1),
            DBusCallFlags=SimpleNamespace(NO_AUTO_START=1),
            bus_get_sync=MagicMock(return_value=connection))
        self.assertEqual(adapter.call(NM,ROOT,NAME,"GetDevices"),("result",))
        adapter.Gio.bus_get_sync.assert_called_once_with(1,shared)
        self.assertIs(connection.call_sync.call_args.args[-1],shared)
        connection.is_closed.return_value=False
        pairing=MagicMock()
        def pair_call(*args):
            self.assertIs(args[-1],pairing)
            adapter.stop()
            shared.connect.call_args.args[0]()
            return SimpleNamespace(unpack=lambda:())
        connection.call_sync.side_effect=pair_call
        adapter.call(BLUEZ,"/device",DEVICE,"Pair",cancellable=pairing)
        shared.cancel.assert_called_once()
        pairing.cancel.assert_called_once()
        shared.disconnect.assert_called_once_with(shared.connect.return_value)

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
    def test_no_device_access_denied_and_failed_unrelated_probe(self):
        self.bus.answers["GetDevices"]=([],)
        self.assertEqual(self.model.refresh()["message"],NO_WIFI)
        self.bus.answers["GetDevices"]=(["/other","/w"],)
        self.bus.props["/other",DEV]=BusError("unplugged",name=DBUS+".UnknownObject")
        self.assertTrue(self.model.refresh()["available"])
        denied=BusError("denied",name=DBUS+".AccessDenied")
        self.bus.answers["RequestScan"]=denied
        with self.assertRaisesRegex(BusError,ACCESS_DENIED):
            self.model.scan()
        self.bus.props["/w",DEV]=denied
        self.assertEqual(self.model.refresh()["message"],ACCESS_DENIED)
        self.bus.answers["GetDevices"]=denied
        self.assertEqual(self.model.refresh()["message"],ACCESS_DENIED)

    def test_strongest_duplicate_and_connected_hidden_ssid(self):
        self.bus.answers["GetAllAccessPoints"]=(["/ap","/open","/better","/hidden"],)
        self.bus.props["/better",AP]={"Ssid":[115],"Strength":97,"Flags":0}
        self.bus.props["/hidden",AP]={"Ssid":[],"Strength":38,"Flags":1}
        result=self.model.refresh()
        self.assertEqual([(r["id"],r["connected"]) for r in result["networks"]],
                         [("/better",True),("/ap",False),("/hidden",False)])
        self.assertEqual(result["networks"][0]["strength"],97)
        self.bus.props["/w",WIFI]["ActiveAccessPoint"]="/hidden"
        result=self.model.refresh()
        self.assertEqual(result["current"],"Прихована мережа")
        self.assertFalse(result["networks"][0]["connectable"])
        self.assertTrue(result["networks"][0]["connected"])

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
