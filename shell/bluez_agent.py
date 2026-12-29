# SPDX-License-Identifier: GPL-2.0-or-later
"""Temporary, device-scoped BlueZ Agent1 with a dedicated GLib context."""
import threading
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
        self.current={}
        self.callback=None
        self.timeout=None
        self.cancelled=False
        self.sequence=0
        self.cancel_hook=None

    def request(self,kind,message,callback=None):
        with self.lock:
            if self.cancelled or self.callback is not None:
                return False
            self.sequence+=1
            token=self.sequence
            self.current=dict(token=token,kind=kind,message=message)
            self.callback=callback
            if callback is not None:
                self.timeout=threading.Timer(45,self._resolve,args=(token,None))
                self.timeout.daemon=True
                self.timeout.start()
            return True

    def snapshot(self):
        with self.lock:
            return dict(self.current)

    def _clear(self):
        callback,self.callback=self.callback,None
        self.current={}
        if self.timeout is not None:
            self.timeout.cancel()
            self.timeout=None
        return callback

    def _resolve(self,token,answer):
        with self.lock:
            if self.current.get("token")!=token:
                return
            callback=self._clear()
        if callback is not None:
            callback(answer)

    def respond(self,token,accepted,value=""):
        self._resolve(token,(accepted,value) if accepted else None)

    def attach_cancel(self,hook):
        with self.lock:
            self.cancel_hook=hook
            cancelled=self.cancelled
        if cancelled:hook()

    def cancel(self):
        with self.lock:
            if self.cancelled:
                return
            self.cancelled=True
            callback=self._clear()
            hook=self.cancel_hook
        try:
            if callback is not None:
                callback(None)
        finally:
            if hook is not None:
                hook()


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
            self.thread.join(0.5)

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

    @staticmethod
    def _reject(invocation):
        invocation.return_dbus_error("org.bluez.Error.Rejected","Rejected")

    def _method(self,connection,sender,path,iface,method,params,invocation):
        try:
            if sender!=self.owner or path!=PATH or iface!=NAME+".Agent1":
                self._reject(invocation)
                return
            if method in ("Cancel","Release"):
                self.prompt.cancel()
                invocation.return_value(None)
                return
            args=params.unpack()
            if not args or args[0]!=self.device:
                self._reject(invocation)
                return
            if method=="RequestConfirmation":
                kind,message="confirm",f"Підтвердити код {args[1]:06d}?"
            elif method=="RequestAuthorization":
                kind,message="confirm","Дозволити спарювання?"
            elif method=="RequestPinCode":
                kind,message="pin","Введіть PIN пристрою"
            elif method=="RequestPasskey":
                kind,message="passkey","Введіть цифровий код (до 6 цифр)"
            elif method in ("DisplayPinCode","DisplayPasskey"):
                pin=str(args[1]) if method=="DisplayPinCode" else f"{args[1]:06d}"
                # DisplayPasskey updates are informational and need an immediate reply.
                self.prompt.request("display","Введіть на пристрої код: "+pin)
                invocation.return_value(None)
                return
            else:
                # AuthorizeService is outside the scope of the initiated Pair.
                self._reject(invocation)
                return
            if not self.prompt.request(kind,message,lambda answer:self._answer(method,invocation,answer)):
                self._reject(invocation)
        except Exception:
            self._reject(invocation)

    def _answer(self,method,invocation,answer):
        try:
            if not answer or not answer[0]:
                self._reject(invocation)
                return
            value=answer[1]
            response=None
            if method=="RequestPinCode":
                if not 1<=len(value.encode("utf-8"))<=16 or not value.isprintable():
                    self._reject(invocation)
                    return
                response=self.bus.GLib.Variant("(s)",(value,))
            elif method=="RequestPasskey":
                if not (1<=len(value)<=6 and value.isascii() and value.isdecimal()):
                    self._reject(invocation)
                    return
                response=self.bus.GLib.Variant("(u)",(int(value),))
            invocation.return_value(response)
        except Exception:
            self._reject(invocation)
