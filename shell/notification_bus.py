# SPDX-License-Identifier: GPL-2.0-or-later
"""A session-bus server on a dedicated GLib context; never call D-Bus from QML."""
import os
import queue
import threading
from notification_store import Store

from notification_protocol import NAME, PATH, DBUS, XML, handle_method


class NotificationBus:
    def __init__(self, *, log=print, address=None):
        self.log = log
        self.address = os.environ.get("DBUS_SESSION_BUS_ADDRESS") if address is None else address
        self.snapshot = ([], {})
        self.commands = queue.Queue(maxsize=64)
        self.stopping = threading.Event()
        self.finished = threading.Event()
        self.active = False
        self.cancel = None
        self.thread = None

    def start(self):
        if self.thread is None and not self.stopping.is_set():
            self.thread = threading.Thread(target=self.run, name="sklo-notifications", daemon=True)
            self.thread.start()

    def submit(self, command):
        if not self.active or self.stopping.is_set():
            return False
        try:
            self.commands.put_nowait(command)
            return True
        except queue.Full:
            return False

    def stop(self):
        self.stopping.set()
        if self.cancel is not None:
            self.cancel.cancel()
        # Called at shutdown only; never wait indefinitely for D-Bus.
        if self.thread is not None:
            self.thread.join(.4)

    def run(self):
        context = connection = registration = timer = None
        try:
            if not self.address:
                self.log("Сповіщення: немає адреси сесійної шини")
                return
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
            context = GLib.MainContext.new()
            context.push_thread_default()
            self.cancel = Gio.Cancellable.new()
            if self.stopping.is_set():
                return
            flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                     Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
            connection = Gio.DBusConnection.new_for_address_sync(
                self.address, flags, None, self.cancel)
            connection.set_exit_on_close(False)
            loop = GLib.MainLoop.new(context, False)

            def emit(sender, name, ident, value):
                signature = "(us)" if name == "ActionInvoked" else "(uu)"
                try:
                    # Only the originating connection gets its content-free signals.
                    connection.emit_signal(sender, PATH, NAME, name,
                                           GLib.Variant(signature, (ident, value)))
                except GLib.Error:
                    pass

            store = Store(emit)
            published = -1

            def publish():
                nonlocal published
                if published != store.version:
                    self.snapshot = store.snapshot()
                    published = store.version

            def method(_connection, sender, _path, _interface, name, params, invocation):
                try:
                    handle_method(store, GLib.Variant, sender, name, params, invocation)
                finally:
                    publish()

            node = Gio.DBusNodeInfo.new_for_xml(XML)
            registration = connection.register_object(PATH, node.interfaces[0], method, None, None)
            if not registration:
                raise RuntimeError("register object")
            # DO_NOT_QUEUE, no REPLACE_EXISTING and no ALLOW_REPLACEMENT.
            reply = connection.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "RequestName",
                GLib.Variant("(su)", (NAME, 4)), GLib.VariantType.new("(u)"),
                Gio.DBusCallFlags.NO_AUTO_START, 2000, self.cancel)
            if reply.unpack()[0] != 1:
                self.log("Сповіщення: ім'я вже зайняте; власний сервер вимкнено")
                return

            def tick(*_):
                if self.stopping.is_set() or connection.is_closed():
                    loop.quit()
                    return False
                try:
                    # Bounded mailbox from the GUI, only this thread owns Store.
                    for _ in range(64):
                        try:
                            command = self.commands.get_nowait()
                        except queue.Empty:
                            break
                        if command[0] == "clear":
                            for ident, revision in command[1]:
                                store.ui("dismiss", ident, revision)
                        else:
                            store.ui(*command)
                    store.tick()
                    publish()
                except Exception:
                    self.log("Сповіщення: внутрішня помилка; сервер зупинено")
                    loop.quit()
                    return False
                return True

            timer = GLib.timeout_source_new(200)
            timer.set_callback(tick)
            timer.attach(context)
            self.active = True
            self.log("Сповіщення: сервер сесійної шини готовий")
            if not self.stopping.is_set():
                loop.run()
        except Exception:
            if not self.stopping.is_set():
                # No exception strings: they may contain untrusted message text.
                self.log("Сповіщення: сервер сесійної шини недоступний")
        finally:
            self.active = False
            self.snapshot = ([], {})
            try:
                if timer is not None:
                    timer.destroy()
                if connection is not None:
                    if registration:
                        connection.unregister_object(registration)
                    if not connection.is_closed():
                        connection.close_sync(None)
            except Exception:
                pass
            finally:
                if context is not None:
                    context.pop_thread_default()
                self.finished.set()
