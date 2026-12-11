# SPDX-License-Identifier: GPL-2.0-or-later
"""042: NM snapshots and exact profile identity, no real D-Bus."""
import json
import socket
import struct
import unittest
from nm_model import NmModel,NAME,ROOT,DEV,WIFI,AP,IP4
from dbus_adapter import BusError

class Bus:
    def __init__(self):
        self.calls=[]
        self.profiles={"/saved":self.profile(b"same",False),"/other":self.profile(b"same",True),
                       "/offline":self.profile(b"offline",True)}
        self.props={
            ("/w",DEV):dict(DeviceType=2,Ip4Config="/ip",ActiveConnection="/active"),
            ("/w",WIFI):dict(ActiveAccessPoint="/ap",HwAddress="02:00:00:00:00:01"),
            ("/ap",AP):dict(Ssid=list(b"same"),Strength=63,Frequency=5180,Flags=1,RsnFlags=0x500,HwAddress="02:00:00:00:00:02"),
            ("/better",AP):dict(Ssid=list(b"same"),Strength=99,Frequency=2412,Flags=1,RsnFlags=0x100),
            ("/open",AP):dict(Ssid=list(b"open"),Strength=44,Frequency=2437,Flags=0),
            ("/active",NAME+".Connection.Active"):dict(Connection="/saved"),
            ("/ip",IP4):dict(AddressData=[{"address":"192.0.2.10"}],Gateway="192.0.2.1",NameserverData=[{"address":"192.0.2.53"}])}
    @staticmethod
    def profile(raw,auto):
        return {"connection":{"type":"802-11-wireless","autoconnect":auto},
                "802-11-wireless":{"ssid":list(raw)},
                "802-11-wireless-security":{"key-mgmt":"wpa-psk","psk":"fixture-secret-not-for-display"}}
    def begin(self,seconds):pass
    def call(self,name,path,iface,method,signature="",args=(),**kwargs):
        self.calls.append((path,method,args))
        if method=="GetDevices":return (["/w"],)
        if method=="GetAllAccessPoints":return (["/ap","/better","/open"],)
        if method=="ListConnections":return (list(self.profiles),)
        if method=="GetSettings":return (self.profiles[path],)
        if method=="ActivateConnection":return ()
        raise AssertionError(method)
    def properties(self,name,path,iface):
        return self.props.get((path,iface),{})

class WifiDetailTests(unittest.TestCase):
    def setUp(self):
        self.bus=Bus();self.model=NmModel(self.bus)
    def test_active_ap_not_strongest_and_profile_match(self):
        result=self.model.refresh()
        row=result["networks"][0]
        self.assertEqual(row["id"],"/better") # existing list dedup contract
        self.assertEqual((row["strength"],row["activeStrength"],row["frequency"]),(99,63,5180))
        self.assertEqual(row["savedId"],"/saved")
        self.assertEqual(row["protection"],"WPA2/WPA3")
        self.assertEqual((row["ip"],row["gateway"],row["dns"]),("192.0.2.10","192.0.2.1","192.0.2.53"))
        self.assertEqual(row["mac"],"02:00:00:00:00:01")
        self.assertEqual(row["bssid"],"02:00:00:00:00:02")
        saved={p["id"]:p for p in result["saved"]}
        self.assertTrue(saved["/saved"]["connected"])
        self.assertFalse(saved["/saved"]["autoconnect"])
        self.assertFalse(saved["/other"]["connected"])
        self.assertNotIn("ip",saved["/other"])
        self.assertNotIn("frequency",saved["/offline"])
        self.assertNotIn("fixture-secret",json.dumps(result))
        self.assertNotIn("GetSecrets",[c[1] for c in self.bus.calls])
    def test_exact_saved_profile_connect(self):
        self.model.refresh()
        self.model.connect_saved("/other","/better")
        self.assertIn((ROOT,"ActivateConnection",("/other","/w","/better")),self.bus.calls)
        before=len(self.bus.calls)
        for profile,ap in (("/offline","/ap"),("/saved","/open"),("/missing","/ap"),("/saved","/missing")):
            with self.assertRaises(BusError):self.model.connect_saved(profile,ap)
        self.assertEqual(len(self.bus.calls),before)
    def test_ambiguous_ssid_no_arbitrary_forget_id(self):
        self.bus.props["/w",DEV].pop("ActiveConnection")
        result=self.model.refresh()
        row=result["networks"][0]
        self.assertNotIn("savedId",row)
        self.assertFalse(any(p["connected"] for p in result["saved"]))
    def test_missing_and_legacy_dns(self):
        self.bus.props["/ip",IP4].pop("NameserverData")
        self.bus.props["/ip",IP4]["Nameservers"]=[struct.unpack("=I",socket.inet_aton("192.0.2.53"))[0]]
        self.assertEqual(self.model.refresh()["networks"][0]["dns"],"192.0.2.53")
        self.bus.props["/ip",IP4]={}
        row=self.model.refresh()["networks"][0]
        self.assertEqual((row["ip"],row["gateway"],row["dns"]),("","",""))
        open_row=next(r for r in self.model.refresh()["networks"] if r["id"]=="/open")
        self.assertEqual(open_row["protection"],"Відкрита")
        self.assertNotIn("ip",open_row)
if __name__=="__main__":unittest.main()
