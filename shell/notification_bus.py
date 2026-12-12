# SPDX-License-Identifier: GPL-2.0-or-later
"""A session-bus server on a dedicated GLib context; never call D-Bus from QML."""
import os
import queue
import threading
from concurrent.futures import Future
from math import ceil
from notification_store import Store

from notification_protocol import NAME, PATH, DBUS, XML, handle_method


class NotificationBus:
    def __init__(self, *, log=print, address=None):
        self.log = log
        self.address = os.environ.get("DBUS_SESSION_BUS_ADDRESS") if address is None else address
        self.snapshot = ([], {})
        self.on_snapshot = None
        self.commands = queue.Queue(maxsize=64)
        self._command_lock = threading.Lock()
        self.stopping = threading.Event()
        self.finished = threading.Event()
        self.active = False
        self.cancel = None
        self.context = None
        self.thread = None

    def start(self):
        if self.thread is None and not self.stopping.is_set():
            self.thread = threading.Thread(target=self.run, name="sklo-notifications", daemon=True)
            self.thread.start()

    def submit(self, command):
        with self._command_lock:
            context = self.context
            if context is None or not self.active or self.stopping.is_set():
                return False
            try:
                self.commands.put_nowait(command)
            except queue.Full:
                return False
        context.wakeup()
        return True

    def submit_clock(self, summary, body, *, acknowledge=False):
        receipt = Future() if acknowledge else None
        if not self.submit(("builtin-notify", summary, body, receipt)):
            return False
        return receipt if acknowledge else True

    def submit_calendar(self,body,callback):
        receipt=Future()
        if not self.submit(("calendar-notify","Календар",body,receipt,callback)):
            return False
        return receipt

    def submit_reminder(self, title, body, callback):
        receipt=Future()
        if not self.submit(("reminder-notify",title,body,receipt,callback)):
            return False
        return receipt

    def stop(self):
        self.stopping.set()
        if self.cancel is not None:
            self.cancel.cancel()
        context = self.context
        if context is not None:
            context.wakeup()
        # Called at shutdown only; never wait indefinitely for D-Bus.
        if self.thread is not None:
            self.thread.join(.4)

    def publish(self, snapshot):
        self.snapshot = snapshot
        callback = self.on_snapshot
        if callback is not None:
            callback()

    def publish_clock(self,store,sender,summary,body,receipt,callback=None):
        """One publication and one receipt; cancellation before start consumes neither."""
        if receipt is not None and not receipt.set_running_or_notify_cancel():return
        accepted=False
        try:
            store.notify(sender,0,"Календар" if callback is not None else "Годинник",summary,body,[],0,local_open=callback)
            accepted=True
        except ValueError:
            self.log("Годинник: сервер відхилив сповіщення")
        finally:
            if receipt is not None:receipt.set_result(accepted)

    def run(self):
        context = connection = registration = timer = None
        owns_name = False
        try:
            if not self.address:
                self.log("Сповіщення: немає адреси сесійної шини")
                return
            import gi
            gi.require_version("Gio", "2.0")
            from gi.repository import Gio, GLib
            context = GLib.MainContext.new()
            context.push_thread_default()
            self.context = context
            self.cancel = Gio.Cancellable.new()
            if self.stopping.is_set():
                return
            flags = (Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                     Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION)
            connection = Gio.DBusConnection.new_for_address_sync(
                self.address, flags, None, self.cancel)
            connection.set_exit_on_close(False)

            def emit(sender, name, ident, value):
                signature = "(us)" if name == "ActionInvoked" else "(uu)"
                try:
                    # Only the originating connection gets its content-free signals.
                    connection.emit_signal(sender, PATH, NAME, name,
                                           GLib.Variant(signature, (ident, value)))
                except GLib.Error:
                    pass

            store = Store(emit, clock=lambda: GLib.get_monotonic_time() / 1_000_000)

            def method(_connection, sender, _path, _interface, name, params, invocation):
                handle_method(store, GLib.Variant, sender, name, params, invocation)

            node = Gio.DBusNodeInfo.new_for_xml(XML)
            registration = connection.register_object(PATH, node.interfaces[0], method, None, None)
            if not registration:
                raise RuntimeError("register object")
            # DO_NOT_QUEUE, no REPLACE_EXISTING and no ALLOW_REPLACEMENT.
            reply = connection.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "RequestName",
                GLib.Variant("(su)", (NAME, 4)), GLib.VariantType.new("(u)"),
                Gio.DBusCallFlags.NO_AUTO_START, 2000, self.cancel)
            owns_name = reply.unpack()[0] == 1
            if not owns_name:
                self.log("Сповіщення: ім'я вже зайняте; власний сервер вимкнено")
                return

            self.active = True
            self.log("Сповіщення: сервер сесійної шини готовий")
            published = store.version
            deadline = None

            def deadline_reached(*_):
                nonlocal deadline, timer
                deadline = timer = None
                return False

            while not self.stopping.is_set() and not connection.is_closed():
                # Bound each drain so incoming D-Bus calls get a turn as well.
                for _ in range(self.commands.maxsize):
                    try:
                        command = self.commands.get_nowait()
                    except queue.Empty:
                        break
                    if command[0] == "clear":
                        for ident, revision in command[1]:
                            store.ui("dismiss", ident, revision)
                    elif command[0] in ("builtin-notify","calendar-notify"):
                        _,summary,body,receipt,*callbacks=command
                        self.publish_clock(store,connection.get_unique_name(),summary,body,receipt,
                                           callbacks[0] if callbacks else None)
                    elif command[0] == "reminder-notify":
                        _,title,body,receipt,callback=command
                        if not receipt.set_running_or_notify_cancel():continue
                        accepted=False
                        try:
                            store.notify(connection.get_unique_name(),0,"Нагадування",title,body,
                                ["done","Виконано","later","Через 1 год"] if callback is not None else [],0,local_action=callback)
                            accepted=True
                        except ValueError:
                            self.log("Нагадування: сервер відхилив сповіщення")
                        finally:receipt.set_result(accepted)
                    elif command[0] == "back-notify":
                        try:
                            store.notify(connection.get_unique_name(), 0, "SKLO Pad OS",
                                         command[1], command[2], [], 3000)
                        except ValueError:
                            self.log("Назад: сервер відхилив сповіщення")
                    else:
                        store.ui(*command)
                store.tick()
                if published != store.version:
                    self.publish(store.snapshot())
                    published = store.version

                next_deadline = store.next_deadline()
                if next_deadline != deadline:
                    if timer is not None:
                        timer.destroy()
                        timer = None
                    deadline = next_deadline
                    if deadline is not None:
                        ready = ceil(deadline * 1_000_000)
                        # Round up even if the multiplication rounded down.
                        if ready / 1_000_000 < deadline:
                            ready += 1
                        timer = GLib.timeout_source_new(0)
                        timer.set_ready_time(ready)
                        timer.set_callback(deadline_reached)
                        timer.attach(context)

                # submit() and stop() wake this wait even when no source is ready.
                context.iteration(self.commands.empty())
        except Exception:
            if not self.stopping.is_set():
                # No exception strings: they may contain untrusted message text.
                self.log("Сповіщення: сервер сесійної шини недоступний")
        finally:
            with self._command_lock:
                self.active = False
                self.context = None
            while not self.commands.empty():
                command = self.commands.get_nowait()
                if command[0] in ("builtin-notify","reminder-notify","calendar-notify") and command[3] is not None:
                    receipt=command[3]
                    if receipt.set_running_or_notify_cancel():receipt.set_result(False)
            try:
                if self.snapshot[0]:
                    self.publish(([], {}))
                if timer is not None:
                    timer.destroy()
                if connection is not None:
                    if registration:
                        connection.unregister_object(registration)
                    if not connection.is_closed():
                        if owns_name:
                            try:
                                connection.call_sync(DBUS, "/org/freedesktop/DBus", DBUS, "ReleaseName",
                                    GLib.Variant("(s)", (NAME,)), GLib.VariantType.new("(u)"),
                                    Gio.DBusCallFlags.NO_AUTO_START, 200, None)
                            except GLib.Error:
                                pass
                        connection.close_sync(None)
            except Exception:
                pass
            finally:
                if context is not None:
                    context.pop_thread_default()
                self.finished.set()
