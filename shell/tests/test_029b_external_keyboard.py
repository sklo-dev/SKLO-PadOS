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
    send(dict(v=1,type="state",serial=serial,epoch=epoch,active=active,purpose=purpose,
              hint=0,surrounding=purpose==5,length=3 if purpose==5 else 0,
              cursor=3 if purpose==5 else 0,anchor=3 if purpose==5 else 0,
              activation_ns=time.clock_gettime_ns(time.CLOCK_BOOTTIME) if active else 0))
send(dict(v=1,type="ready"))
state(1,1,5)
with s.makefile("rb") as stream:
    count=0
    while True:
        first=json.loads(stream.readline())
        if first==dict(v=1,epoch=1,op="key",hex=b"Backspace".hex(),mods=0):
            count+=1
            continue
        assert first==dict(v=1,epoch=1,op="text",hex="ї".encode().hex(),mods=0)
        assert count>=2
        break
    state(2,2,8)
    second=json.loads(stream.readline())
    assert second==dict(v=1,epoch=2,op="text",hex="fixture-secret".encode().hex(),mods=0)
    # Simulate the connection and process going away, not a live input method.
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
with tempfile.TemporaryDirectory() as tmp:
    helper=ExternalKeyboard(view,runtime=tmp,argv=(sys.executable,"-B","-c",sys.argv[1]),log=logs.append,retry_ms=50)
    view.setInitialProperties({"settings":load_config(HERE/"config/shell.example.json"),"keyboardBridge":bridge,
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
        assert window.property("reservedHeight")>0
        assert window.flags() & Qt.WindowType.WindowDoesNotAcceptFocus
        wait(lambda:any(i.objectName()=="shellKey" and i.property("label")=="ї" for i in items(window.contentItem())))
        key=next(i for i in items(window.contentItem()) if i.objectName()=="shellKey" and i.property("label")=="ї")
        QTest.qWait(180)
        back=next(i for i in items(window.contentItem()) if i.objectName()=="shellKey" and i.property("actionKey")=="backspace")
        back_point=back.mapToScene(QPointF(back.width()/2,back.height()/2))
        pos=QPoint(round(back_point.x()),round(back_point.y()))
        QTest.mousePress(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        QTest.qWait(720)
        QTest.mouseRelease(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,pos)
        point=key.mapToScene(QPointF(key.width()/2,key.height()/2))
        QTest.mouseClick(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(point.x()),round(point.y())))
        wait(lambda:helper.purpose=="password" and not helper.visible)
        wait(lambda:"keyboard" not in layers.windows)
        helper.toggle()
        wait(lambda:"keyboard" in layers.windows)
        window=layers.windows["keyboard"]
        panel=next(i for i in items(window.contentItem()) if i.objectName()=="shellKeyboard")
        assert panel.property("language")=="en"
        assert not helper.send("text","fixture-secret",True,False)
        assert helper.send("text","fixture-secret",False,False)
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


class ExternalKeyboardTests(unittest.TestCase):
    def test_wire_and_purposes(self):
        state = dict(v=1,type="state",serial=1,epoch=1,active=True,purpose=8,hint=0,
                     surrounding=False,length=0,cursor=0,anchor=0)
        raw = json.dumps(state,separators=(",",":")).encode()
        self.assertEqual(decode_message(raw), state)
        for changes in (dict(surrounding=True,length=4),dict(length=1),
                        dict(purpose=0,hint=128,surrounding=True,length=1),
                        dict(serial=True),dict(epoch=-1),dict(text="fixture-secret")):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError):
                    decode_message(json.dumps(dict(state,**changes)).encode())
        for data in (b"",b" "*4096,b'{"v":1,"v":1,"type":"ready"}',b'{"v":1,"type":"ready"}\r'):
            with self.assertRaises(ValueError): decode_message(data)
        for n, hint, expected in ((5,0,"url"),(6,0,"email"),(3,0,"number"),
                                   (13,0,"terminal"),(8,0,"password"),(0,128,"password"),(9,64,"pin")):
            self.assertEqual(layout_purpose(n,hint),expected)
        self.assertEqual(encode_command(7,"text","ї"),b'{"v":1,"epoch":7,"op":"text","hex":"d197","mods":0}\n')
        self.assertEqual(json.loads(encode_command(7,"backspace",""))["hex"],b"Backspace".hex())
        for value in ("", "a\n", "a"*17):
            with self.assertRaises(ValueError): encode_command(0,"text",value)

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

    def test_helper_restart_and_shared_panel(self):
        result=subprocess.run([sys.executable,"-B","-c",QML_TEST,FAKE],cwd=HERE,
                              env=dict(os.environ,QT_QPA_PLATFORM="offscreen",QT_QUICK_BACKEND="software"),
                              capture_output=True,text=True,timeout=25)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=="__main__":
    unittest.main()
