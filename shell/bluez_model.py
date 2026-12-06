# SPDX-License-Identifier: GPL-2.0-or-later
from dbus_adapter import BusError
NAME="org.bluez"
ADAPTER=NAME+".Adapter1"
DEVICE=NAME+".Device1"
class BluezModel:
    def __init__(self,bus):
        self.bus=bus
        self.adapter=None
        self.devices={}
        self.discovery_owned=False
    def refresh(self):
        self.bus.begin()
        previous_adapter=self.adapter
        self.devices={}
        try:
            objects=self.bus.managed(NAME)
        except BusError as exc:
            if exc.absent:
                self.adapter=None
                self.discovery_owned=False
            raise
        adapters=sorted(p for p,v in objects.items() if ADAPTER in v)
        if not adapters:
            self.adapter=None
            self.discovery_owned=False
            raise BusError("Адаптер Bluetooth відсутній")
        self.adapter=adapters[0]
        props=objects[self.adapter][ADAPTER]
        if self.adapter!=previous_adapter or not props.get("Discovering"):
            self.discovery_owned=False
        rows=[]
        for path,ifaces in sorted(objects.items()):
            d=ifaces.get(DEVICE)
            if not d or d.get("Adapter")!=self.adapter:continue
            self.devices[path]=d
            rows.append(dict(id=path,label=str(d.get("Alias") or d.get("Name") or d.get("Address") or "Пристрій"),
                             paired=bool(d.get("Paired")),connected=bool(d.get("Connected"))))
        rows.sort(key=lambda d:(not d["paired"],not d["connected"],d["label"].casefold()))
        return dict(available=True,powered=bool(props.get("Powered")),discovering=self.discovery_owned,devices=rows[:64])
    def power(self,enabled):
        self.refresh()
        self.bus.set(NAME,self.adapter,ADAPTER,"Powered","b",enabled)
        if not enabled:self.discovery_owned=False
        return self.refresh()
    def scan(self,enabled):
        if not enabled:
            self.stop_discovery()
        else:
            self.refresh()
            if not self.discovery_owned:
                self.bus.call(NAME,self.adapter,ADAPTER,"StartDiscovery")
                self.discovery_owned=True
        return self.refresh()
    def stop_discovery(self):
        try:
            if self.discovery_owned and self.adapter:
                self.bus.begin(4)
                self.bus.call(NAME,self.adapter,ADAPTER,"StopDiscovery")
        finally:
            self.discovery_owned=False
    def action(self,action,path,prompt):
        snapshot=self.refresh()
        if path not in self.devices:raise BusError("Пристрій більше не доступний")
        if action=="forget":
            self.bus.call(NAME,self.adapter,ADAPTER,"RemoveDevice","o",(path,))
        elif action in ("connect","disconnect"):
            self.bus.call(NAME,path,DEVICE,"Connect" if action=="connect" else "Disconnect",timeout=12000)
        elif action=="pair":
            self.bus.begin(80)
            if prompt.cancelled:
                return snapshot
            with self.bus.pairing(path,prompt) as agent:
                try:
                    self.bus.call(NAME,path,DEVICE,"Pair",timeout=65000,cancellable=agent.cancellable)
                except BusError:
                    self.bus.begin(4)
                    try:self.bus.call(NAME,path,DEVICE,"CancelPairing")
                    except BusError:pass
                    raise
        else:raise BusError("Невідома дія Bluetooth")
        return self.refresh()
