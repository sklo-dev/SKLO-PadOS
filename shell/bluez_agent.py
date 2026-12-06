# SPDX-License-Identifier: GPL-2.0-or-later
"""Temporary, device-scoped BlueZ Agent1 with a dedicated GLib context."""
import threading
import time
from dbus_adapter import BusError

NAME="org.bluez"
PATH="/sklo/pad/agent"
MANAGER="org.bluez.AgentManager1"
XML="""<node><interface name="org.bluez.Agent1">
<method name="Release"/>
<method name="RequestPinCode"><arg type="o" direction="in"/><arg type="s" direction="out"/></method>
<method name="DisplayPinCode"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="RequestPasskey"><arg type="o" direction="in"/><arg type="u" direction="out"/></method>
<method name="DisplayPasskey"><arg type="o" direction="in"/><arg type="u" direction="in"/><arg type="q" direction="in"/></method>
<method name="RequestConfirmation"><arg type="o" direction="in"/><arg type="u" direction="in"/></method>
<method name="RequestAuthorization"><arg type="o" direction="in"/></method>
<method name="AuthorizeService"><arg type="o" direction="in"/><arg type="s" direction="in"/></method>
<method name="Cancel"/></interface></node>"""


class PairingPrompt:
    """Only one pending prompt; UI answers never enter the process arguments."""
    def __init__(self):
        self.lock=threading.Lock()
        self.event=threading.Event()
        self.current={}
        self.answer=None
        self.cancelled=False
        self.sequence=0
        self.cancel_hook=None

    def request(self,kind,message,wait=True):
        with self.lock:
            if self.cancelled:
                return None
            self.sequence+=1
            self.event.clear()
            self.answer=None
            self.current=dict(token=self.sequence,kind=kind,message=message)
        if not wait:
            return True
        self.event.wait(45)
        with self.lock:
            answer=self.answer
            self.current={}
            self.answer=None
            return answer

    def snapshot(self):
        with self.lock:
            return dict(self.current)

    def respond(self,token,accepted,value=""):
        with self.lock:
            if self.current.get("token")!=token:
                return
            self.answer=(bool(accepted),value)
            self.current={}
            self.event.set()

    def attach_cancel(self,hook):
        with self.lock:
            self.cancel_hook=hook
            cancelled=self.cancelled
        if cancelled:hook()

    def cancel(self):
        with self.lock:
            self.cancelled=True
            self.current={}
            self.answer=None
            self.event.set()
            hook=self.cancel_hook
        if hook is not None:hook()


class PairingAgent:
    def __init__(self,bus,device,prompt):
        self.bus,self.device,self.prompt=bus,device,prompt
        self.ready=threading.Event()
        self.stop=threading.Event()
        self.registration=0
        self.thread=None
        self.owner=None
        self.context=None
        self.cancellable=None

    def __enter__(self):
        self.cancellable=self.bus.Gio.Cancellable.new()
        self.prompt.attach_cancel(self.cancellable.cancel)
        self.owner=self.bus.call("org.freedesktop.DBus","/org/freedesktop/DBus",
                        "org.freedesktop.DBus","GetNameOwner","s",(NAME,))[0]
        self.thread=threading.Thread(target=self._serve,name="sklo-bluez-agent",daemon=True)
        self.thread.start()
        try:
            if not self.ready.wait(3) or not self.registration:
                raise BusError("Агент спарювання недоступний")
            self.bus.call(NAME,"/org/bluez",MANAGER,"RegisterAgent","os",(PATH,"KeyboardDisplay"))
            return self
        except Exception:
            self._stop()
            raise

    def __exit__(self,*exc):
        self.prompt.cancel()
        try:
            self.bus.begin(4)
            self.bus.call(NAME,"/org/bluez",MANAGER,"UnregisterAgent","o",(PATH,))
        except BusError:
            pass
        finally:
            self._stop()

    def _stop(self):
        self.prompt.cancel()
        self.stop.set()
        if self.context is not None:
            self.context.wakeup()
        if self.thread is not None:
            self.thread.join(4)

    def _serve(self):
        glib,gio=self.bus.GLib,self.bus.Gio
        self.context=glib.MainContext.new()
        self.context.push_thread_default()
        try:
            node=gio.DBusNodeInfo.new_for_xml(XML)
            self.registration=self.bus.connection.register_object(PATH,node.interfaces[0],self._method,None,None)
            self.ready.set()
            while not self.stop.is_set():
                self.context.iteration(True)
        except Exception:
            self.ready.set()
        finally:
            if self.registration:
                self.bus.connection.unregister_object(self.registration)
            self.context.pop_thread_default()

    def _method(self,connection,sender,path,iface,method,params,invocation):
        def reject():
            invocation.return_dbus_error("org.bluez.Error.Rejected","Rejected")
        if sender!=self.owner or path!=PATH or iface!=NAME+".Agent1":
            reject()
            return
        glib=self.bus.GLib
        args=params.unpack()
        if method in ("Cancel","Release"):
            self.prompt.cancel()
            invocation.return_value(None)
            return
        if not args or args[0]!=self.device:
            reject()
            return
        # The user initiated Pair on precisely this device. No blanket
        # authorization of unrelated incoming connections or services.
        if method=="RequestConfirmation":
            answer=self.prompt.request("confirm",f"Підтвердити код {args[1]:06d}?")
        elif method=="RequestAuthorization":
            answer=self.prompt.request("confirm","Дозволити спарювання?")
        elif method=="RequestPinCode":
            answer=self.prompt.request("pin","Введіть PIN пристрою")
        elif method=="RequestPasskey":
            answer=self.prompt.request("passkey","Введіть цифровий код (до 6 цифр)")
        elif method in ("DisplayPinCode","DisplayPasskey"):
            pin=str(args[1]) if method=="DisplayPinCode" else f"{args[1]:06d}"
            self.prompt.request("display","Введіть на пристрої код: "+pin,wait=False)
            invocation.return_value(None)
            return
        else:
            reject()
            return
        if not answer or not answer[0]:
            reject()
            return
        value=answer[1]
        if method=="RequestPinCode":
            if not 1<=len(value)<=16 or not value.isprintable():
                reject()
                return
            invocation.return_value(glib.Variant("(s)",(value,)))
        elif method=="RequestPasskey":
            if not (1<=len(value)<=6 and value.isascii() and value.isdecimal()):
                reject()
                return
            invocation.return_value(glib.Variant("(u)",(int(value),)))
        else:
            invocation.return_value(None)
