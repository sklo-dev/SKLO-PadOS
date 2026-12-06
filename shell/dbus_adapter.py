# SPDX-License-Identifier: GPL-2.0-or-later
"""Thin Gio adapter. Models and their tests do not import gi."""
import time
class BusError(Exception):
    pass
class GioAdapter:
    def __init__(self):
        self.Gio=self.GLib=self.connection=None
        self.deadline=None
    def begin(self,seconds=15):
        self.deadline=time.monotonic()+seconds
    def _connect(self):
        if self.connection is not None and not self.connection.is_closed():
            return
        try:
            import gi
            gi.require_version("Gio","2.0")
            from gi.repository import Gio, GLib
            self.Gio,self.GLib=Gio,GLib
            self.connection=Gio.bus_get_sync(Gio.BusType.SYSTEM,None)
        except Exception:
            raise BusError("Системна шина недоступна") from None
    def variant(self,signature,value):
        self._connect()
        return self.GLib.Variant(signature,value)
    def call(self,name,path,iface,method,signature="",args=(),timeout=3000,cancellable=None):
        self._connect()
        if self.deadline is not None:
            timeout=min(timeout,int((self.deadline-time.monotonic())*1000))
        if timeout<=0:raise BusError("Час очікування вичерпано")
        try:
            params=self.GLib.Variant("("+signature+")",tuple(args)) if signature else None
            result=self.connection.call_sync(name,path,iface,method,params,None,
                       self.Gio.DBusCallFlags.NO_AUTO_START,timeout,cancellable)
            return result.unpack()
        except Exception:
            raise BusError("Служба недоступна або відхилила дію") from None
    def managed(self,name):
        return self.call(name,"/","org.freedesktop.DBus.ObjectManager","GetManagedObjects")[0]
    def properties(self,name,path,iface):
        return self.call(name,path,"org.freedesktop.DBus.Properties","GetAll","s",(iface,))[0]
    def set(self,name,path,iface,key,signature,value):
        return self.call(name,path,"org.freedesktop.DBus.Properties","Set","ssv",
                         (iface,key,self.variant(signature,value)))
    def pairing(self,device,prompt):
        from bluez_agent import PairingAgent
        self._connect()
        return PairingAgent(self,device,prompt)
