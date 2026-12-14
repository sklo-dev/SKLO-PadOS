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
        for i,profile in enumerate(self.profiles.values(),1):
            profile["connection"]["uuid"]=f"00000000-0000-4000-8000-{i:012d}"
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
        if method in ("ActivateConnection","Delete"):return ()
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
    def test_054_profiles_grouped_by_raw_ssid_and_actual_frequency(self):
        self.bus.profiles["/saved"]["connection"].update(id="Network 5 GHz",autoconnect=True,**{"autoconnect-priority":20})
        self.bus.profiles["/saved"]["802-11-wireless"]["band"]="a"
        self.bus.profiles["/other"]["connection"].update(id="Network",**{"autoconnect-priority":0})
        result=self.model.refresh()
        g=next(g for g in result["savedGroups"] if g["label"]=="same")
        self.assertEqual(g["profileIds"],["/saved","/other"])
        self.assertEqual(g["detail"],"2 профілі: 5 ГГц (основний), будь-який діапазон (запасний)")
        self.assertEqual(result["currentFrequency"],"5 ГГц · 5180 МГц")
        profiles={p["id"]:p for p in result["saved"]}
        self.assertEqual(profiles["/saved"]["apId"],"/ap")
        self.assertEqual(profiles["/other"]["apId"],"/better")
        self.assertTrue(g["connected"])
        self.assertEqual(result["networks"][0]["profileGroupId"],g["id"])
        self.assertNotIn("fixture-secret",json.dumps(result))
        self.assertFalse(any(c[1] in ("GetSecrets","Update2","Update","Save") for c in self.bus.calls))

    def test_054_distinct_raw_ssids_and_no_invented_primary(self):
        from nm_model import group_profiles, frequency_label
        profiles=[dict(id="/a",label="same",band="a",priority=0,autoconnect=True,connected=False),
                  dict(id="/b",label="same",band="",priority=0,autoconnect=True,connected=False),
                  dict(id="/c",label="same",band="bg",priority=0,autoconnect=True,connected=False)]
        groups=group_profiles(profiles,{"/a":b"a","/b":b"a","/c":b"b"})
        self.assertEqual(len(groups),2)
        self.assertNotIn("основний",groups[0]["detail"])
        self.assertEqual(frequency_label(2447),"2,4 ГГц · 2447 МГц")
        self.assertEqual(frequency_label(None),"")

    def test_exact_saved_profile_connect(self):
        self.model.refresh()
        self.model.connect_saved("/other",self.model.uuids["/other"],"/better")
        self.assertIn((ROOT,"ActivateConnection",("/other","/w","/better")),self.bus.calls)
        before=sum(c[1]=="ActivateConnection" for c in self.bus.calls)
        for profile,ap in (("/offline","/ap"),("/saved","/open"),("/missing","/ap"),("/saved","/missing")):
            with self.assertRaises(BusError):self.model.connect_saved(profile,self.model.uuids.get(profile,""),ap)
        self.assertEqual(sum(c[1]=="ActivateConnection" for c in self.bus.calls),before)
    def test_061b1_reused_path_is_not_deleted_or_activated(self):
        self.model.refresh()
        old=self.model.uuids["/other"]
        cfg=self.bus.profiles["/other"]["connection"]
        cfg["uuid"]="ffffffff-ffff-4fff-8fff-ffffffffffff"
        for action,args in ((self.model.forget,("/other",old)),
                            (self.model.connect_saved,("/other",old,"/better"))):
            with self.assertRaisesRegex(BusError,"не підтверджено"):action(*args)
        self.assertFalse(any(c[1] in ("Delete","ActivateConnection") for c in self.bus.calls))
        self.model.forget("/other",cfg["uuid"])
        self.assertIn(("/other","Delete",()),self.bus.calls)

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
