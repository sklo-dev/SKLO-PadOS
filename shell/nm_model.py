# SPDX-License-Identifier: GPL-2.0-or-later
"""NetworkManager through Gio only; no command-line or shell-stored secrets."""
from pathlib import Path
import ctypes
import fcntl
import socket
import struct
from dbus_adapter import BusError

NAME="org.freedesktop.NetworkManager"
ROOT="/org/freedesktop/NetworkManager"
DEV=NAME+".Device"
WIFI=DEV+".Wireless"
AP=NAME+".AccessPoint"
SETTINGS=NAME+".Settings"
CONNECTION=SETTINGS+".Connection"
IP4=NAME+".IP4Config"
PSK=0x100
SAE=0x400
MAX_ROWS=48
FALLBACK="Мережами керує система; керування з’явиться після встановлення NetworkManager"


def ssid_label(value):
    return "".join(c if c.isprintable() else "�" for c in bytes(value).decode("utf-8","replace")) or "Прихована мережа"


def fallback_network(root=Path("/"), live=False):
    """Read interface and connection state; optional Linux read-only WEXT ioctl.
    No packet is sent, and no external iw/nmcli process is launched.
    """
    for p in sorted((Path(root)/"sys/class/net").glob("*")):
        try:
            if not (p/"wireless").is_dir() or (p/"operstate").read_text().strip()!="up":
                continue
        except OSError:
            continue
        result=dict(current=p.name+" (SSID невідомий)",ip="")
        if not live:
            return result
        try:
            with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
                name=p.name.encode()[:15]
                # struct iwreq: ifname[16], union[16], struct iw_point.
                data=ctypes.create_string_buffer(33)
                point=struct.pack("@PHH",ctypes.addressof(data),32,0)
                req=bytearray(name.ljust(16,b"\0")+point.ljust(16,b"\0"))
                try:
                    fcntl.ioctl(sock.fileno(),0x8B1B,req,True) # SIOCGIWESSID
                    length=struct.unpack_from("@H",req,16+struct.calcsize("@P"))[0]
                    if 0<length<=32:
                        result["current"]=ssid_label(data.raw[:length].rstrip(b"\0"))
                except OSError:
                    pass
                try:
                    addr=fcntl.ioctl(sock.fileno(),0x8915,struct.pack("256s",name))
                    result["ip"]=socket.inet_ntoa(addr[20:24])
                except OSError:
                    pass
        except OSError:
            pass
        return result
    return dict(current="Не під’єднано або стан невідомий",ip="")


class NmModel:
    def __init__(self,bus,fallback=fallback_network):
        self.bus,self.fallback=bus,fallback
        self.device=None
        self.aps={}
        self.saved={}

    def unavailable(self):
        self.device=None
        self.aps={}
        self.saved={}
        return dict(available=False,message=FALLBACK,networks=[],saved=[],**self.fallback())

    def refresh(self):
        self.bus.begin(20)
        self.device=None
        self.aps={}
        self.saved={}
        try:
            devices=self.bus.call(NAME,ROOT,NAME,"GetDevices")[0]
            for p in devices[:16]:
                props=self.bus.properties(NAME,p,DEV)
                if props.get("DeviceType")==2:
                    self.device=p
                    break
            if self.device is None:
                return self.unavailable()
            wireless=self.bus.properties(NAME,self.device,WIFI)
            active=wireless.get("ActiveAccessPoint","/")
            aps=self.bus.call(NAME,self.device,WIFI,"GetAllAccessPoints")[0]
            # Always include the connected AP, even in a crowded area.
            paths=list(dict.fromkeys(([active] if active!="/" else [])+list(aps)))[:MAX_ROWS]
            rows=[]
            for path in paths:
                try:
                    ap=self.bus.properties(NAME,path,AP)
                    raw=bytes(ap.get("Ssid",[]))
                    if not raw or len(raw)>32:
                        continue
                    flags=int(ap.get("Flags",0))
                    wpa=int(ap.get("WpaFlags",0))|int(ap.get("RsnFlags",0))
                    kind="psk" if wpa&PSK else "sae" if wpa&SAE else "unsupported" if (flags&1 or wpa) else "open"
                    row=dict(id=path,label=ssid_label(raw),strength=max(0,min(100,int(ap.get("Strength",0)))),
                             secure=kind!="open",security=kind,connected=path==active)
                    self.aps[path]=(raw,row)
                    rows.append(row)
                except (BusError,ValueError,TypeError):
                    continue
            rows.sort(key=lambda r:(not r["connected"],-r["strength"],r["label"]))
            saved=[]
            connections=self.bus.call(NAME,ROOT+"/Settings",SETTINGS,"ListConnections")[0]
            for path in connections[:MAX_ROWS]:
                try:
                    cfg=self.bus.call(NAME,path,CONNECTION,"GetSettings")[0]
                    if cfg.get("connection",{}).get("type")!="802-11-wireless":
                        continue
                    raw=bytes(cfg.get("802-11-wireless",{}).get("ssid",[]))
                    if not raw:
                        continue
                    label=ssid_label(raw)
                    self.saved[path]=raw
                    saved.append(dict(id=path,label=label))
                except (BusError,TypeError,ValueError):
                    continue
            for path,(raw,row) in self.aps.items():
                row["saved"]=any(raw==known for known in self.saved.values())
            ip=""
            ip_path=props.get("Ip4Config","/")
            if ip_path!="/":
                try:
                    addresses=self.bus.properties(NAME,ip_path,IP4).get("AddressData",[])
                    ip=", ".join(str(a.get("address","")) for a in addresses[:4])
                except BusError:
                    pass
            current=self.aps[active][1]["label"] if active in self.aps else "Не під’єднано"
            return dict(available=True,message="",networks=rows,saved=saved,current=current,ip=ip)
        except BusError:
            return self.unavailable()

    def scan(self):
        if self.device is None:
            raise BusError(FALLBACK)
        self.bus.begin(5)
        self.bus.call(NAME,self.device,WIFI,"RequestScan","a{sv}",({},))
        return self.refresh()

    def connect(self,path,password=""):
        if self.device is None or path not in self.aps:
            raise BusError("Мережа більше не доступна")
        raw,row=self.aps[path]
        self.bus.begin(25)
        existing=next((p for p,v in self.saved.items() if v==raw),None)
        if existing and not password:
            self.bus.call(NAME,ROOT,NAME,"ActivateConnection","ooo",(existing,self.device,path),timeout=20000)
        else:
            kind=row["security"]
            if kind not in ("open","psk","sae"):
                raise BusError("Цей спосіб захисту ще не підтримується")
            if kind!="open" and not password:
                raise BusError("Потрібний пароль")
            v=self.bus.variant
            cfg={"connection":{"type":v("s","802-11-wireless"),"id":v("s",row["label"])},
                 "802-11-wireless":{"ssid":v("ay",list(raw)),"mode":v("s","infrastructure")},
                 "ipv4":{"method":v("s","auto")},"ipv6":{"method":v("s","auto")}}
            if kind!="open":
                cfg["802-11-wireless-security"]={"key-mgmt":v("s","wpa-psk" if kind=="psk" else "sae"),
                                                "psk":v("s",password)}
            self.bus.call(NAME,ROOT,NAME,"AddAndActivateConnection","a{sa{sv}}oo",(cfg,self.device,path),timeout=20000)
        return self.refresh()

    def forget(self,path):
        if path not in self.saved:
            raise BusError("Збережена мережа не знайдена")
        self.bus.begin(5)
        self.bus.call(NAME,path,CONNECTION,"Delete")
        return self.refresh()
