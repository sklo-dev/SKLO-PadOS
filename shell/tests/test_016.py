# SPDX-License-Identifier: GPL-2.0-or-later
"""Preference format, launcher policy, optional surface lifecycle."""
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from desktop_state import DEFAULT_GESTURES,GesturePreferences
from test_launcher import Fixture,TERMINAL,workspace_tree,TERM
from launcher import windows

SHELL=Path(__file__).resolve().parents[1]


class PolicyTests(unittest.TestCase):
    def test_preferences_0600_atomic_defaults_and_symlink(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"sklo-shell/gestures.json"
            prefs=GesturePreferences(path)
            self.assertEqual(prefs.load(),DEFAULT_GESTURES)
            changed=dict(DEFAULT_GESTURES,swipe4_up=True)
            prefs.save(changed)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode),0o600)
            self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode),0o700)
            self.assertEqual(prefs.load(),changed)
            original=os.replace
            def replace(src,dst):
                self.assertEqual(Path(dst).read_text(),json.dumps(changed,separators=(",",":"))+"\n")
                self.assertEqual(stat.S_IMODE(Path(src).stat().st_mode),0o600)
                return original(src,dst)
            with patch("desktop_state.os.replace",side_effect=replace):
                prefs.save(DEFAULT_GESTURES)
            self.assertEqual(prefs.load(),DEFAULT_GESTURES)
            with patch("desktop_state.os.replace",side_effect=OSError):
                with self.assertRaises(OSError):prefs.save(changed)
            self.assertEqual(prefs.load(),DEFAULT_GESTURES)
            self.assertEqual(list(path.parent.iterdir()),[path])
            for bad in ("{}", "{", " "*4097,json.dumps(dict(changed,swipe4_up=1))):
                path.write_text(bad)
                self.assertEqual(prefs.load(),DEFAULT_GESTURES)
            path.unlink()
            victim=Path(tmp)/"victim";victim.write_text("unchanged")
            path.symlink_to(victim)
            with self.assertRaises(ValueError):prefs.save(changed)
            self.assertEqual(victim.read_text(),"unchanged")
    def test_normal_window_tiled_and_notifications_not_launch_targets(self):
        f=Fixture([workspace_tree(TERMINAL)])
        self.assertTrue(f.launcher.place(42,'"Термінал"'))
        self.assertEqual(f.commands, ['[con_id=42] move container to workspace "Термінал"; [con_id=42] border none; [con_id=42] fullscreen disable; [con_id=42] floating disable; [con_id=42] focus'])
        tree={"nodes":[{"id":10,"app_id":"chrome","window_properties":{"window_type":"notification"}},
                       {"id":11,"app_id":"chrome","name":"normal"},
                       {"id":12,"app_id":"chrome","window_type":"notification"}]}
        self.assertEqual(list(windows(tree,"chrome")),[11])
        conf=(SHELL/"config/sway.conf").read_text()
        self.assertNotIn("for_window [tiling] fullscreen enable",conf)
        self.assertIn('for_window [app_id="python3"] fullscreen enable',conf)
        for line in ("default_border none","default_floating_border none","gaps inner 0","workspace_layout tabbed",
                     'no_focus [window_type="notification"]',
                     'for_window [window_type="notification"] floating enable, fullscreen disable, border none'):
            self.assertIn(line,conf)
    def test_layered_power_menu_preserves_workspace_and_focus_lock(self):
        f=Fixture([workspace_tree(TERMINAL)])
        f.launcher.layered=True
        f.launcher.foreground_until["qterminal"]=5
        f.launcher.show_power_menu(True)
        self.assertTrue(f.launcher.power_menu_active)
        self.assertEqual(f.launcher.foreground_until,{})
        self.assertFalse(f.launcher.go_home())
        self.assertFalse(f.launcher.focus_existing(TERM))
        f.launcher.show_power_menu(False)
        self.assertFalse(f.launcher.power_menu_active)
        self.assertEqual(f.calls,[])


SCRIPT=r'''
import sys
from pathlib import Path
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from settings_model import SettingsModel
from desktop_state import DEFAULT_GESTURES
from layer_surfaces import LayerSurfaces,create_layers
app=QGuiApplication([])
view=QQuickView()
view.resize(768,1024)
controller=SettingsModel(view,fixture=True)
live={"clock":"12:34","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
      "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
view.setInitialProperties({"settings":load_config(HERE/"config/shell.example.json"),"live":live,
    "settingsModel":controller,"asyncAssets":False,"screenName":"settings","settingsPage":"gestures"})
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
root=view.rootObject()
view.show();QTest.qWait(120)
def items(parent):
    yield parent
    for child in parent.childItems():yield from items(child)
def named(parent,name):
    return [v for v in items(parent) if v.objectName()==name and v.isVisible()]
def check():
    QTest.qWait(60)
    assert not warnings,warnings
def click(item):
    from PySide6.QtCore import QPointF,QPoint
    p=item.mapToItem(root,QPointF(item.width()/2,item.height()/2))
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(p.x()),round(p.y())))
    check()
try:
    assert controller.gestures==DEFAULT_GESTURES
    for key in DEFAULT_GESTURES:
        assert len(named(root,"settingToggle-"+key))==1,key
    click(named(root,"settingToggle-swipe4_up")[0])
    assert controller.gestures["swipe4_up"] is True
    click(named(root,"settingToggle-tap2")[0])
    assert controller.gestures["tap2"] is False
    root.setProperty("screenName","home")
    check()
    assert create_layers(view,"offscreen") is None
    logs=[]
    unavailable=LayerSurfaces(view,component_path=HERE/"qml/missing-016.qml",log=logs.append)
    assert not unavailable.enabled and not root.property("layered") and logs
    # Stub only the compositor adapter. Real QML windows and controller.
    layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml",log=logs.append)
    assert layers.enabled,logs
    status,modal,popup=layers.windows
    check()
    assert root.property("layered")
    assert not status.isVisible() and not modal.isVisible() and not popup.isVisible()
    assert named(root,"homeClock")
    root.setProperty("homeWorkspace",False)
    check()
    assert status.isVisible() and status.property("reservedHeight")>0
    assert not named(root,"homeClock")
    assert named(status.contentItem(),"statusClock")
    assert status.flags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert modal.property("reservedHeight")==-1 and popup.property("reservedHeight")==-1
    assert popup.flags() & Qt.WindowType.WindowTransparentForInput
    root.setProperty("shadeOpen",True)
    check()
    assert modal.isVisible() and named(modal.contentItem(),"quickShade")
    assert not named(root,"quickShade")
    controller.desktopSample(dict(volume=11,event=None))
    controller.desktopSample(dict(volume=8,event=None))
    check()
    assert popup.isVisible() and named(popup.contentItem(),"volumePercent")
    controller.desktopSample(dict(volume=8,event=dict(seq=1,event="open")))
    check()
    assert modal.isVisible() and named(modal.contentItem(),"powerMenu")
    assert not named(modal.contentItem(),"quickShade")
    assert not popup.isVisible() and not named(root,"powerMenu")
    controller.closeMenu()
    check()
    assert named(modal.contentItem(),"quickShade")
    root.setProperty("shadeOpen",False)
    root.setProperty("homeWorkspace",True)
    check()
    assert not modal.isVisible() and not status.isVisible() and named(root,"homeClock")
    layers.close()
    check()
    assert not root.property("layered")
    root.setProperty("shadeOpen",True)
    check()
    assert named(root,"quickShade")
    print("PASS gesture switches, fallback, three stubbed surfaces, shared model, no duplicated status")
finally:
    controller.stop()
    view.close()
'''

class SurfaceTests(unittest.TestCase):
    def test_real_qml_with_stubbed_layer_role(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
          capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
