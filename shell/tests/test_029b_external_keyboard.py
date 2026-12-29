# SPDX-License-Identifier: GPL-2.0-or-later
"""Synthetic IPC and offscreen QML; never connect to the real compositor."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from external_keyboard import decode_message, encode_command, layout_purpose
from main import ConfigError, validate_config
from window_observer import external_focus_target


FAKE = r'''
import json, socket, sys, time
s = socket.socket(socket.AF_UNIX)
s.connect(sys.argv[-1])
def send(obj):
    s.sendall(json.dumps(obj,separators=(",",":")).encode()+b"\n")
def state(serial,epoch,purpose,active=True):
    send(dict(v=3,type="state",serial=serial,epoch=epoch,active=active,purpose=purpose,
              hint=0,surrounding=purpose==5,length=3 if purpose==5 else 0,
              cursor=3 if purpose==5 else 0,anchor=3 if purpose==5 else 0,
              activation_ns=time.clock_gettime_ns(time.CLOCK_BOOTTIME) if active else 0))
send(dict(v=3,type="ready"))
state(1,1,5)
with s.makefile("rb") as stream:
    focus=None
    def receive():
        global focus
        while True:
            msg=json.loads(stream.readline())
            if msg["op"]=="focus":
                focus=msg
                continue
            assert msg["op"] in ("text","key")
            assert all(msg[k]==focus[k] for k in ("generation","con","pid","app"))
            send(dict(v=3,type="check",ticket=msg["ticket"]))
            allow=json.loads(stream.readline())
            assert allow["op"]=="allow"
            assert all(allow[k]==msg[k] for k in ("ticket","epoch","serial","active","generation","con","pid","app"))
            if msg["epoch"]==2:time.sleep(.12)
            send(dict(v=3,type="accepted",ticket=msg["ticket"]))
            return msg
    # Burst through actual Unix IPC, each edit advances the IM serial.
    serial=1
    # Hold/drag in the actual QML layer after hide/reopen: arrow keys,
    # never the space character or modifiers.
    for name,count in (("→",2),("←",1)):
        cmd=receive()
        assert cmd["epoch"]==1 and cmd["serial"]==serial and cmd["repeat"]==count
        assert cmd["op"]=="key" and bytes.fromhex(cmd["hex"]).decode()==name and cmd["mods"]==0
    cmd=receive()
    assert cmd["epoch"]==1 and cmd["serial"]==serial
    assert cmd["op"]=="text" and bytes.fromhex(cmd["hex"]).decode()==" " and cmd["mods"]==0
    for char in "абвгдеєжзийклмноп":
        cmd=receive()
        assert cmd["epoch"]==1 and cmd["serial"]==serial
        assert cmd["op"]=="text" and bytes.fromhex(cmd["hex"]).decode()==char
        serial+=1
        time.sleep(.025) # asynchronous ordinary IM feedback
        state(serial,1,5)
    count=0
    while True:
        first=receive()
        assert first["epoch"]==1 and first["serial"]==serial and first["active"]==1
        if first["op"]=="key" and first["hex"]==b"Backspace".hex():
            count+=1
            continue
        assert first["op"]=="text" and first["hex"]=="ї".encode().hex() and first["mods"]==0
        assert count>=2
        break
    state(serial+1,2,8)
    for name in ("→","←"):
        cmd=receive()
        assert cmd["epoch"]==2 and cmd["serial"]==serial+1
        assert cmd["op"]=="key" and bytes.fromhex(cmd["hex"]).decode()==name and cmd["mods"]==0
    second=receive()
    assert second["epoch"]==2 and second["serial"]==serial+1 and second["active"]==1
    assert second["op"]=="text" and second["hex"]=="fixture-secret".encode().hex() and second["mods"]==0
    state(serial+2,3,9)
    cmd=receive()
    assert cmd["epoch"]==3 and cmd["serial"]==serial+2
    assert cmd["op"]=="key" and bytes.fromhex(cmd["hex"]).decode()=="←" and cmd["mods"]==0
    # Wait until QML releases the pad and explicitly hides it.
    while True:
        focus=json.loads(stream.readline())
        assert focus["op"]=="focus"
        if not focus["con"]:break
    sys.exit(17)
'''

QML_TEST = r'''
import sys,tempfile,time
from pathlib import Path
from PySide6.QtCore import QUrl,Qt,QPointF,QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from external_keyboard import ExternalKeyboard
from keyboard_bridge import attach_keyboard
from layer_surfaces import LayerSurfaces
from main import HERE,load_config
from settings_model import SettingsModel
from window_observer import WindowObserver
from sway_ipc import OSK_TICK,OSK_EXTERNAL_FOCUS
from types import SimpleNamespace
class InlineExecutor:
    def submit(self,fn,*args): fn(*args)
def tree(name):
    return {"type":"root","nodes":[{"type":"workspace","name":name,"nodes":[
        {"type":"con","id":9,"focused":True,"app_id":"google-chrome","pid":999999}]}]}
app=QGuiApplication([])
view=QQuickView()
view.resize(768,1024)
bridge=attach_keyboard(view)
settings=SettingsModel(view,fixture=True)
logs=[]
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
def wait(predicate):
    end=time.monotonic()+3
    while not predicate() and time.monotonic()<end:
        QTest.qWait(20)
    assert predicate(), (logs,warnings)
def items(parent):
    yield parent
    for child in parent.childItems():yield from items(child)
def find(window,name,pred=lambda i:True):
    return next(i for i in items(window.contentItem()) if i.objectName()==name and pred(i))
def center(key):
    point=key.mapToScene(key.boundingRect().center())
    return QPoint(round(point.x()),round(point.y()))
def tap_key(window,key):
    QTest.mouseClick(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center(key))
def gesture(window,helper,offsets,*,numeric_pin=False):
    panel=find(window,"shellKeyboard")
    area=find(window,"shellKeyArea")
    pad=find(window,"shellTrackpad")
    space=find(window,"shellKey",lambda i:i.property("actionKey")=="trackpad" if numeric_pin
               else i.property("actionKey")=="text" and i.property("label")=="")
    point=center(space)
    QTest.mousePress(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    wait(lambda:panel.property("trackpadActive"))
    assert area.opacity()==0 and pad.isVisible() and pad.height()>panel.height()*.9
    origin=space.mapToItem(panel,space.boundingRect().center())
    def drag_point(x,y):
        pos=panel.mapToScene(origin+QPointF(x,y))
        return QPoint(round(pos.x()),round(pos.y()))
    for x,y in offsets:
        before=helper._ticket
        QTest.mouseMove(window,drag_point(x,y))
        # Wait for each move's fresh check/allow and delivery before moving again.
        wait(lambda:helper._ticket>before and helper._pending is None and
             not helper._queue and not helper._drain_timer.isActive())
        assert helper.visible and panel.property("trackpadActive")
    QTest.mouseRelease(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,drag_point(*offsets[-1]))
    assert not panel.property("trackpadActive") and area.opacity()==1 and not pad.isVisible()
with tempfile.TemporaryDirectory() as tmp:
    helper=ExternalKeyboard(view,runtime=tmp,argv=(sys.executable,"-B","-c",sys.argv[1]),log=logs.append,retry_ms=50)
    view.setInitialProperties({"settings":load_config(HERE/"tests/legacy-shell.json"),"keyboardBridge":bridge,
        "externalKeyboard":helper,"settingsModel":settings,"asyncAssets":False,"screenName":"home",
        "live":{"clock":"12:34","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
                "wifi":{"state":"up","arcs":3},"bluetooth":"on"}})
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    view.show()
    layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml",log=logs.append)
    try:
        assert layers.enabled
        assert helper.start()
        wait(lambda:helper.ready)
        assert helper.purpose=="url" and not helper.visible
        helper.toggle()
        assert not helper.visible, "home must not accept global input"
        root.setProperty("homeWorkspace",False)
        helper.set_allowed(True)
        launcher=SimpleNamespace(clock=time.monotonic,checked_tree=lambda:tree("дім"))
        observer=WindowObserver(launcher,InlineExecutor(),SimpleNamespace(),None,view,external_keyboard=helper)
        observer.shortcut_requested(OSK_TICK,time.monotonic())
        wait(lambda:observer.external_pending is None)
        assert not helper.visible, "fresh focus check must reject Home"
        launcher.checked_tree=lambda:tree("Chrome")
        observer.shortcut_requested(OSK_TICK,time.monotonic())
        observer.shortcut_requested(OSK_EXTERNAL_FOCUS,time.monotonic())
        QTest.qWait(30)
        assert not helper.visible, "stale focus confirmation"
        observer.shortcut_requested(OSK_TICK,time.monotonic())
        wait(lambda:"keyboard" in layers.windows)
        window=layers.windows["keyboard"]
        wait(lambda:window.isVisible())
        panel=find(window,"shellKeyboard")
        assert window.property("reservedHeight")==round(panel.height()*window.property("unit"))
        assert abs(panel.width()*window.property("unit")-window.width())<=1
        assert window.flags() & Qt.WindowType.WindowDoesNotAcceptFocus
        wait(lambda:any(i.objectName()=="shellKey" and i.property("label")=="ї" for i in items(window.contentItem())))
        # Exercise the actual hide button, destroy the surface and reopen
        # with Menu while the same IM field is still active (no new activate).
        tap_key(window,find(window,"shellKey",lambda i:i.property("actionKey")=="hide"))
        wait(lambda:not helper.visible and "keyboard" not in layers.windows)
        observer.shortcut_requested(OSK_TICK,time.monotonic())
        wait(lambda:"keyboard" in layers.windows)
        window=layers.windows["keyboard"]
        wait(lambda:window.isVisible())
        # Drag beyond the space row across the full pad. URL has no up/down.
        gesture(window,helper,[(40,-100),(12,-100)])
        before=helper._ticket
        tap_key(window,find(window,"shellKey",lambda i:i.property("actionKey")=="text" and i.property("label")==""))
        wait(lambda:helper._ticket==before+1 and helper._pending is None and not helper._drain_timer.isActive())
        key=find(window,"shellKey",lambda i:i.property("label")=="ї")
        # All 17 commands fit (one in flight + 16 waiting). The next
        # press is refused visibly, with no text in logs.
        for char in "абвгдеєжзийклмноп":
            assert helper.send("text",char)
        assert not helper.send("text","x")
        assert helper.inputBusy and len(helper._queue)==16
        wait(lambda:any(i.objectName()=="externalInputBusy" and i.isVisible() for i in items(window.contentItem())))
        wait(lambda:helper._pending is None and not helper._queue and helper._state["serial"]==18)
        assert helper.visible
        QTest.qWait(180)
        back=next(i for i in items(window.contentItem()) if i.objectName()=="shellKey" and i.property("actionKey")=="backspace")
        back_point=back.mapToScene(QPointF(back.width()/2,back.height()/2))
        pos=QPoint(round(back_point.x()),round(back_point.y()))
        QTest.mousePress(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        QTest.qWait(720)
        QTest.mouseRelease(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        # Wait for the last repeat including the bounded FIFO.
        wait(lambda:helper._pending is None and not helper._queue)
        assert helper.visible
        point=key.mapToScene(QPointF(key.width()/2,key.height()/2))
        QTest.mouseClick(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(point.x()),round(point.y())))
        wait(lambda:helper.purpose=="password" and not helper.visible)
        wait(lambda:"keyboard" not in layers.windows)
        observer.shortcut_requested(OSK_TICK,time.monotonic())
        wait(lambda:"keyboard" in layers.windows)
        window=layers.windows["keyboard"]
        panel=next(i for i in items(window.contentItem()) if i.objectName()=="shellKeyboard")
        assert panel.property("language")=="en"
        gesture(window,helper,[(20,-80),(-2,-80)])
        assert not helper.send("text","fixture-secret",True,False)
        assert helper.send("text","fixture-secret",False,False)
        assert not helper.send("text","x",False,False)
        wait(lambda:any(i.objectName()=="externalInputBusy" and i.isVisible() for i in items(window.contentItem())))
        wait(lambda:helper.purpose=="pin" and "keyboard" not in layers.windows)
        observer.shortcut_requested(OSK_TICK,time.monotonic())
        wait(lambda:"keyboard" in layers.windows)
        window=layers.windows["keyboard"]
        wait(lambda:window.isVisible())
        before=helper._ticket
        tap_key(window,find(window,"shellKey",lambda i:i.property("actionKey")=="trackpad"))
        assert helper._ticket==before # numeric PIN cursor key never inserts text
        gesture(window,helper,[(-20,-80)],numeric_pin=True)
        tap_key(window,find(window,"shellKey",lambda i:i.property("actionKey")=="hide"))
        wait(lambda:helper.ready and helper.purpose=="url")
        assert not helper.visible
        assert any("завершився" in line for line in logs)
        assert not any("fixture-secret" in line or "ї"==line for line in logs)
        helper.set_allowed(False)
        helper.toggle()
        assert not helper.visible
        assert not warnings,warnings
    finally:
        helper.stop()
        layers.close()
        settings.stop()
        view.close()
    conflict=ExternalKeyboard(view,runtime=tmp,argv=(sys.executable,"-B","-c","raise SystemExit(42)"),log=logs.append,retry_ms=50)
    try:
        assert conflict.start()
        wait(lambda:conflict._conflict)
        QTest.qWait(200)
        assert not conflict._retry.isActive() and not conflict.ready
    finally:
        conflict.stop()
'''


# Real socket, delayed authorization request for an inactive input method.
# The fake helper waits for the focus revoke before asking about old input.
FAKE_DELAY = r'''
import json,socket,sys
s=socket.socket(socket.AF_UNIX)
s.settimeout(5)
s.connect(sys.argv[-1])
def send(**obj):
    s.sendall(json.dumps(dict(v=3,**obj),separators=(",",":")).encode()+b"\n")
def state(serial,epoch,active,purpose=0):
    send(type="state",serial=serial,epoch=epoch,active=active,purpose=purpose,
         hint=0,surrounding=False,length=0,cursor=0,anchor=0,activation_ns=0)
send(type="ready")
state(0,0,False)
with s.makefile("rb") as stream:
    def read():return json.loads(stream.readline())
    a=read()
    assert a["op"]=="focus" and a["con"]==11
    first=read()
    assert first["op"]=="text" and first["active"]==0 and first["con"]==11
    assert first["generation"]==a["generation"]
    revoked=read()
    assert revoked["op"]=="focus" and revoked["con"]==0 and revoked["generation"]>a["generation"]
    send(type="check",ticket=first["ticket"])
    b=read()
    assert b["op"]=="focus" and b["con"]==12 and b["generation"]>revoked["generation"]
    second=read()
    assert second["op"]=="text" and second["con"]==12 and second["active"]==0
    send(type="check",ticket=second["ticket"])
    allow=read()
    assert allow["op"]=="allow" and all(allow[k]==second[k] for k in
        ("ticket","epoch","serial","active","generation","con","pid","app"))
    send(type="accepted",ticket=second["ticket"])
    state(1,1,True,5)
    while stream.readline():pass
'''

DELAY_TEST = r'''
import sys,tempfile,time
from types import SimpleNamespace
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from external_keyboard import ExternalKeyboard
from window_observer import WindowObserver,external_focus_details
app=QGuiApplication([])
class Executor:
    def submit(self,fn,*args):fn(*args)
def tree(con):
    return {"type":"root","nodes":[{"type":"workspace","name":"external","nodes":[
        {"type":"con","id":con,"focused":True,"app_id":"a" if con==11 else "b","pid":con+100}]}]}
def wait(pred):
    end=time.monotonic()+3
    while not pred() and time.monotonic()<end:QTest.qWait(10)
    assert pred()
with tempfile.TemporaryDirectory() as tmp:
    helper=ExternalKeyboard(runtime=tmp,argv=(sys.executable,"-B","-c",sys.argv[1]),retry_ms=5000)
    current=[11]
    launcher=SimpleNamespace(clock=time.monotonic,checked_tree=lambda:tree(current[0]))
    observer=WindowObserver(launcher,Executor(),SimpleNamespace(),None,external_keyboard=helper)
    try:
        assert helper.start()
        wait(lambda:helper.ready)
        helper.set_allowed(True)
        observer.external_focus_observed(("focus",external_focus_details(tree(11))[0]))
        observer.request_external_toggle(None)
        wait(lambda:helper.visible)
        assert helper.send("text","x")
        # A is gone while the command remains pending inside IPC.
        current[0]=12
        observer.external_focus_observed(("focus",external_focus_details(tree(12))[0]))
        assert not helper.visible and helper._pending is None
        QTest.qWait(100)
        observer.request_external_toggle(None)
        wait(lambda:helper.visible)
        assert helper.send("text","y")
        wait(lambda:helper.purpose=="url") # fake helper verified no allow for A
        assert not helper.visible
    finally:
        observer.stopped=True
        helper.stop()
'''


class ExternalKeyboardTests(unittest.TestCase):
    def test_delayed_ipc_no_delivery_to_other_inactive_window(self):
        result=subprocess.run([sys.executable,"-B","-c",DELAY_TEST,FAKE_DELAY],cwd=HERE,
                              env=dict(os.environ,QT_QPA_PLATFORM="offscreen",QT_QUICK_BACKEND="software"),
                              capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_029zh3_trackpad_stops_both_axes_after_refusal(self):
        # Actual KeyboardPanel.qml, with a deterministic controller which
        # records even refused calls. No helper or real external input.
        script=r"""
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlEngine, QQmlComponent
from pathlib import Path
app=QGuiApplication([])
engine=QQmlEngine()
component=QQmlComponent(engine)
component.setData(b'''
import QtQuick
import "qml"
KeyboardPanel {
    id: panel
    width: 768
    theme: QtObject { function colorFor(name) { return "#777777" } }
    typeface: "sans-serif"
    purpose: "terminal"
    externalController: QtObject {
        property bool visible: true
        property bool inputBusy: false
        property string textLanguage: "en"
        property string terminalLanguage: "en"
        property var calls: []
        property int acceptCount: 0
        signal contextChanged()
        function suppress_touch() {}
        function send(action, value, ctrl, alt, repeat) {
            calls.push([action,value,ctrl,alt,repeat])
            return calls.length <= acceptCount
        }
    }
    function runTest(accepted) {
        externalController.calls=[]
        externalController.acceptCount=accepted
        startTrackpad(0,0)
        moveTrackpad(36,28)
        finishTrackpad()
        return JSON.stringify(externalController.calls)
    }
}
''',QUrl.fromLocalFile(str(Path.cwd()/"fixture.qml")))
assert component.isReady(),component.errors()
panel=component.create()
assert panel is not None,component.errors()
import json
right=["cursor","→",False,False,2]
down=["cursor","↓",False,False,1]
assert json.loads(panel.runTest(0))==[right],panel.runTest(0)
assert json.loads(panel.runTest(1))==[right,down],panel.runTest(1)
assert json.loads(panel.runTest(3))==[right,down],panel.runTest(3)
"""
        result=subprocess.run([sys.executable,"-B","-c",script],cwd=HERE,
                              env=dict(os.environ,QT_QPA_PLATFORM="offscreen",QT_QUICK_BACKEND="software"),
                              capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_wire_and_purposes(self):
        state = dict(v=3,type="state",serial=1,epoch=1,active=True,purpose=8,hint=0,
                     surrounding=False,length=0,cursor=0,anchor=0)
        raw = json.dumps(state,separators=(",",":")).encode()
        self.assertEqual(decode_message(raw), state)
        for changes in (dict(surrounding=True,length=4),dict(length=1),
                        dict(purpose=0,hint=128,surrounding=True,length=1),
                        dict(serial=True),dict(epoch=-1),dict(text="fixture-secret")):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    decode_message(json.dumps(dict(state,**changes)).encode())
        for data in (b'{"v":2,"type":"ready"}',b"",b" "*4096,b'{"v":3,"v":3,"type":"ready"}',b'{"v":3,"type":"ready"}\r'):
            with self.assertRaises(ValueError): decode_message(data)
        for n, hint, expected in ((5,0,"url"),(6,0,"email"),(3,0,"number"),
                                   (13,0,"terminal"),(8,0,"password"),(0,128,"password"),(9,64,"pin")):
            self.assertEqual(layout_purpose(n,hint),expected)
        kwargs=dict(ticket=8,serial=9,active=True,generation=10,identity=(11,"app",12,None))
        obj=json.loads(encode_command(7,"text","ї",**kwargs))
        self.assertEqual(obj,dict(v=3,op="text",ticket=8,epoch=7,serial=9,active=1,
                                  generation=10,con=11,pid=12,app="617070",hex="d197",mods=0))
        self.assertEqual(json.loads(encode_command(7,"backspace","",**kwargs))["hex"],b"Backspace".hex())
        for value in ("", "a\n", "a"*17):
            with self.assertRaises(ValueError): encode_command(0,"text",value,**kwargs)
        with self.assertRaises(ValueError): decode_message(b'{"v":1,"type":"ready"}')

    def test_focus_target(self):
        def tree(name,node):
            return {"type":"root","nodes":[{"type":"workspace","name":name,"nodes":[node]}]}
        chrome={"type":"con","id":9,"app_id":"google-chrome","pid":999999,"focused":True}
        self.assertEqual(external_focus_target(tree("Chrome",chrome)),"google-chrome")
        self.assertIsNone(external_focus_target(tree("дім",chrome)))
        self.assertIsNone(external_focus_target(tree("Chrome",dict(chrome,pid=os.getpid()))))
        self.assertIsNone(external_focus_target(tree("Chrome",dict(chrome,focused=False))))
        self.assertIsNone(external_focus_target(tree("Chrome",dict(chrome,window_type="notification"))))
        self.assertEqual(external_focus_target(tree("X",dict(chrome,app_id=None,window=42))),"")

    def test_config_legacy_and_opt_in(self):
        cfg = json.loads((HERE/"config/shell.example.json").read_text())
        self.assertEqual(validate_config(cfg)["external_keyboard"],"squeekboard")
        self.assertEqual(validate_config(dict(cfg,external_keyboard="sklo"))["external_keyboard"],"sklo")
        del cfg["external_keyboard"]
        self.assertEqual(validate_config(cfg).get("external_keyboard","squeekboard"),"squeekboard")
        for value in (True, None, "both", [], {}):
            with self.assertRaises(ConfigError): validate_config(dict(cfg,external_keyboard=value))

    def test_menu_routes_sklo_without_dbus(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime=Path(tmp)
            stub=runtime/"swaymsg"
            stub.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$XDG_RUNTIME_DIR/calls"\n')
            stub.chmod(0o700)
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(runtime/"sklo-keyboard.sock"))
                subprocess.run([HERE/"bin/osk-toggle.sh"],check=True,timeout=3,
                    env=dict(os.environ,XDG_RUNTIME_DIR=tmp,SWAYSOCK=str(runtime/"sway.sock"),
                             PATH=tmp+os.pathsep+os.environ["PATH"]))
            self.assertEqual((runtime/"calls").read_text().splitlines(),
                             ["-q","-t","send_tick","sklo-osk-toggle"])

    def test_029ye1_squeekboard_start_cleans_only_orphan_socket(self):
        import fcntl
        from shell_config_mode import save_external_keyboard
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            runtime=root/"runtime"; runtime.mkdir(mode=0o700)
            home=root/"home"; home.mkdir(mode=0o700)
            config=root/"system.json"
            config.write_text('{"external_keyboard":"squeekboard"}')
            starter=root/"osk-start.sh"
            starter.write_text((HERE/"bin/osk-start.sh").read_text()
                .replace("/opt/sklo-shell/config/shell.json",str(config))
                .replace("/opt/sklo-shell/shell/shell_config_mode.py",str(HERE/"shell_config_mode.py")))
            starter.chmod(0o700)
            log=root/"calls"
            stubs={
                "squeekboard":'#!/bin/sh\nprintf "squeekboard\n" >> "$CALLS"\n',
                "swaymsg":'#!/bin/sh\nprintf "sway %s\n" "$*" >> "$CALLS"\n',
                "dbus-send":'#!/bin/sh\nfor a do\n case "$a" in\n org.freedesktop.DBus.Properties.Get) printf "  variant  boolean false\n" ;;\n boolean:*) printf "dbus %s\n" "$a" >> "$CALLS" ;;\n esac\ndone\n',
            }
            for name,script in stubs.items():
                path=root/name;path.write_text(script);path.chmod(0o700)
            env=dict(os.environ,HOME=str(home),XDG_RUNTIME_DIR=str(runtime),
                     SWAYSOCK=str(runtime/"sway.sock"),CALLS=str(log),
                     PATH=tmp+os.pathsep+os.environ["PATH"])
            endpoint=runtime/"sklo-keyboard.sock"
            lock=runtime/"sklo-keyboard.lock"
            def orphan():
                with socket.socket(socket.AF_UNIX) as server:
                    server.bind(str(endpoint))
            def start():
                subprocess.run([starter],env=env,check=True,timeout=5,capture_output=True)
            def menu():
                subprocess.run([HERE/"bin/osk-toggle.sh"],env=env,check=True,timeout=5,capture_output=True)
            orphan()
            save_external_keyboard(home,"sklo")
            start()
            self.assertTrue(endpoint.is_socket())
            self.assertFalse(log.exists())
            # Next-session setting alone must not change Menu's live routing.
            save_external_keyboard(home,"squeekboard")
            menu()
            self.assertEqual(log.read_text(),"sway -q -t send_tick sklo-osk-toggle\n")
            log.unlink()
            start()
            self.assertFalse(endpoint.exists())
            menu()
            self.assertEqual(log.read_text(),"squeekboard\ndbus boolean:true\n")
            self.assertEqual(lock.stat().st_mode&0o777,0o600)
            # Live listener, an owned but locked endpoint, a symlink and a
            # regular file are all left untouched.
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(endpoint)); server.listen(1)
                inode=endpoint.stat().st_ino
                start()
                self.assertEqual(endpoint.stat().st_ino,inode)
            endpoint.unlink();orphan()
            with lock.open("r+") as stream:
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
                start()
                self.assertTrue(endpoint.is_socket())
            endpoint.unlink()
            target=root/"untouched";target.write_text("fixture")
            endpoint.symlink_to(target)
            start()
            self.assertTrue(endpoint.is_symlink())
            self.assertEqual(target.read_text(),"fixture")
            endpoint.unlink();endpoint.write_text("fixture")
            start()
            self.assertEqual(endpoint.read_text(),"fixture")

    def test_helper_restart_and_shared_panel(self):
        result=subprocess.run([sys.executable,"-B","-c",QML_TEST,FAKE],cwd=HERE,
                              env=dict(os.environ,QT_QPA_PLATFORM="offscreen",QT_QUICK_BACKEND="software"),
                              capture_output=True,text=True,timeout=25)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=="__main__":
    unittest.main()
