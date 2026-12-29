# SPDX-License-Identifier: GPL-2.0-or-later
"""Preference format, launcher policy, optional surface lifecycle."""
import importlib.util
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from desktop_state import DEFAULT_GESTURES,GesturePreferences
from dock_model import RunningOrder
from test_launcher import Fixture, HOME, SWITCH_HOME, SWITCH_TERMINAL, TERM, TERMINAL, workspace, workspace_tree
from launcher import windows

SHELL=Path(__file__).resolve().parents[1]


class PolicyTests(unittest.TestCase):
    def test_existing_preferences_directory_permissions_are_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sklo-shell"
            path.mkdir()
            path.chmod(0o755)
            prefs = GesturePreferences(path / "gestures.json")
            with self.assertRaises(ValueError):
                prefs.ensure_directory()
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o755)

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
        for line in ("default_border none","default_floating_border none","gaps inner 0","workspace_layout default",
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
        self.assertEqual([call[-1] for call in f.calls], ["boolean:false"])

    def test_leaving_layer_mode_with_open_power_menu_records_workspace_and_focus(self):
        terminal_unfocused = workspace(TERMINAL["name"], {"id": 42, "app_id": TERM["app_id"]})
        terminal_other_focus = workspace(TERMINAL["name"], *terminal_unfocused["floating_nodes"],
                                         {"id": 43, "focused": True})
        f = Fixture([workspace_tree(TERMINAL), workspace_tree(HOME, terminal_unfocused),
                     workspace_tree(terminal_other_focus)])
        launcher = f.launcher
        launcher.layered = True
        launcher.show_power_menu(True)

        launcher.leave_layer_mode()
        launcher.leave_layer_mode()
        self.assertFalse(launcher.layered)
        self.assertTrue(launcher.power_menu_active)
        self.assertEqual(launcher.power_menu_return, (TERMINAL["name"], 42))
        launcher.show_power_menu(False)
        self.assertIsNone(launcher.power_menu_return)
        self.assertEqual(f.commands, [SWITCH_HOME, SWITCH_TERMINAL, "[con_id=42] focus"])

    def test_layered_observe_uses_fresh_workspace_after_placing_pending_window(self):
        late = {"id": 42, "app_id": TERM["app_id"]}
        f = Fixture([workspace_tree(workspace("дім", *HOME["floating_nodes"], late)),
                     workspace_tree(TERMINAL)])
        launcher = f.launcher
        launcher.layered = True
        launcher.pending[TERM["app_id"]] = (f.child, 60)
        launcher.pending_apps[TERM["app_id"]] = TERM
        launcher.foreground_until[TERM["app_id"]] = 5
        order = RunningOrder([TERM["app_id"]])

        self.assertEqual(launcher.observe(order), [TERM["app_id"]])
        self.assertEqual(launcher.active_workspace, TERMINAL["name"])
        self.assertEqual(len([call for call in f.calls if "-t" in call]), 2)

        f.trees = [workspace_tree(workspace("Порожній", {"focused": True}))]
        self.assertEqual(launcher.observe(order), [])
        self.assertEqual(launcher.active_workspace, "дім")


SCRIPT=r'''
import sys
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QCoreApplication,QEvent,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import isValid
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
view.setInitialProperties({"settings":load_config(HERE/"tests/legacy-shell.json"),"live":live,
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
def click(item, window=view, x=None, y=None):
    from PySide6.QtCore import QPointF,QPoint
    p=item.mapToScene(QPointF(item.width()/2 if x is None else x,
                             item.height()/2 if y is None else y))
    QTest.mouseClick(window,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(p.x()),round(p.y())))
    check()
try:
    assert controller.gestures==DEFAULT_GESTURES
    for key in DEFAULT_GESTURES:
        assert len(named(root,"settingToggle-"+key))==1,key
    click(named(root,"settingToggle-swipe4_up")[0])
    assert controller.gestures["swipe4_up"] is True
    click(named(root,"settingToggle-tap2")[0])
    assert controller.gestures["tap2"] is False
    controller.gesturesSaved(controller.gestures, "помилка")
    assert controller.gestureError
    controller.openPage("gestures")
    assert not controller.gestureError
    root.setProperty("screenName","home")
    check()
    assert create_layers(view,"offscreen") is None
    logs=[]
    unavailable=LayerSurfaces(view,component_path=HERE/"qml/missing-016.qml",log=logs.append)
    assert not unavailable.enabled and not root.property("layered") and logs
    # Stub only the compositor adapter. Real QML windows and controller.
    layers=LayerSurfaces(view,component_path=HERE/"qml/Surface.qml",log=logs.append)
    assert layers.enabled,logs
    status=layers.windows["status"]
    check()
    assert root.property("layered")
    assert not status.isVisible() and set(layers.windows)=={"status"}
    assert named(root,"homeClock")
    root.setProperty("homeWorkspace",False)
    check()
    assert status.isVisible() and status.property("reservedHeight")==round(30*status.property("unit"))
    assert not named(root,"homeClock")
    assert named(status.contentItem(),"statusClock")
    assert status.flags() & Qt.WindowType.WindowDoesNotAcceptFocus
    # 019: real QML switcher, shared lazy layer, serialized actions using a
    # synchronous test executor and a synthetic compositor snapshot.
    from switcher_controller import SwitcherController
    from concurrent.futures import Future
    import threading
    class TestExecutor:
        defer=False
        pending=None
        def submit(self, fn, *args):
            result=Future()
            def finish():
                try: result.set_result(fn(*args))
                except Exception as e: result.set_exception(e)
            if self.defer:
                assert self.pending is None
                self.pending=finish
            else:
                finish()
            return result
    class TestLauncher:
        def __init__(self):
            self.stopping=threading.Event()
            self.power_menu_active=False
            self.calls=[]
            self.wins=[{"id":11,"app_id":"qterminal","pid":999999},
                       {"id":12,"app_id":"qterminal","pid":999998}]
            self.close_polls=0
        def checked_tree(self):
            return {"type":"root","nodes":list(self.wins)}
        def show_power_menu(self, opened):
            self.power_menu_active=opened
            self.calls.append(("modal",opened))
        def command(self, cmd):
            self.calls.append(cmd)
            if cmd=="[con_id=11] kill":
                self.close_polls=2
            return True
        def sleep(self, seconds):
            assert seconds==.2 and self.close_polls>0
            self.close_polls-=1
            if not self.close_polls:
                self.wins=[w for w in self.wins if w["id"]!=11]
        def clear_power_menu(self):
            self.power_menu_active=False
            self.calls.append(("clear",))
        def _focus_app(self, cmd):
            self.calls.append(cmd)
            return True
        def log(self, message):
            raise AssertionError(message)
    fake=TestLauncher()
    programs={"qterminal":{"name":"Термінал","icon":"prompt","color":"#243546"}}
    worker=TestExecutor()
    switcher=SwitcherController(root,controller,fake,worker,programs,view)
    root.setProperty("switcherModel",switcher)
    root.setProperty("shadeOpen",True)
    check()
    shade_window=layers.windows["modal"]
    assert root.property("oskBlocked")
    worker.defer=True
    switcher.toggle()
    check()
    switcher_window=layers.windows["modal"]
    click(named(switcher_window.contentItem(),"switcherList")[0],switcher_window)
    assert switcher.opened and switcher.busy
    worker.defer=False
    worker.pending()
    worker.pending=None
    check()
    assert switcher.opened and not switcher.busy and fake.power_menu_active
    assert root.property("oskBlocked")
    assert not root.property("shadeOpen")
    switcher_window=layers.windows["modal"]
    assert switcher_window is shade_window
    # 1б: панель перемикача біля нижнього краю екрана 768×1024.
    switcher_window.resize(768,1024)
    QTest.qWait(60)
    assert named(switcher_window.contentItem(),"appSwitcher")
    assert len(named(switcher_window.contentItem(),"switcherRow"))==2
    assert not named(switcher_window.contentItem(),"quickShade")
    switcher_item=named(switcher_window.contentItem(),"appSwitcher")[0]
    click(switcher_item,switcher_window,384,760)  # heading
    click(named(switcher_window.contentItem(),"switcherList")[0],switcher_window,20,20)  # порожнє поле біля кнопки закриття
    assert switcher.opened and len(switcher.rows)==2
    click(named(switcher_window.contentItem(),"switcherCloseWindow")[0],switcher_window)
    assert "[con_id=11] kill" in fake.calls
    assert len(switcher.rows)==1 and switcher.opened
    switcher.select("qterminal","11",False)
    assert switcher.opened
    click(named(switcher_window.contentItem(),"switcherRow")[0],switcher_window)
    assert fake.calls[-2:]==[("clear",),"[con_id=12] focus"]
    assert not switcher.opened and not fake.power_menu_active
    assert not root.property("oskBlocked")
    assert not isValid(switcher_window) and layers.windows=={"status":status}
    switcher.toggle()
    check()
    assert switcher.opened
    switcher.close_for_home()
    check()
    assert fake.calls[-1]==("clear",)
    assert not switcher.opened and layers.windows=={"status":status}
    switcher.toggle()
    check()
    assert switcher.opened
    switcher.close()
    check()
    assert not switcher.opened and layers.windows=={"status":status}
    switcher.stop()
    root.setProperty("switcherModel",None)

    hides=[]
    root.hideKeyboardRequested.connect(hides.append)
    root.setProperty("shadeOpen",True)
    check()
    assert hides==[True]
    modal=layers.windows["modal"]
    assert modal.property("reservedHeight")==-1
    assert modal.isVisible() and named(modal.contentItem(),"quickShade")
    assert not named(root,"quickShade")
    controller.desktopSample(dict(volume=11,event=None))
    controller.desktopSample(dict(volume=8,event=None))
    controller._popup_timer.stop()
    check()
    popup=layers.windows["volume"]
    assert popup.property("reservedHeight")==-1
    assert popup.flags() & Qt.WindowType.WindowTransparentForInput
    assert popup.isVisible() and named(popup.contentItem(),"volumePercent")
    controller.desktopSample(dict(volume=8,event=dict(seq=1,event="open")))
    check()
    assert modal.isVisible() and named(modal.contentItem(),"powerMenu")
    assert root.property("oskBlocked")
    assert not named(modal.contentItem(),"quickShade")
    assert "volume" not in layers.windows and not isValid(popup) and not named(root,"powerMenu")
    controller.closeMenu()
    check()
    assert named(modal.contentItem(),"quickShade")
    resumed_popup=layers.windows["volume"]
    assert resumed_popup is not popup and resumed_popup.isVisible()
    controller._hide_popup()
    root.setProperty("shadeOpen",False)
    root.setProperty("homeWorkspace",True)
    check()
    assert not isValid(modal) and not status.isVisible() and named(root,"homeClock")
    assert not isValid(resumed_popup) and layers.windows=={"status":status}
    controller.desktopSample(dict(volume=8,event=dict(seq=2,event="open")))
    check()
    reopened=layers.windows["modal"]
    assert reopened is not modal and named(reopened.contentItem(),"powerMenu")
    controller.closeMenu()
    layers.sync()
    assert isValid(reopened) and not reopened.isVisible()
    controller.desktopSample(dict(volume=8,event=dict(seq=3,event="open")))
    layers.sync()
    replacement=layers.windows["modal"]
    assert replacement is not reopened and replacement.isVisible()
    assert isValid(reopened) and not reopened.isVisible()
    QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
    assert not isValid(reopened) and isValid(replacement)
    controller.closeMenu()
    check()
    assert not isValid(replacement) and layers.windows=={"status":status}

    controller.desktopSample(dict(volume=9,event=None))
    controller._popup_timer.stop()
    check()
    remaining=layers.windows["volume"]
    component=layers.component
    status.deleteLater()
    QCoreApplication.sendPostedEvents(status,QEvent.Type.DeferredDelete)
    assert not isValid(status)
    controller.desktopSample(dict(volume=9,event=dict(seq=4,event="open")))
    with patch.object(layers,"open_window",side_effect=RuntimeError):
        layers.sync()
    layers.close()
    check()
    assert layers.closed and not layers.windows and not root.property("layered")
    assert not isValid(remaining) and not isValid(component)
    assert any("помилка поверхні" in message for message in logs),logs
    assert any("помилка закриття status" in message for message in logs),logs
    assert named(root,"powerMenu")
    controller.closeMenu()
    controller._hide_popup()
    root.setProperty("shadeOpen",True)
    check()
    assert hides==[True,False]
    assert named(root,"quickShade")
    print("PASS gesture switches, fallback, three stubbed surfaces, shared model, no duplicated status")
finally:
    controller.stop()
    view.close()
'''

@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class SurfaceTests(unittest.TestCase):
    def test_layer_shell_request_requires_flag_and_wayland(self):
        from layer_surfaces import create_layers

        for env, platform, requested in (
            ({}, "wayland", False),
            ({"SKLO_LAYER_SHELL": "0"}, "wayland", False),
            ({"SKLO_LAYER_SHELL": "true"}, "wayland", False),
            ({"SKLO_LAYER_SHELL": "1"}, "offscreen", False),
            ({"SKLO_LAYER_SHELL": "1"}, "wayland", True),
        ):
            with (self.subTest(env=env, platform=platform),
                  patch.dict(os.environ, env, clear=True),
                  patch("layer_surfaces.LayerSurfaces") as surfaces):
                view = Mock()
                log = Mock()
                surfaces.return_value.enabled = True
                result = create_layers(view, platform, log=log)
                if requested:
                    self.assertIs(result, surfaces.return_value)
                    surfaces.assert_called_once_with(view, log=log)
                    surfaces.return_value.enabled = False
                    self.assertIsNone(create_layers(view, platform, log=log))
                else:
                    self.assertIsNone(result)
                    surfaces.assert_not_called()

    def test_real_qml_with_stubbed_layer_role(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
          capture_output=True,text=True,timeout=30)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
