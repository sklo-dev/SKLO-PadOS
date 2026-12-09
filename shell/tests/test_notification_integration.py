# SPDX-License-Identifier: GPL-2.0-or-later
"""Opt-in-by-dependency isolated D-Bus and Qt/offscreen checks."""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
BUS_SCRIPT = r'''
import os, shutil, subprocess, time
import gi
gi.require_version("Gio","2.0")
from gi.repository import Gio, GLib
from notification_bus import NotificationBus, NAME, PATH, DBUS

logs=[]
server=NotificationBus(log=logs.append)
other=NotificationBus(log=logs.append)
server.start()
context=GLib.MainContext.default()
def wait(predicate, timeout=5):
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        while context.pending():
            context.iteration(False)
        if predicate(): return
        time.sleep(.025)
    raise AssertionError("timed out")

def connect():
    connection=Gio.DBusConnection.new_for_address_sync(os.environ["DBUS_SESSION_BUS_ADDRESS"],
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT|Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None,None)
    connection.set_exit_on_close(False)
    return connection

client=replacement=None
try:
    wait(lambda: server.active)
    other.start()
    wait(other.finished.is_set)
    assert not other.active and server.active
    assert any("вже зайняте" in log for log in logs)
    client=connect()
    signals=[]
    client.signal_subscribe(None,NAME,None,PATH,None,Gio.DBusSignalFlags.NONE,
        lambda c,s,p,i,m,v:signals.append((m,*v.unpack())))
    def call(method,signature=None,args=(),*,connection=None):
        p=GLib.Variant(signature,args) if signature else None
        return (connection or client).call_sync(NAME,PATH,NAME,method,p,None,
            Gio.DBusCallFlags.NO_AUTO_START,2000,None).unpack()
    def notify(replace=0, title="Literal <b>title</b>", timeout=0, hints=None, *, connection=None):
        return call("Notify","(susssasa{sv}i)",
            ("Test",replace,"file:///never-read",title,"<img src='private'>",
             ["default","Open","reply","Reply"],hints or {},timeout),connection=connection)[0]
    assert set(call("GetCapabilities")[0])=={"body","actions"}
    assert call("GetServerInformation")[-1]=="1.2"
    image=GLib.Variant("(iiibiiay)",(256,256,1024,True,8,4,bytes(256*256*4)))
    a=notify(hints={"image-data":image})
    wait(lambda:server.snapshot[1].get("id")==a)
    old=server.snapshot[1]["revision"]
    assert notify(a,"replacement")==a
    wait(lambda:server.snapshot[1].get("summary")=="replacement")
    row=server.snapshot[1]
    assert server.submit(("activate",a,old,"default"))
    assert server.submit(("activate",a,row["revision"],"default"))
    wait(lambda:("NotificationClosed",a,2) in signals)
    assert signals[:2]==[("ActionInvoked",a,"default"),("NotificationClosed",a,2)], signals
    b=notify()
    assert call("CloseNotification","(u)",(b,))==()
    wait(lambda:("NotificationClosed",b,3) in signals)
    c=notify(timeout=100)
    wait(lambda:("NotificationClosed",c,1) in signals and not server.snapshot[0])
    d=notify(timeout=-1)
    wait(lambda:server.snapshot[1].get("id")==d)
    wait(lambda:not server.snapshot[1], timeout=8)
    rows,banner=server.snapshot
    assert [row["id"] for row in rows]==[d]
    assert not any(signal[1]==d for signal in signals)
    assert server.submit(("activate",d,rows[0]["revision"],"reply"))
    wait(lambda:("NotificationClosed",d,2) in signals)
    assert signals[-2:]==[("ActionInvoked",d,"reply"),("NotificationClosed",d,2)], signals
    sender=connect()
    try:
        sender_name=sender.get_unique_name()
        orphan=notify(connection=sender)
        wait(lambda:server.snapshot[1].get("id")==orphan)
    finally:
        sender.close_sync(None)
    def sender_gone():
        return client.call_sync(DBUS,"/org/freedesktop/DBus",DBUS,"NameHasOwner",
            GLib.Variant("(s)",(sender_name,)),None,
            Gio.DBusCallFlags.NO_AUTO_START,2000,None).unpack()==(False,)
    wait(sender_gone)
    assert [row["id"] for row in server.snapshot[0]]==[orphan]
    revision=server.snapshot[0][0]["revision"]
    assert server.submit(("activate",orphan,revision,"default"))
    wait(lambda:server.snapshot==([],{}))
    assert server.active and set(call("GetCapabilities")[0])=={"body","actions"}
    while context.pending():
        context.iteration(False)
    assert not any(signal[1]==orphan for signal in signals)
    assert server.submit_clock("Таймер","Час вичерпано")
    wait(lambda:server.snapshot[1].get("summary")=="Таймер")
    rows,banner=server.snapshot
    builtin=next(row for row in rows if row["id"]==banner["id"])
    assert builtin["app"]=="Годинник" and builtin["body"]=="Час вичерпано"
    assert not builtin["actions"]
    assert server.submit(("dismiss",builtin["id"],builtin["revision"]))
    wait(lambda:server.snapshot==([],{}))
    receipt=server.submit_clock("Календар","Зустріч",acknowledge=True)
    assert receipt.result(timeout=2)
    wait(lambda:server.snapshot[1].get("summary")=="Календар")
    calendar=server.snapshot[1]
    assert calendar["body"]=="Зустріч"
    assert server.submit(("dismiss",calendar["id"],calendar["revision"]))
    wait(lambda:server.snapshot==([],{}))
    assert server.submit(("back-notify","Програму закрито примусово","Закрито всі вікна цього процесу."))
    wait(lambda:server.snapshot[1].get("summary")=="Програму закрито примусово")
    back=server.snapshot[1]
    assert back["app"]=="SKLO Pad OS" and back["body"]=="Закрито всі вікна цього процесу."
    assert server.submit(("dismiss",back["id"],back["revision"]))
    wait(lambda:server.snapshot==([],{}))
    # External client smoke when installed, in this isolated test bus only.
    if shutil.which("notify-send"):
        subprocess.run(["notify-send","--expire-time=0","017 external smoke","test"],
                       check=True,capture_output=True,timeout=5)
        wait(lambda:any(r["summary"]=="017 external smoke" for r in server.snapshot[0]))
    elif shutil.which("gdbus"):
        result=subprocess.run(["gdbus","call","--session","--dest",NAME,"--object-path",PATH,
                               "--method",NAME+".GetCapabilities"],capture_output=True,text=True,
                              check=True,timeout=5)
        assert "body" in result.stdout and "actions" in result.stdout
    server.stop()
    assert server.finished.is_set()
    replacement=NotificationBus(log=logs.append)
    replacement.start()
    wait(lambda: replacement.active)
    assert set(call("GetCapabilities")[0])=={"body","actions"}
    print("PASS isolated Gio session, image hint, signals, expiry, disconnected sender and name reacquisition")
finally:
    if replacement is not None: replacement.stop()
    other.stop()
    server.stop()
    if client is not None: client.close_sync(None)
assert server.finished.wait(2)
'''

QT_SCRIPT = r'''
from threading import Thread, get_ident

from PySide6.QtCore import QUrl, Qt, QPoint, QPointF, QCoreApplication, QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlExpression, qmlContext
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import isValid
from main import HERE, load_config
from settings_model import SettingsModel
from notification_store import Store
from notification_model import NotificationModel
from layer_surfaces import LayerSurfaces

app=QGuiApplication([])
view=QQuickView()
view.resize(768,1024)
controller=SettingsModel(view,fixture=True)
events=[]
store=Store(lambda *args:events.append(args))
class Fake:
    snapshot=store.snapshot()
    def publish(self,snapshot):
        self.snapshot=snapshot
        self.on_snapshot()
    def stop(self):
        assert self.on_snapshot is None
    def submit(self,cmd):
        if cmd[0]=="clear":
            for ident,rev in cmd[1]:store.ui("dismiss",ident,rev)
        else:store.ui(*cmd)
        self.publish(store.snapshot())
        return True
bus=Fake()
model=NotificationModel(bus,view)
live={"clock":"12:34","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
      "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
view.setInitialProperties({"settings":load_config(HERE/"config/shell.example.json"),"live":live,
    "settingsModel":controller,"notificationModel":model,"asyncAssets":False})
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready, view.errors()
root=view.rootObject()
view.show()
def check():
    QTest.qWait(70)
    assert not warnings,warnings
def notify(title="Notice",replaces=0):
    return store.notify(":1.1",replaces,"Chrome",title,"<b>literal</b>",["reply","Reply"],0)
def add(title="Notice"):
    ident=notify(title)
    bus.publish(store.snapshot())
    check()
    return ident
def items(parent):
    yield parent
    for child in parent.childItems():yield from items(child)
def named(parent,name):
    return [v for v in items(parent) if v.objectName()==name and v.isVisible()]
def click(item):
    p=item.mapToItem(root,QPointF(item.width()/2,item.height()/2))
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(p.x()),round(p.y())))
    check()
layers=None
try:
    check()
    assert not named(root,"notificationBanner")
    a=notify("Earlier title")
    first=store.snapshot()
    assert notify("<b>Title</b>",replaces=a)==a
    latest=store.snapshot()
    requests=[]
    updates=[]
    def on_request():
        requests.append(get_ident())
    def on_update():
        updates.append((get_ident(),model.banner["summary"]))
    model._refresh_requested.connect(on_request,Qt.ConnectionType.DirectConnection)
    model.changed.connect(on_update,Qt.ConnectionType.DirectConnection)
    def publish_burst():
        bus.publish(first)
        bus.publish(latest)
    thread=Thread(target=publish_burst)
    thread.start()
    thread.join(2)
    assert not thread.is_alive() and thread.ident!=get_ident()
    assert requests==[thread.ident] and updates==[] and model.items==[]
    check()
    assert updates==[(get_ident(),"<b>Title</b>")]
    model._refresh_requested.disconnect(on_request)
    model.changed.disconnect(on_update)
    assert named(root,"notificationBanner")
    body=named(root,"notificationBody")[0]
    assert body.property("text")=="<b>literal</b>"
    fmt=QQmlExpression(qmlContext(body),body,"textFormat === Text.PlainText")
    assert fmt.evaluate()==(True,False), fmt.error().toString()
    click(named(root,"notificationBanner")[0])
    assert events[-2:]==[(":1.1","ActionInvoked",a,"default"),(":1.1","NotificationClosed",a,2)]
    a=add()
    b=add("Second")
    assert model.banner["id"]==a
    root.setProperty("shadeOpen",True)
    check()
    assert not named(root,"notificationBanner")
    assert len(named(root,"notificationCard"))>=1
    assert model.items[0]["id"]==b
    click(named(root,"notificationDismiss")[0])
    assert events[-1]==(":1.1","NotificationClosed",b,2)
    click(named(root,"notificationCard")[0])
    assert events[-2:]==[(":1.1","ActionInvoked",a,"default"),(":1.1","NotificationClosed",a,2)]
    assert not root.property("shadeOpen")
    a=add("Reply to me")
    root.setProperty("shadeOpen",True)
    check()
    click(named(root,"notificationAction-reply")[0])
    assert events[-2:]==[(":1.1","ActionInvoked",a,"reply"),(":1.1","NotificationClosed",a,2)]
    assert not root.property("shadeOpen")
    c=add("Clear me")
    root.setProperty("shadeOpen",True)
    check()
    click(named(root,"notificationClear")[0])
    assert events[-1]==(":1.1","NotificationClosed",c,2)
    assert model.items==[]
    assert named(root,"shadeNotifications")
    root.setProperty("shadeOpen",False)
    check()
    a=add()
    banner=named(root,"notificationBanner")[0]
    p=banner.mapToItem(root,QPointF(300,100))
    start=QPoint(round(p.x()),round(p.y()))
    end=QPoint(start.x(),start.y()-60)
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,start)
    QTest.mouseMove(view,end)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,end)
    check()
    assert events[-1]==(":1.1","NotificationClosed",a,2)
    assert not model.items
    layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml")
    check()
    assert set(layers.windows)=={"status"}
    a=add()
    check()
    assert set(layers.windows)=={"status","banner"}
    window=layers.windows["banner"]
    assert window.isVisible() and window.flags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert window.property("reservedHeight")==-1
    assert window.width()==round(672*window.property("unit"))
    assert window.height()==round(144*window.property("unit"))
    card=named(window.contentItem(),"notificationBanner")[0]
    assert card.mapToItem(window.contentItem(),QPointF(0,0))==QPointF(0,0)
    assert not named(root,"notificationBanner")
    model.dismiss(a,model.banner["revision"])
    check()
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    assert set(layers.windows)=={"status"} and not isValid(window)
    print("PASS cross-thread coalescing, plain text, tap, swipe, shade, clear and lazy banner surface")
finally:
    model.stop()
    if layers:layers.close()
    controller.stop()
    view.close()
'''


class Integration(unittest.TestCase):
    def test_isolated_session_bus(self):
        if not (shutil.which("dbus-run-session") and shutil.which("dbus-daemon")):
            self.skipTest("Потрібні dbus-daemon і dbus-run-session")
        if not importlib.util.find_spec("gi"):
            self.skipTest("Потрібний PyGObject/Gio")
        try:
            import gi
            gi.require_version("Gio","2.0")
            from gi.repository import Gio
        except (ImportError, ValueError):
            self.skipTest("Потрібний Gio typelib")
        result=subprocess.run(["dbus-run-session","--",sys.executable,"-B","-c",BUS_SCRIPT],
            cwd=SHELL,capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    @unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
    def test_offscreen_qml_and_lazy_banner(self):
        result=subprocess.run([sys.executable,"-B","-c",QT_SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                 "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
