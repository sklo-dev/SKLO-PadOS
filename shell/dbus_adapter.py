# SPDX-License-Identifier: GPL-2.0-or-later
"""Thin Gio adapter. Models and their tests do not import gi."""
import threading
import time

BLUEZ = "org.bluez"
NM = "org.freedesktop.NetworkManager"
DBUS = "org.freedesktop.DBus"
PROPERTIES = DBUS + ".Properties"
OBJECT_MANAGER = DBUS + ".ObjectManager"

# Properties that can affect the visible radio, device or network state.
WATCHED_PROPERTIES = {
    BLUEZ: {
        BLUEZ + ".Adapter1": {"Powered", "Discovering"},
        BLUEZ + ".Device1": {"Alias", "Name", "Paired", "Connected"},
    },
    NM: {
        NM: {"WirelessEnabled", "WirelessHardwareEnabled", "State", "Devices"},
        NM + ".Device": {"Ip4Config", "State"},
        NM + ".Device.Wireless": {"ActiveAccessPoint", "LastScan"},
        NM + ".AccessPoint": {"Ssid", "Strength", "Flags", "WpaFlags", "RsnFlags"},
        NM + ".IP4Config": {"AddressData"},
    },
}


class BusError(Exception):
    def __init__(self, message, *, name=None, bus_unavailable=False):
        super().__init__(message)
        self.name = name
        self.bus_unavailable = bus_unavailable

    @property
    def denied(self):
        return bool(self.name and self.name.endswith((".AccessDenied", ".PermissionDenied", ".NotAuthorized")))

    @property
    def absent(self):
        return self.name in (DBUS + ".ServiceUnknown", DBUS + ".NameHasNoOwner")


class GioAdapter:
    def __init__(self):
        self.Gio = self.GLib = self.connection = self.cancellable = None
        self.deadline = None
        self._lock = threading.Lock()
        self._stopped = False
        self._watcher = None

    def begin(self, seconds=15):
        self.deadline = time.monotonic() + seconds

    def _load(self):
        with self._lock:
            if self._stopped:
                raise BusError("Роботу з системною шиною завершено")
            if self.cancellable is None:
                try:
                    import gi
                    gi.require_version("Gio", "2.0")
                    from gi.repository import Gio, GLib
                    self.Gio, self.GLib = Gio, GLib
                    self.cancellable = Gio.Cancellable.new()
                except Exception:
                    raise BusError("Системна шина недоступна", bus_unavailable=True) from None

    def _system_bus(self):
        self._load()
        try:
            return self.Gio.bus_get_sync(self.Gio.BusType.SYSTEM, self.cancellable)
        except Exception:
            raise BusError("Системна шина недоступна", bus_unavailable=True) from None

    def _connect(self):
        if self.connection is None or self.connection.is_closed():
            self.connection = self._system_bus()

    def variant(self, signature, value):
        self._load()
        return self.GLib.Variant(signature, value)

    def call(self, name, path, iface, method, signature="", args=(), timeout=3000, cancellable=None):
        self._connect()
        if self.deadline is not None:
            timeout = min(timeout, int((self.deadline-time.monotonic())*1000))
        if timeout <= 0:
            raise BusError("Час очікування вичерпано")
        shared = self.cancellable
        handler = shared.connect(lambda *_: cancellable.cancel()) if cancellable is not None else 0
        try:
            params = self.GLib.Variant("(" + signature + ")", tuple(args)) if signature else None
            result = self.connection.call_sync(name, path, iface, method, params, None,
                self.Gio.DBusCallFlags.NO_AUTO_START, timeout,
                shared if cancellable is None else cancellable)
            return result.unpack()
        except self.GLib.Error as exc:
            remote = self.Gio.DBusError.get_remote_error(exc)
            raise BusError("Служба недоступна або відхилила дію", name=remote) from None
        except Exception:
            raise BusError("Служба недоступна або відхилила дію") from None
        finally:
            if handler:
                shared.disconnect(handler)

    def managed(self, name):
        return self.call(name, "/", OBJECT_MANAGER, "GetManagedObjects")[0]

    def properties(self, name, path, iface):
        return self.call(name, path, PROPERTIES, "GetAll", "s", (iface,))[0]

    def set(self, name, path, iface, key, signature, value):
        return self.call(name, path, PROPERTIES, "Set", "ssv", (iface, key, self.variant(signature, value)))

    def pairing(self, device, prompt):
        from bluez_agent import PairingAgent
        self._connect()
        return PairingAgent(self, device, prompt)

    def watch(self, callback):
        """Start signal delivery on a GLib context independent of blocking calls."""
        with self._lock:
            if self._stopped or (self._watcher is not None and self._watcher.is_alive()):
                return
            self._watcher = threading.Thread(target=self._watch, args=(callback,),
                                             name="sklo-dbus-signals", daemon=True)
            self._watcher.start()

    def _watch(self, callback):
        try:
            connection = self._system_bus()
        except BusError:
            return
        context = self.GLib.MainContext.new()
        loop = self.GLib.MainLoop.new(context, False)
        # Wake the context on cancellation even if it happens before run().
        cancelled = self.cancellable.source_new()
        cancelled.set_callback(lambda *_: loop.quit() or False)
        cancelled.attach(context)
        subscriptions = []
        context.push_thread_default()
        try:
            subscriptions = self._subscribe(connection, callback)
            # The first snapshot may have raced subscription setup.
            callback(BLUEZ)
            callback(NM)
            loop.run()
        finally:
            for ident in subscriptions:
                connection.signal_unsubscribe(ident)
            cancelled.destroy()
            context.pop_thread_default()

    def _subscribe(self, connection, callback):
        subscriptions = []

        def subscribe(service, sender, iface, member, arg0=None):
            def received(_connection, _sender, _path, _iface, _member, params):
                if iface == PROPERTIES:
                    changed_iface, changed, invalidated = params.unpack()
                    keys = WATCHED_PROPERTIES[service].get(changed_iface, ())
                    if not (set(changed).union(invalidated).intersection(keys)):
                        return
                callback(service)

            subscriptions.append(connection.signal_subscribe(
                sender, iface, member, None, arg0, self.Gio.DBusSignalFlags.NONE, received))

        for service in (BLUEZ, NM):
            subscribe(service, DBUS, DBUS, "NameOwnerChanged", service)
            subscribe(service, service, PROPERTIES, "PropertiesChanged")
        for member in ("InterfacesAdded", "InterfacesRemoved"):
            subscribe(BLUEZ, BLUEZ, OBJECT_MANAGER, member)
        subscribe(NM, NM, NM, "StateChanged")
        subscribe(NM, NM, NM + ".Device", "StateChanged")
        for member in ("AccessPointAdded", "AccessPointRemoved"):
            subscribe(NM, NM, NM + ".Device.Wireless", member)
        return subscriptions

    def stop(self):
        with self._lock:
            self._stopped = True
            cancellable = self.cancellable
        if cancellable is not None:
            cancellable.cancel()
