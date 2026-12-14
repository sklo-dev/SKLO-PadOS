# SPDX-License-Identifier: GPL-2.0-or-later
"""Offline settings contracts, without a system bus, radio or power service."""
from contextlib import contextmanager,redirect_stdout,redirect_stderr
import importlib.util
import io,json,os,stat,subprocess
from pathlib import Path
from queue import Queue
import tempfile
import threading
import unittest
import sys
from unittest.mock import MagicMock,patch
from types import SimpleNamespace
from rfkill_model import RfkillModel,EVENT,MAX_STATE_BYTES,RadioError
from power_model import PowerModel,PowerError,MODES,action_allowed,FULL_REBOOT_WARNING
from dbus_adapter import GioAdapter,BusError,BusTimeout,BLUEZ,NM,DBUS,PROPERTIES,OBJECT_MANAGER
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

    def assert_rejects_state(self):
        for operation in (self.model.snapshot,lambda:self.model.airplane(True),
                          lambda:self.model.airplane(False)):
            with self.assertRaisesRegex(RadioError,"Збережений стан авіарежиму"):
                operation()
        self.assertEqual(self.writes,[])

    def test_rejects_airplane_file_and_directory_symlinks(self):
        self.state_path.parent.mkdir(mode=0o700)
        target=self.root/"valid.json"
        target.write_bytes(b"[]")
        target.chmod(0o600)
        self.state_path.symlink_to(target)
        self.assert_rejects_state()
        self.assertTrue(self.state_path.is_symlink())
        self.state_path.unlink()
        real_directory=self.root/"real-state"
        self.state_path.parent.rename(real_directory)
        target.rename(real_directory/self.state_path.name)
        self.state_path.parent.symlink_to(real_directory,target_is_directory=True)
        self.assert_rejects_state()
        self.assertEqual((real_directory/self.state_path.name).read_bytes(),b"[]")

    def test_rejects_unsafe_airplane_permissions(self):
        self.state_path.parent.mkdir(mode=0o700)
        self.state_path.write_bytes(b"[]")
        self.state_path.chmod(0o644)
        self.assert_rejects_state()
        self.state_path.chmod(0o600)
        self.state_path.parent.chmod(0o755)
        self.assert_rejects_state()

    def test_rejects_corrupt_or_overlong_airplane_json(self):
        self.state_path.parent.mkdir(mode=0o700)
        for payload in (b"[",b"[]".ljust(MAX_STATE_BYTES+1)):
            with self.subTest(size=len(payload)):
                self.state_path.write_bytes(payload)
                self.state_path.chmod(0o600)
                self.assert_rejects_state()
                self.assertEqual(self.state_path.read_bytes(),payload)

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
            "if sys.argv[1:]==['status']: print(json.dumps(dict(mode='default',kernel='6.12.118-sklocp1',volume=11,kernels=[dict(id='cp1',label='SKLO CP1'),dict(id='debian',label='Debian')])))\n"
            "else: print('OK')\n")
        script.chmod(0o700)
        self.env=patch.dict(os.environ,PATH=str(self.root)+os.pathsep+os.environ.get("PATH",""))
        self.env.start();self.addCleanup(self.env.stop)
        self.model=PowerModel("sklo-power")
    def calls(self):
        return [json.loads(v) for v in self.log.read_text().splitlines()] if self.log.exists() else []
    def test_optional_volume_does_not_invalidate_power_status(self):
        baseline=self.model.refresh()
        self.assertEqual(baseline.pop("volume"),11)
        for extra in ({},{"volume":None},{"volume":-1},{"volume":17},
                      {"volume":True},{"volume":1.5},{"volume":"11"}):
            with self.subTest(extra=extra),patch.object(self.model,"_call",
                    return_value=json.dumps({**baseline,**extra}).encode()):
                self.assertEqual(self.model.refresh(),baseline)
                self.assertIsNotNone(self.model.prepare("kernel","cp1"))

    def test_set_volume_validates_and_reaches_cli(self):
        for level in (0,8,16):
            self.model.set_volume(level)
        for level in (-1,17,True,1.5,"8"):
            with self.subTest(level=level),self.assertRaises(PowerError):
                self.model.set_volume(level)
        self.assertEqual(self.calls(),[["volume","0"],["volume","8"],["volume","16"]])
        with patch.object(self.model,"_call",return_value=b"unexpected") as call:
            with self.assertRaises(PowerError):
                self.model.set_volume(5)
        call.assert_called_once_with("volume","5")

    def test_power_actions_are_page_scoped(self):
        for page in ("root","power","shutdown","advanced","other"):
            for action in ("poweroff","reboot","reboot-full","firmware","kernel","arbitrary"):
                expected=((page=="shutdown" and action in ("poweroff","reboot")) or
                          (page=="advanced" and action in ("reboot-full","firmware","kernel")))
                self.assertEqual(action_allowed(page,action),expected)

    def test_confirmation_all_actions_and_kernel_labels(self):
        s=self.model.refresh()
        self.assertEqual([x["id"] for x in s["kernels"]],["cp1","debian"])
        for action,ident,argv in (("poweroff","",["power","poweroff"]),("reboot","",["power","reboot"]),
               ("reboot-full","",["power","reboot-full"]),("firmware","",["power","firmware"]),("kernel","cp1",["reboot-kernel","cp1"]),
               ("kernel","debian",["reboot-kernel","debian"])):
            before=self.calls()
            self.assertFalse(self.model.confirm(True))
            title=self.model.prepare(action,ident)
            self.assertIn("?",title)
            self.assertEqual(FULL_REBOOT_WARNING in title,action in ("reboot-full","firmware","kernel"))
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
        if self.unavailable:
            raise BusError("offline",name="org.freedesktop.DBus.Error.ServiceUnknown")
        if method in ("StartDiscovery","StopDiscovery"):
            self.objects[path][ADAPTER]["Discovering"]=method=="StartDiscovery"
        answer=self.answers.get(method,())
        if isinstance(answer,BusError):
            raise answer
        return answer
    def managed(self,name):
        if self.unavailable:
            raise BusError("offline",name="org.freedesktop.DBus.Error.NameHasNoOwner")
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
    def test_cancel_during_refresh_skips_pairing_agent(self):
        bus = FakeBus()
        bus.objects = {"/a": {ADAPTER: {"Powered": True}}, "/d": {DEVICE: {"Adapter": "/a"}}}
        prompt = PairingPrompt()

        def managed(_name):
            prompt.cancel()
            return bus.objects

        with patch.object(bus, "managed", side_effect=managed) as refresh:
            with patch.object(bus, "pairing", wraps=bus.pairing) as pairing:
                snapshot = BluezModel(bus).action("pair", "/d", prompt)
        refresh.assert_called_once_with(BLUEZ)
        pairing.assert_not_called()
        self.assertEqual(bus.calls, [])
        self.assertEqual([device["id"] for device in snapshot["devices"]], ["/d"])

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

    def test_service_disappearance_clears_adapter_and_discovery_ownership(self):
        bus=FakeBus()
        bus.objects={"/a":{ADAPTER:{"Powered":True,"Discovering":False}}}
        model=BluezModel(bus)
        self.assertTrue(model.scan(True)["discovering"])
        bus.unavailable=True
        with self.assertRaises(BusError):
            model.refresh()
        self.assertIsNone(model.adapter)
        self.assertFalse(model.discovery_owned)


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

    def test_display_pin_and_passkey_reply_immediately_and_update_prompt(self):
        for method,args,code in (("DisplayPinCode",("/device","0042"),"0042"),
                                 ("DisplayPasskey",("/device",42,0),"000042"),
                                 ("DisplayPasskey",("/device",42,2),"000042")):
            with self.subTest(method=method,args=args):
                self.assertEqual(self.invoke(method,args),[("value",None)])
                prompt=self.prompt.snapshot()
                self.assertEqual(prompt["kind"],"display")
                self.assertEqual(prompt["message"],"Введіть на пристрої код: "+code)
        self.assertEqual(self.invoke("Cancel",()),[("value",None)])
        self.assertFalse(self.prompt.snapshot())


class AdapterTests(unittest.TestCase):
    @staticmethod
    def properties_signal(interface, changed, invalidated):
        body = (
            SimpleNamespace(get_string=lambda: interface),
            SimpleNamespace(lookup_value=lambda key, _: changed.get(key)),
            SimpleNamespace(get_strv=lambda: invalidated),
        )
        return SimpleNamespace(get_child_value=body.__getitem__)

    def test_cold_gi_load_releases_watch_lock_and_respects_shutdown(self):
        adapter = GioAdapter()
        cancel_factory = MagicMock()
        lock_held = []

        def require_version(_name, _version):
            lock_held.append(adapter._lock.locked())
            if not lock_held[-1]:
                adapter.stop()

        modules = {
            "gi": SimpleNamespace(require_version=require_version),
            "gi.repository": SimpleNamespace(
                Gio=SimpleNamespace(Cancellable=cancel_factory), GLib=object()),
        }
        with patch.dict(sys.modules, modules):
            with self.assertRaisesRegex(BusError, "Роботу з системною шиною завершено"):
                adapter._load()
        self.assertEqual(lock_held, [False])
        self.assertIsNone(adapter.cancellable)

    def test_dbus_error_names(self):
        for suffix,absent,denied in (("ServiceUnknown",True,False),
                                     ("NameHasNoOwner",True,False),
                                     ("AccessDenied",False,True),
                                     ("UnknownObject",False,False)):
            with self.subTest(suffix=suffix):
                error=BusError("fixture",name="org.freedesktop.DBus.Error."+suffix)
                self.assertEqual((error.absent,error.denied),(absent,denied))

    @unittest.skipUnless(importlib.util.find_spec("gi"),"Потрібний PyGObject (gi)")
    def test_glib_remote_error_is_converted_to_bus_error(self):
        adapter=GioAdapter()
        adapter._load()
        adapter.connection=MagicMock()
        adapter.connection.is_closed.return_value=False
        for suffix in ("ServiceUnknown","NameHasNoOwner","AccessDenied","UnknownObject"):
            with self.subTest(suffix=suffix):
                name="org.freedesktop.DBus.Error."+suffix
                remote=adapter.Gio.DBusError.new_for_dbus_error(name,"fixture")
                self.assertIsInstance(remote,adapter.GLib.Error)
                adapter.connection.call_sync.side_effect=remote
                with self.assertRaises(BusError) as caught:
                    adapter.call(NM,ROOT,NAME,"GetDevices")
                self.assertEqual(caught.exception.name,name)
                self.assertNotIsInstance(caught.exception, BusTimeout)
        for error in (
            adapter.GLib.Error.new_literal(adapter.Gio.io_error_quark(), "fixture", adapter.Gio.IOErrorEnum.TIMED_OUT),
            adapter.Gio.DBusError.new_for_dbus_error(DBUS + ".Error.NoReply", "fixture"),
        ):
            adapter.connection.call_sync.side_effect = error
            with self.assertRaises(BusTimeout):
                adapter.call(NM, ROOT, NAME, "GetDevices")

    def test_expired_deadline_avoids_bus_call(self):
        adapter = GioAdapter()
        adapter.connection = MagicMock()
        adapter.connection.is_closed.return_value = False
        adapter.begin(0)
        with self.assertRaises(BusTimeout):
            adapter.call(NM, ROOT, NAME, "GetDevices")
        adapter.connection.call_sync.assert_not_called()

    def test_signal_filters_and_dispatch(self):
        adapter=GioAdapter()
        adapter.Gio=SimpleNamespace(DBusSignalFlags=SimpleNamespace(NONE=0))
        connection=MagicMock()
        seen=[]
        adapter._subscribe(connection,seen.append,[],lambda:True)
        handlers={(sender,iface,member,arg0):callback for sender,iface,member,_,arg0,_,callback
                  in (call.args for call in connection.signal_subscribe.call_args_list)}
        expected={(DBUS,DBUS,"NameOwnerChanged",BLUEZ),(DBUS,DBUS,"NameOwnerChanged",NM),
                  (BLUEZ,PROPERTIES,"PropertiesChanged",None),
                  (BLUEZ,OBJECT_MANAGER,"InterfacesAdded",None),
                  (BLUEZ,OBJECT_MANAGER,"InterfacesRemoved",None),
                  (NM,NM,"StateChanged",None),
                  (NM,DEV,"StateChanged",None),
                  (NM,WIFI,"AccessPointAdded",None),(NM,WIFI,"AccessPointRemoved",None),
                  (NM,SETTINGS,"NewConnection",None),(NM,SETTINGS,"ConnectionRemoved",None)}
        expected.update((NM,PROPERTIES,"PropertiesChanged",iface) for iface in (NM,DEV,WIFI,AP,IP4))
        self.assertEqual(expected,handlers.keys())
        handlers[BLUEZ,PROPERTIES,"PropertiesChanged",None](
            None,None,None,None,None,self.properties_signal(DEVICE,{"RSSI":-40},[]))
        self.assertEqual(seen,[])
        handlers[NM,PROPERTIES,"PropertiesChanged",AP](
            None,None,None,None,None,self.properties_signal(AP,{},["Strength"]))
        handlers[BLUEZ,OBJECT_MANAGER,"InterfacesRemoved",None](None,None,None,None,None,None)
        for member in ("NewConnection","ConnectionRemoved"):
            handlers[NM,SETTINGS,member,None](None,None,None,None,None,None)
        self.assertEqual(seen,[NM,BLUEZ,NM,NM])

    def test_status_signal_filters(self):
        from status_details import WIFI_BAND_PROPERTIES

        bluez = GioAdapter(services=(BLUEZ,))
        wifi = GioAdapter(services=(NM,), watched_properties=WIFI_BAND_PROPERTIES,
                          watch_nm_settings=False, access_point_paths=())
        wifi.watch_access_points(("/ap/active", "/ap/matching"))
        for adapter, service, properties in (
            (bluez, BLUEZ, [(DEVICE, 'RSSI', False), (BLUEZ+'.Battery1', 'Percentage', True)]),
            (wifi, NM, [(AP, 'Strength', False), (AP, 'Frequency', True),
                        (WIFI, 'ActiveAccessPoint', True), (WIFI, 'LastScan', True),
                        (WIFI, 'Bitrate', False)]),
        ):
            adapter.Gio = SimpleNamespace(DBusSignalFlags=SimpleNamespace(NONE=0))
            connection = MagicMock()
            seen = []
            adapter._subscribe(connection, seen.append, [], lambda: True)
            handlers = {(iface, member, path, arg0): callback for _, iface, member, path, arg0, _, callback
                        in (call.args for call in connection.signal_subscribe.call_args_list)}
            if service == NM:
                self.assertEqual({(path, arg0) for iface, _, path, arg0 in handlers if iface == PROPERTIES},
                                 {(None, WIFI), ("/ap/active", AP), ("/ap/matching", AP)})
                self.assertNotIn(SETTINGS, {iface for iface, _, _, _ in handlers})
            for iface, key, watched in properties:
                path = "/ap/active" if iface == AP else None
                arg0 = iface if service == NM else None
                for changed, invalidated in (({key: 1}, []), ({}, [key])):
                    handlers[PROPERTIES, "PropertiesChanged", path, arg0](
                        None, None, None, None, None, self.properties_signal(iface, changed, invalidated))
                    self.assertEqual(seen, [service] if watched else [], key)
                    seen.clear()
            signals = ((OBJECT_MANAGER, "InterfacesAdded"), (OBJECT_MANAGER, "InterfacesRemoved")) if service == BLUEZ else (
                (WIFI, "AccessPointAdded"), (WIFI, "AccessPointRemoved"), (DEV, "StateChanged"),
                (NM, "DeviceAdded"), (NM, "DeviceRemoved"))
            for iface, member in signals:
                handlers[iface, member, None, None](None, None, None, None, None, None)
            self.assertEqual(seen, [service]*len(signals))

    def watch_backend(self,**kwargs):
        adapter=GioAdapter(**kwargs)
        adapter.cancellable=MagicMock()
        connection=MagicMock()
        adapter.Gio=MagicMock()
        adapter.Gio.bus_get_sync.return_value=connection
        adapter.GLib=MagicMock()
        cancellable=adapter.Gio.Cancellable.new.return_value
        cancelled=threading.Event()
        dispatch=Queue()
        source=cancellable.source_new.return_value
        loop=adapter.GLib.MainLoop.new.return_value

        def cancel():
            cancelled.set()
            if source.attach.called:
                dispatch.put(source.set_callback.call_args.args[0])

        cancellable.cancel.side_effect=cancel
        cancellable.is_cancelled.side_effect=cancelled.is_set
        self.addCleanup(adapter.stop)
        return adapter,connection,cancellable,cancelled,dispatch,loop

    def test_failed_subscription_unsubscribes_partial_list(self):
        adapter,connection,cancellable,_,_,loop=self.watch_backend()
        connection.signal_subscribe.side_effect=[11,12,RuntimeError("fixture failure")]
        callback=MagicMock()
        adapter._watch_signals(connection,callback,cancellable,0)
        self.assertEqual([call.args for call in connection.signal_unsubscribe.call_args_list],
                         [(11,),(12,)])
        callback.assert_not_called()
        loop.run.assert_not_called()
        cancellable.source_new.return_value.destroy.assert_called_once()
        adapter.GLib.MainContext.new.return_value.pop_thread_default.assert_called_once()

    def test_scoped_ap_rules_replace_old_rules_and_notify_once(self):
        from status_details import WIFI_BAND_PROPERTIES

        adapter, connection, first, _, dispatch, loop = self.watch_backend(
            services=(NM,), watched_properties=WIFI_BAND_PROPERTIES,
            watch_nm_settings=False, access_point_paths=())
        second = MagicMock()
        second.is_cancelled.return_value = False
        second.cancel.side_effect = lambda: dispatch.put(second.source_new.return_value.set_callback.call_args.args[0])
        adapter.Gio.Cancellable.new.side_effect = [first, second]
        running = Queue()
        connection.signal_subscribe.side_effect = range(1, 25)

        def run():
            running.put(threading.current_thread())
            dispatch.get(timeout=3)()

        loop.run.side_effect = run
        callback = MagicMock()
        adapter.watch(callback)
        old_watcher = running.get(timeout=2)
        old_rules = connection.signal_subscribe.call_count
        self.assertNotIn(AP, [call.args[4] for call in connection.signal_subscribe.call_args_list])
        adapter.watch_access_points(("/ap/active", "/ap/matching"))
        self.assertIsNot(old_watcher, running.get(timeout=2))
        old_watcher.join(1)
        self.assertFalse(old_watcher.is_alive())
        self.assertEqual(connection.signal_unsubscribe.call_count, old_rules)
        new_paths = [call.args[3] for call in connection.signal_subscribe.call_args_list if call.args[4] == AP]
        self.assertEqual(new_paths, ["/ap/active", "/ap/matching"])
        self.assertEqual(callback.call_count, 2)
        adapter.watch_access_points(("/ap/matching", "/ap/active"))
        second.cancel.assert_not_called()

    def test_bluez_only_watch_recovers_from_subscription_failure(self):
        adapter,connection,_,_,dispatch,loop=self.watch_backend(services=(BLUEZ,))
        subscribing=threading.Event()
        fail=threading.Event()
        ready=threading.Event()

        def broken(*args):
            subscribing.set()
            fail.wait(2)
            raise RuntimeError("fixture failure")

        def run():
            ready.set()
            dispatch.get(timeout=2)()

        connection.signal_subscribe.side_effect=broken
        loop.run.side_effect=run
        callback=MagicMock()
        adapter.watch(callback)
        try:
            self.assertTrue(subscribing.wait(1))
            watcher=adapter._watcher
        finally:
            fail.set()
        watcher.join(1)
        self.assertFalse(watcher.is_alive())
        callback.assert_not_called()
        connection.signal_subscribe.reset_mock(side_effect=True)
        connection.signal_subscribe.side_effect=range(1,5)
        adapter.watch(callback)
        self.assertTrue(ready.wait(1))
        watch_calls=connection.signal_subscribe.call_args_list
        self.assertEqual(len(watch_calls),4)
        self.assertEqual(watch_calls[0].args[4],BLUEZ)
        self.assertTrue(all(call.args[0]==BLUEZ for call in watch_calls[1:]))
        callback.assert_called_once_with(BLUEZ)
        watch_calls[-1].args[-1](None,None,None,None,None,None)
        self.assertEqual(callback.call_count,2)

    def test_stop_during_bus_connect_skips_subscription_and_joins(self):
        adapter,connection,cancellable,cancelled,_,_=self.watch_backend()
        connecting=threading.Event()

        def connect(_kind,token):
            connecting.set()
            cancelled.wait(2)
            return connection

        adapter.Gio.bus_get_sync.side_effect=connect
        callback=MagicMock()
        adapter.watch(callback)
        self.assertTrue(connecting.wait(1))
        watcher=adapter._watcher
        adapter.stop()
        self.assertIs(adapter.Gio.bus_get_sync.call_args.args[-1],cancellable)
        self.assertFalse(watcher.is_alive())
        adapter.cancellable.cancel.assert_called_once()
        connection.signal_subscribe.assert_not_called()
        callback.assert_not_called()

    def test_watch_is_idempotent_and_can_restart_after_unwatch(self):
        adapter,connection,cancellable,cancelled,dispatch,loop=self.watch_backend()
        entered=threading.Event()

        def run():
            entered.set()
            dispatch.get(timeout=2)()

        loop.run.side_effect=run
        subscription_count = 11 + len(adapter.watched_properties[NM])
        connection.signal_subscribe.side_effect=range(1,2*subscription_count+1)
        callback=MagicMock(side_effect=RuntimeError("Signal source has been deleted"))
        for generation in (1,2):
            with self.subTest(generation=generation):
                adapter.watch(callback)
                self.assertTrue(entered.wait(1))
                watcher=adapter._watcher
                adapter.watch(callback)
                self.assertEqual(connection.signal_subscribe.call_count,generation*subscription_count)
                handler=connection.signal_subscribe.call_args.args[-1]
                handler(None,None,None,None,None,None)
                self.assertEqual(callback.call_count,3)
                with patch.object(watcher,"join",wraps=watcher.join) as join:
                    adapter.unwatch()
                    join.assert_not_called()
                watcher.join(1)
                self.assertFalse(watcher.is_alive())
                handler(None,None,None,None,None,None)
                self.assertEqual(callback.call_count,3)
                self.assertEqual([call.args[0] for call in connection.signal_unsubscribe.call_args_list],
                                 list(range(1,generation*subscription_count+1)))
                entered.clear()
                cancelled.clear()
                cancellable.source_new.return_value.reset_mock()
                callback.reset_mock()
        adapter.cancellable.cancel.assert_not_called()
        self.assertEqual(loop.quit.call_count,2)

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
                         ListConnections=(["/saved"],),GetSettings=({"connection":{"type":"802-11-wireless","uuid":"12345678-1234-4abc-8def-123456789abc"},"802-11-wireless":{"ssid":[115]}},))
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
        self.model.forget("/saved","12345678-1234-4abc-8def-123456789abc")
        self.model.scan()
        self.assertTrue(any(c[3]=="Delete" for c in self.bus.calls))
        self.assertTrue(any(c[3]=="RequestScan" for c in self.bus.calls))
    def test_061_autoconnect_exact_uuid_and_failure(self):
        uuid="12345678-1234-4abc-8def-123456789abc"
        cfg=self.bus.answers["GetSettings"][0]["connection"]
        cfg.update(uuid=uuid,autoconnect=True)
        self.model.refresh()
        def run(argv,**kwargs):
            self.assertEqual(argv,["nmcli","--wait","5","connection","modify","uuid",uuid,
                                   "connection.autoconnect","no"])
            self.assertEqual(kwargs["timeout"],7)
            self.assertFalse(kwargs.get("shell",False))
            cfg["autoconnect"]=False
            return subprocess.CompletedProcess(argv,0,stderr="")
        with patch("nm_model.subprocess.run",side_effect=run):
            self.assertFalse(self.model.set_autoconnect("/saved",uuid,False)["saved"][0]["autoconnect"])
        for failure,expected in ((subprocess.TimeoutExpired("nmcli",7),"час очікування"),
            (OSError("private detail"),"nmcli недоступний")):
            with patch("nm_model.subprocess.run",side_effect=failure):
                with self.assertRaisesRegex(BusError,expected):self.model.set_autoconnect("/saved",uuid,True)
        with patch("nm_model.subprocess.run",return_value=subprocess.CompletedProcess([],1,stderr="Permission denied: secret fixture")):
            with self.assertRaisesRegex(BusError,ACCESS_DENIED) as error:self.model.set_autoconnect("/saved",uuid,True)
            self.assertNotIn("secret",str(error.exception))
        cfg["uuid"]="22345678-1234-4abc-8def-123456789abc"
        with patch("nm_model.subprocess.run") as run:
            with self.assertRaises(BusError):self.model.set_autoconnect("/saved",uuid,True)
            run.assert_not_called()
        self.assertFalse(any(c[3] in ("GetSecrets","Update","Update2") for c in self.bus.calls))

    def test_061_autoconnect_real_fixture_process(self):
        uuid="12345678-1234-4abc-8def-123456789abc"
        cfg=self.bus.answers["GetSettings"][0]["connection"];cfg.update(uuid=uuid,autoconnect=True)
        self.model.refresh()
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);tool=root/"nmcli";log=root/"args"
            tool.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$TEST_ARGS\"\nexit 0\n")
            tool.chmod(0o700)
            original=self.model.refresh
            def refreshed():
                cfg["autoconnect"]=False
                return original()
            with patch.dict(os.environ,{"PATH":str(root)+":"+os.environ["PATH"],"TEST_ARGS":str(log)}),patch.object(self.model,"refresh",side_effect=refreshed):
                self.model.set_autoconnect("/saved",uuid,False)
            self.assertEqual(log.read_text().splitlines(),["--wait","5","connection","modify","uuid",uuid,"connection.autoconnect","no"])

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
        self.bus.props["/other",DEV]=BusError("unplugged",name="org.freedesktop.DBus.Error.UnknownObject")
        self.assertTrue(self.model.refresh()["available"])
        denied=BusError("denied",name="org.freedesktop.DBus.Error.AccessDenied")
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
