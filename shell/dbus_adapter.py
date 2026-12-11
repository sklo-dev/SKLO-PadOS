# SPDX-License-Identifier: GPL-2.0-or-later
"""Thin Gio adapter. Models and their tests do not import gi."""
import threading
import time

BLUEZ = "org.bluez"
NM = "org.freedesktop.NetworkManager"
NM_AP = NM + ".AccessPoint"
DBUS = "org.freedesktop.DBus"
DBUS_ERROR = DBUS + ".Error"
PROPERTIES = DBUS + ".Properties"
OBJECT_MANAGER = DBUS + ".ObjectManager"

# Properties that can affect the visible radio, device or network state.
WATCHED_PROPERTIES = {
    BLUEZ: {
        BLUEZ + ".Adapter1": {"Powered", "Discovering"},
        BLUEZ + ".Device1": {"Alias", "Name", "Paired", "Connected", "Icon", "Class", "Appearance", "Adapter"},
        BLUEZ + ".Battery1": {"Percentage"},
    },
    NM: {
        NM: {"WirelessEnabled", "WirelessHardwareEnabled", "State", "Devices"},
        NM + ".Device": {"Ip4Config", "State","ActiveConnection","HwAddress"},
        NM + ".Device.Wireless": {"ActiveAccessPoint", "LastScan","HwAddress"},
        NM_AP: {"Ssid", "Strength", "Flags", "WpaFlags", "RsnFlags","Frequency","HwAddress"},
        NM + ".IP4Config": {"AddressData","Gateway","NameserverData","Nameservers"},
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
        return self.name in (DBUS_ERROR + ".ServiceUnknown", DBUS_ERROR + ".NameHasNoOwner")


class BusTimeout(BusError):
    """A D-Bus reply or the overall request deadline timed out."""


class GioAdapter:
    def __init__(self, *, services=(BLUEZ, NM), watched_properties=WATCHED_PROPERTIES,
                 watch_nm_settings=True, access_point_paths=None):
        self.services = tuple(services)
        self.watched_properties = watched_properties
        self.watch_nm_settings = watch_nm_settings
        self._access_point_paths = None if access_point_paths is None else frozenset(access_point_paths)
        self.Gio = self.GLib = self.connection = self.cancellable = None
        self.deadline = None
        self._lock = threading.Lock()
        self._load_lock = threading.Lock()
        self._stopped = False
        self._watcher = None
        self._watch_callback = None
        self._watch_cancel = None
        self._watch_generation = 0

    def begin(self, seconds=15):
        self.deadline = time.monotonic() + seconds

    def _load(self):
        with self._load_lock:
            with self._lock:
                if self._stopped:
                    raise BusError("Роботу з системною шиною завершено")
                if self.cancellable is not None:
                    return
            try:
                import gi
                gi.require_version("Gio", "2.0")
                from gi.repository import Gio, GLib
                cancellable = Gio.Cancellable.new()
            except Exception:
                raise BusError("Системна шина недоступна", bus_unavailable=True) from None
            with self._lock:
                if self._stopped:
                    raise BusError("Роботу з системною шиною завершено")
                self.Gio, self.GLib, self.cancellable = Gio, GLib, cancellable

    def _system_bus(self, cancellable=None):
        self._load()
        try:
            return self.Gio.bus_get_sync(self.Gio.BusType.SYSTEM,
                self.cancellable if cancellable is None else cancellable)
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
            raise BusTimeout("Час очікування вичерпано")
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
            if (exc.matches(self.Gio.io_error_quark(), self.Gio.IOErrorEnum.TIMED_OUT)
                    or remote in (DBUS_ERROR + ".NoReply", DBUS_ERROR + ".Timeout", DBUS_ERROR + ".TimedOut")):
                raise BusTimeout("Час очікування вичерпано", name=remote) from None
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
            if self._stopped or self._watch_callback is not None:
                return
            self._watch_callback = callback
            if self._watcher is None:
                self._start_watcher()

    def watch_access_points(self, paths):
        paths = frozenset(paths)
        with self._lock:
            if self._stopped or self._access_point_paths == paths:
                return
            self._access_point_paths = paths
            if self._watch_callback is None:
                return
            # Keep the callback. The old watcher releases its rules before the
            # next generation installs the new paths and requests a snapshot.
            self._watch_generation += 1
            cancellable = self._watch_cancel
        if cancellable is not None:
            cancellable.cancel()

    def _start_watcher(self):
        self._watcher = threading.Thread(target=self._watch,
            args=(self._watch_callback, self._watch_generation),
            name="sklo-dbus-signals", daemon=True)
        self._watcher.start()

    def _watch(self, callback, generation):
        try:
            self._load()
            with self._lock:
                if self._stopped or generation != self._watch_generation:
                    return
                cancellable = self._watch_cancel = self.Gio.Cancellable.new()
            connection = self._system_bus(cancellable)
            self._watch_signals(connection, callback, cancellable, generation)
        except BusError:
            pass
        finally:
            with self._lock:
                self._watcher = self._watch_cancel = None
                if generation == self._watch_generation:
                    self._watch_callback = None
                elif self._watch_callback is not None:
                    # The next generation may already be requested.
                    self._start_watcher()

    def _watch_signals(self, connection, callback, cancellable, generation):
        def active():
            return (not self._stopped and generation == self._watch_generation
                    and not cancellable.is_cancelled())

        def notify(service):
            if active():
                try:
                    callback(service)
                except RuntimeError:
                    # The target QObject may have been destroyed during shutdown.
                    pass

        if not active():
            return
        context = self.GLib.MainContext.new()
        loop = self.GLib.MainLoop.new(context, False)
        # Quit on the watcher's context, including cancellation before run().
        cancelled = cancellable.source_new()
        cancelled.set_callback(lambda *_: loop.quit() or False)
        cancelled.attach(context)
        subscriptions = []
        context.push_thread_default()
        try:
            if not active():
                return
            try:
                self._subscribe(connection, notify, subscriptions, active)
            except Exception:
                # The caller can retry setting up the subscription.
                return
            # The first snapshot may have raced subscription setup.
            for service in self.services:
                notify(service)
            if active():
                loop.run()
        finally:
            for ident in subscriptions:
                connection.signal_unsubscribe(ident)
            cancelled.destroy()
            context.pop_thread_default()

    def _subscribe(self, connection, callback, subscriptions, active):
        def subscribe(service, sender, iface, member, arg0=None, *, path=None):
            def received(_connection, _sender, _path, _iface, _member, params):
                if not active():
                    return
                if iface == PROPERTIES:
                    changed_iface = arg0 or params.get_child_value(0).get_string()
                    keys = self.watched_properties[service].get(changed_iface)
                    if not keys:
                        return
                    changed = params.get_child_value(1)
                    # D-Bus match rules cannot match keys inside the variant dictionary.
                    if (not any(changed.lookup_value(key, None) is not None for key in keys)
                            and keys.isdisjoint(params.get_child_value(2).get_strv())):
                        return
                callback(service)

            if active():
                subscriptions.append(connection.signal_subscribe(
                    sender, iface, member, path, arg0, self.Gio.DBusSignalFlags.NONE, received))

        for service in self.services:
            subscribe(service, DBUS, DBUS, "NameOwnerChanged", service)
        if BLUEZ in self.services:
            subscribe(BLUEZ, BLUEZ, PROPERTIES, "PropertiesChanged")
            for member in ("InterfacesAdded", "InterfacesRemoved"):
                subscribe(BLUEZ, BLUEZ, OBJECT_MANAGER, member)
        if NM in self.services:
            ap_paths = self._access_point_paths
            for interface in self.watched_properties[NM]:
                paths = sorted(ap_paths) if interface == NM_AP and ap_paths is not None else (None,)
                for path in paths:
                    subscribe(NM, NM, PROPERTIES, "PropertiesChanged", interface, path=path)
            subscribe(NM, NM, NM, "StateChanged")
            subscribe(NM, NM, NM + ".Device", "StateChanged")
            for member in ("AccessPointAdded", "AccessPointRemoved"):
                subscribe(NM, NM, NM + ".Device.Wireless", member)
            if self.watch_nm_settings:
                for member in ("NewConnection", "ConnectionRemoved"):
                    subscribe(NM, NM, NM + ".Settings", member)
            else:
                for member in ("DeviceAdded", "DeviceRemoved"):
                    subscribe(NM, NM, NM, member)

    def unwatch(self):
        self._stop_watcher()

    def stop(self):
        self._stop_watcher(shutdown=True)

    def _stop_watcher(self, *, shutdown=False):
        with self._lock:
            if shutdown:
                self._stopped = True
            self._watch_generation += 1
            self._watch_callback = None
            watcher = self._watcher
            watch_cancel = self._watch_cancel
            cancellable = self.cancellable if shutdown else None
        if watch_cancel is not None:
            watch_cancel.cancel()
        if cancellable is not None:
            cancellable.cancel()
        if shutdown and watcher is not None and watcher is not threading.current_thread():
            watcher.join(0.5)
