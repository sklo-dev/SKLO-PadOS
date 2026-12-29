# SPDX-License-Identifier: GPL-2.0-or-later
"""NetworkManager via Gio; one bounded nmcli property edit, no secret reads."""
from pathlib import Path
import ctypes
import fcntl
import socket
import struct
import re
import subprocess
import os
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
UUID=re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
FALLBACK="NetworkManager не запущено; мережами керує система"
NO_WIFI="Пристрій Wi-Fi не знайдено"
NO_BUS="Системна шина недоступна; мережами керує система"
ACCESS_DENIED="Немає доступу до керування Wi-Fi в NetworkManager"
UNAVAILABLE="Не вдалося отримати стан Wi-Fi від NetworkManager"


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


def band_label(frequency):
    if type(frequency) is not int:return ""
    if 2400<=frequency<=2500:return "2,4 ГГц"
    if 4900<=frequency<5925:return "5 ГГц"
    if 5925<=frequency<=7125:return "6 ГГц"
    return ""


def frequency_label(frequency):
    if type(frequency) is not int or not 2000<=frequency<=7125:return ""
    band=band_label(frequency)
    return (band+" · " if band else "")+str(frequency)+" МГц"


def group_profiles(saved,raw_ids):
    """Keep distinct connection object paths, even when their SSID is identical."""
    groups={}
    for row in saved:
        raw=raw_ids[row["id"]]
        groups.setdefault(raw,[]).append(row)
    result=[]
    for profiles in groups.values():
        profiles.sort(key=lambda p:(-p.get("priority",0),p["id"]))
        eligible=[p for p in profiles if p.get("autoconnect") is True]
        primary=(eligible[0] if eligible and
                 (len(eligible)==1 or eligible[0].get("priority",0)>eligible[1].get("priority",0)) else None)
        parts=[]
        for profile in profiles:
            label={"a":"5 ГГц","bg":"2,4 ГГц","6ghz":"6 ГГц",
                   "":"будь-який діапазон"}.get(profile.get("band",""),"невідомий діапазон")
            if profile.get("autoconnect") is False:label+=" (автопідключення вимкнено)"
            elif primary is profile and len(profiles)>1:label+=" (основний)"
            elif primary is not None and profile.get("autoconnect") is True:label+=" (запасний)"
            profile["bandLabel"]=label
            parts.append(label)
        result.append(dict(id=profiles[0]["id"],label=profiles[0]["label"],
                           profileIds=[p["id"] for p in profiles],
                           connected=any(p["connected"] for p in profiles),
                           detail=(str(len(profiles))+" профілі: "+", ".join(parts) if len(profiles)>1 else parts[0])))
    return sorted(result,key=lambda g:(g["label"],g["id"]))


class NmModel:
    def __init__(self,bus,fallback=fallback_network):
        self.bus,self.fallback=bus,fallback
        self.device=None
        self.aps={}
        self.saved={}
        self.uuids={}

    def unavailable(self,message):
        self.device=None
        self.aps={}
        self.saved={}
        self.uuids={}
        return dict(available=False,message=message,networks=[],saved=[],**self.fallback())

    def refresh(self):
        self.bus.begin(20)
        self.device=None
        self.aps={}
        self.saved={}
        self.uuids={}
        try:
            devices=self.bus.call(NAME,ROOT,NAME,"GetDevices")[0]
            probe_error=None
            for p in devices[:16]:
                try:
                    props=self.bus.properties(NAME,p,DEV)
                except BusError as exc:
                    if probe_error is None or exc.denied:
                        probe_error=exc
                    continue
                if props.get("DeviceType")==2:
                    self.device=p
                    break
            if self.device is None:
                if probe_error is not None:
                    raise probe_error
                return self.unavailable(NO_WIFI)
            wireless=self.bus.properties(NAME,self.device,WIFI)
            active=wireless.get("ActiveAccessPoint","/")
            aps=self.bus.call(NAME,self.device,WIFI,"GetAllAccessPoints")[0]
            # Always include the connected AP, even in a crowded area.
            paths=list(dict.fromkeys(([active] if active!="/" else [])+list(aps)))[:MAX_ROWS]
            strongest={}
            hidden=[]
            for path in paths:
                try:
                    ap=self.bus.properties(NAME,path,AP)
                    raw=bytes(ap.get("Ssid",[]))
                    if len(raw)>32:
                        continue
                    flags=int(ap.get("Flags",0))
                    wpa=int(ap.get("WpaFlags",0))|int(ap.get("RsnFlags",0))
                    kind="psk" if wpa&PSK else "sae" if wpa&SAE else "unsupported" if (flags&1 or wpa) else "open"
                    row=dict(id=path,label=ssid_label(raw),strength=max(0,min(100,int(ap.get("Strength",0)))),
                             secure=kind!="open",security=kind,connected=path==active)
                    freq=ap.get("Frequency")
                    if type(freq) is int and 2000<=freq<=7125:row["frequency"]=freq
                    row["protection"]=("WPA2/WPA3" if wpa&PSK and wpa&SAE else "WPA3" if wpa&SAE else
                        "WPA2" if int(ap.get("RsnFlags",0))&PSK else "WPA" if wpa&PSK else
                        "Відкрита" if kind=="open" else "Захищена (тип невідомий)")
                    if isinstance(ap.get("HwAddress"),str):row["bssid"]=ap["HwAddress"][:32]
                    self.aps[path]=(raw,row)
                    if not raw:
                        row["connectable"]=False
                        hidden.append(row)
                    else:
                        best=strongest.get(raw)
                        if (best is None or row["strength"]>best["strength"]
                                or (row["strength"]==best["strength"] and path<best["id"])):
                            strongest[raw]=row
                except (BusError,ValueError,TypeError):
                    continue
            rows=list(strongest.values())+hidden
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
                    row=dict(id=path,label=label)
                    auto=cfg.get("connection",{}).get("autoconnect",True)
                    if type(auto) is bool:row["autoconnect"]=auto
                    connection=cfg.get("connection",{})
                    uuid=connection.get("uuid")
                    if isinstance(uuid,str) and UUID.fullmatch(uuid):
                        self.uuids[path]=uuid
                        row["canAuto"]=True
                        row["uuid"]=uuid
                    band=cfg.get("802-11-wireless",{}).get("band","")
                    row["band"]=band if isinstance(band,str) else "unknown"
                    priority=connection.get("autoconnect-priority",0)
                    row["priority"]=priority if type(priority) is int else 0
                    name=connection.get("id")
                    row["profileName"]=name[:160] if isinstance(name,str) and name else label
                    sec=cfg.get("802-11-wireless-security",{}).get("key-mgmt")
                    row["protection"]={"sae":"WPA3","wpa-psk":"WPA/WPA2","wpa-eap":"WPA Enterprise","none":"WEP"}.get(sec,"Невідомо" if sec else "Відкрита")
                    saved.append(row)
                except (BusError,TypeError,ValueError):
                    continue
            active_raw,active_row=self.aps.get(active,(b"",None))
            if active_raw:
                strongest[active_raw]["connected"]=True
            for raw,row in self.aps.values():
                row["saved"]=raw in self.saved.values()
            rows.sort(key=lambda r:(not r["connected"],-r["strength"],r["label"],r["id"]))
            saved.sort(key=lambda row:(row["label"],row["id"]))
            ip=""
            ip_data={}
            ip_path=props.get("Ip4Config","/")
            if ip_path!="/":
                try:
                    ip_data=self.bus.properties(NAME,ip_path,IP4)
                    addresses=ip_data.get("AddressData",[])
                    ip=", ".join(str(a.get("address","")) for a in addresses[:4])
                except BusError:
                    pass
            # Match saved profiles by raw SSID, never by display label.
            active_profile="/"
            if props.get("ActiveConnection","/")!="/":
                try:
                    active_profile=self.bus.properties(NAME,props["ActiveConnection"],NAME+".Connection.Active").get("Connection","/")
                except BusError:pass
            dns=[n.get("address") for n in ip_data.get("NameserverData",[])[:8]
                 if isinstance(n,dict) and isinstance(n.get("address"),str)]
            if not dns:
                for n in ip_data.get("Nameservers",[])[:8]:
                    if type(n) is int and 0<=n<=0xffffffff:dns.append(socket.inet_ntoa(struct.pack("=I",n)))
            link=dict(ip=ip,gateway=str(ip_data.get("Gateway") or ""),dns=", ".join(dns),
                      mac=str(wireless.get("HwAddress") or props.get("HwAddress") or ""))
            for profile in saved:
                raw=self.saved[profile["id"]]
                # A band's strongest AP may differ from the SSID's strongest AP.
                candidates=[ap for ssid,ap in self.aps.values() if ssid==raw and
                    (profile["band"]=="" or
                     {"a":"5 ГГц","bg":"2,4 ГГц","6ghz":"6 ГГц"}.get(profile["band"])==band_label(ap.get("frequency")))]
                best=min(candidates,key=lambda ap:(-ap["strength"],ap["id"])) if candidates else None
                connected=(profile["id"]==active_profile or
                           active_profile=="/" and active_row is not None and raw==active_raw and
                           sum(v==raw for v in self.saved.values())==1)
                profile["connected"]=connected
                if best is not None or (connected and active_row is not None):
                    source=active_row if connected and active_row is not None else best
                    if best is not None:profile["apId"]=best["id"]
                    for key in ("strength","frequency","protection","bssid"):
                        if key in source:profile[key]=source[key]
                if connected:profile.update(link)
            grouped=group_profiles(saved,self.saved)
            group_by_raw={self.saved[g["id"]]:g for g in grouped}
            for raw,row in self.aps.values():
                matches=[p for p in saved if self.saved[p["id"]]==raw]
                if len(matches)>1:row["profileGroupId"]=group_by_raw[raw]["id"]
                chosen=next((p for p in matches if p["connected"]),None)
                if chosen is None and len(matches)==1:chosen=matches[0]
                if chosen is not None:
                    row["savedId"]=chosen["id"]
                    if "autoconnect" in chosen:row["autoconnect"]=chosen["autoconnect"]
                if row["connected"]:
                    row.update(link)
                    if active_row is not None and raw==active_raw:
                        # Keep strongest AP as the list's connection target;
                        # detail fields describe the actual active AP.
                        row["activeStrength"]=active_row["strength"]
                        for key in ("frequency","protection","bssid"):
                            if key in active_row:row[key]=active_row[key]
                            else:row.pop(key,None)
            current=active_row["label"] if active_row is not None else "Не під’єднано"
            return dict(available=True,message="",networks=rows,saved=saved,current=current,ip=ip,
                        savedGroups=grouped,
                        currentFrequency=frequency_label(active_row.get("frequency")) if active_row is not None else "")
        except BusError as exc:
            return self.unavailable(self._message(exc))

    @staticmethod
    def _message(error):
        if error.denied:
            return ACCESS_DENIED
        if error.absent:
            return FALLBACK
        if error.bus_unavailable:
            return NO_BUS
        return UNAVAILABLE

    def _control(self,*args,**kwargs):
        try:
            return self.bus.call(NAME,*args,**kwargs)
        except BusError as exc:
            if exc.denied or exc.absent:
                raise BusError(self._message(exc),name=exc.name) from None
            raise

    def scan(self):
        if self.device is None:
            raise BusError(NO_WIFI)
        self.bus.begin(5)
        self._control(self.device,WIFI,"RequestScan","a{sv}",({},))
        return self.refresh()

    def connect(self,path,password=""):
        if self.device is None or path not in self.aps:
            raise BusError("Мережа більше не доступна")
        raw,row=self.aps[path]
        if not raw:
            raise BusError("Для прихованої мережі потрібна назва SSID")
        self.bus.begin(25)
        existing=next((p for p,v in self.saved.items() if v==raw),None)
        if existing and not password:
            self._control(ROOT,NAME,"ActivateConnection","ooo",(existing,self.device,path),timeout=20000)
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
            self._control(ROOT,NAME,"AddAndActivateConnection","a{sa{sv}}oo",(cfg,self.device,path),timeout=20000)
        return self.refresh()

    def _confirm_saved(self,path,uuid):
        if not isinstance(uuid,str) or not UUID.fullmatch(uuid):
            raise BusError("Збережений профіль Wi-Fi більше не підтверджено")
        self.refresh()
        if path not in self.saved or self.uuids.get(path)!=uuid:
            raise BusError("Збережений профіль Wi-Fi більше не підтверджено")

    def connect_saved(self,path,uuid,ap_path):
        self._confirm_saved(path,uuid)
        if self.device is None or path not in self.saved or ap_path not in self.aps:
            raise BusError("Збережена мережа більше не доступна")
        raw,_=self.aps[ap_path]
        if not raw or self.saved[path]!=raw:
            raise BusError("Профіль не відповідає точці доступу")
        self.bus.begin(25)
        self._control(ROOT,NAME,"ActivateConnection","ooo",(path,self.device,ap_path),timeout=20000)
        return self.refresh()

    def set_autoconnect(self,path,uuid,enabled):
        if not isinstance(uuid,str) or not UUID.fullmatch(uuid) or type(enabled) is not bool:
            raise BusError("Збережений профіль Wi-Fi більше не підтверджено")
        self.refresh()
        if path not in self.saved or self.uuids.get(path)!=uuid:
            raise BusError("Збережений профіль Wi-Fi більше не підтверджено")
        try:
            result=subprocess.run(["nmcli","--wait","5","connection","modify","uuid",uuid,
                                   "connection.autoconnect","yes" if enabled else "no"],
                                  stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,
                                  text=True,timeout=7,check=False,env=dict(os.environ,LC_ALL="C"))
        except subprocess.TimeoutExpired:
            raise BusError("NetworkManager: час очікування вичерпано; оновіть стан") from None
        except OSError:
            raise BusError("nmcli недоступний") from None
        if result.returncode:
            error=(result.stderr or "").casefold()
            if "permission" in error or "not authorized" in error or "access denied" in error:
                raise BusError(ACCESS_DENIED)
            raise BusError("NetworkManager відхилив зміну автопідключення")
        state=self.refresh()
        row=next((r for r in state["saved"] if r["id"]==path),None)
        if row is None or self.uuids.get(path)!=uuid or row.get("autoconnect") is not enabled:
            raise BusError("Зміну не підтверджено; оновіть стан Wi-Fi")
        return state

    def forget(self,path,uuid):
        self._confirm_saved(path,uuid)
        self.bus.begin(5)
        self._control(path,CONNECTION,"Delete")
        return self.refresh()
