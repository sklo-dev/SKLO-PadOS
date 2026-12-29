# SPDX-License-Identifier: GPL-2.0-or-later
"""Dock menu, private pin order and safe application lifecycle fixtures."""
import copy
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

SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))
from dock_model import decorated_dock, menu_entries, RunningOrder
from launcher import title_for
from user_dock import UserDock
from test_launcher import Fixture, TERM, FILES, CONFIG, tree


def workspace(name, *ids, focused=True):
    return {"type":"root","nodes":[{"type":"output","nodes":[
        {"type":"workspace","name":"дім","nodes":[{"app_id":"sklo-shell","id":900}],"focused":False},
        {"type":"workspace","name":name,"focused":focused and not ids,
         "nodes":[{"type":"con","id":i,"app_id":a,"pid":100+i,
                   "focused":focused and n==0,"name":f"Window {i}","nodes":[]}
                  for n,(i,a) in enumerate(ids)],"floating_nodes":[]}
    ]}]}


class MenuTests(unittest.TestCase):
    def actions(self, **kw):
        return [r["action"] for r in menu_entries("qterminal",**kw)]

    def test_running_stopped_pins_and_app_grid(self):
        self.assertEqual(self.actions(pinned=True,running=False),["open","pin"])
        self.assertEqual(self.actions(pinned=False,running=False),["open","pin"])
        self.assertEqual(self.actions(pinned=True,running=True),["pin","close"])
        self.assertEqual(self.actions(pinned=False,running=True),["pin","close"])
        self.assertEqual(menu_entries("",pinned=False,running=False),[])
        rows=menu_entries("app",pinned=False,running=True,pin_count=5)
        self.assertFalse(rows[0]["enabled"])
        self.assertIn("5",rows[0]["label"])
        self.assertFalse(menu_entries("app",pinned=False,running=False,can_pin=False)[1]["enabled"])

    def test_many_windows_and_closing_force(self):
        windows=[dict(id=11,title="A"),dict(id=12,title="B")]
        rows=menu_entries("qterminal",pinned=True,running=True,windows=windows)
        self.assertEqual([r["action"] for r in rows],["focus","focus","pin","close"])
        self.assertEqual([r["conId"] for r in rows[:2]],["11","12"])
        self.assertEqual(self.actions(pinned=True,running=True,state="closing"),["pin","wait"])
        self.assertEqual(self.actions(pinned=True,running=True,state="force"),["pin","force"])
        self.assertEqual(self.actions(pinned=True,running=False,state="forcing"),["pin","wait"])
        self.assertEqual(self.actions(pinned=True,running=False,state="opening"),["wait","pin"])
        self.assertEqual(title_for({"name":"A\nB\x00"+"X"*100},"fallback")[:4],"A B ")
        self.assertLessEqual(len(title_for({"name":"X"*100},"fallback")),47)

    def test_unpinned_closing_retained_without_running_dot(self):
        c=copy.deepcopy(CONFIG)
        c["dock"]["apps"]=[TERM]
        d=decorated_dock(c,[],{"states":{"pcmanfm-qt":"force"}})
        self.assertEqual([a["app_id"] for a in d["items"]],["qterminal","pcmanfm-qt"])
        self.assertFalse(d["items"][1]["running"])
        self.assertEqual(d["items"][1]["menu"][-1]["action"],"force")


class UserTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path=Path(self.tmp.name)/"sklo-shell/user.json"
        self.logs=[]

    def make(self, config=CONFIG):
        return UserDock(config,self.path,self.logs.append)

    def test_create_permissions_and_order(self):
        u=self.make()
        self.assertFalse(self.path.exists())
        self.assertTrue(u.toggle("qterminal"))
        self.assertEqual(json.loads(self.path.read_text()),{"pinned":["pcmanfm-qt"]})
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode),0o600)
        self.assertEqual(stat.S_IMODE(self.path.parent.stat().st_mode),0o700)
        self.assertTrue(u.toggle("qterminal"))
        self.assertEqual(self.make().pins,["pcmanfm-qt","qterminal"])
        self.assertEqual([a["app_id"] for a in self.make().effective()["dock"]["apps"]],
                         ["pcmanfm-qt","qterminal"])

    def test_corrupt_extra_unknown_duplicate_and_permissions(self):
        self.path.parent.mkdir(mode=0o700)
        for obj in ({"pinned":["qterminal"]*2},{"pinned":[],"command":["sh"]},
                    {"pinned":["qterminal"]*6},[],{"pinned":[1]}):
            self.path.write_text(json.dumps(obj))
            self.path.chmod(0o600)
            self.assertEqual(self.make().pins,["qterminal","pcmanfm-qt"])
        self.path.write_text("{bad")
        self.assertEqual(self.make().pins,["qterminal","pcmanfm-qt"])
        self.path.write_text('{"pinned":[]}')
        self.path.chmod(0o644)
        self.assertEqual(self.make().pins,["qterminal","pcmanfm-qt"])
        self.assertTrue(self.logs)

    def test_five_limit_and_only_apps(self):
        c=copy.deepcopy(CONFIG)
        c["apps"] += [dict(FILES,app_id=f"x{i}",name=f"X{i}") for i in range(4)]
        u=self.make(c)
        for i in range(3):
            self.assertTrue(u.toggle(f"x{i}"))
        self.assertFalse(u.toggle("x3"))
        self.assertFalse(u.toggle("not-in-apps"))
        self.assertEqual(len(u.pins),5)
        self.assertEqual(len(json.loads(self.path.read_text())["pinned"]),5)

    def test_unknown_defaults_and_uninstalled_pins_do_not_take_slots(self):
        c=copy.deepcopy(CONFIG)
        c["dock"]["apps"].append(dict(FILES,app_id="unknown"))
        u=self.make(c)
        self.assertEqual(u.pins,["qterminal","pcmanfm-qt"])
        self.path.parent.mkdir(mode=0o700)
        self.path.write_text(json.dumps({"pinned":["qterminal","missing1","missing2","missing3","missing4"]}))
        self.path.chmod(0o600)
        u=self.make()
        self.assertEqual(u.pins,["qterminal"])
        self.assertTrue(u.toggle("pcmanfm-qt"))
        self.assertEqual(json.loads(self.path.read_text())["pinned"],["qterminal","pcmanfm-qt"])

    def test_duplicate_key_size_directory_permissions_and_symlink(self):
        self.path.parent.mkdir(mode=0o700)
        for raw in ('{"pinned":[],"pinned":[]}', ' '*16385):
            self.path.write_text(raw)
            self.path.chmod(0o600)
            self.assertEqual(self.make().pins,["qterminal","pcmanfm-qt"])
        self.path.write_text('{"pinned":[]}')
        self.path.parent.chmod(0o755)
        self.assertEqual(self.make().pins,["qterminal","pcmanfm-qt"])
        self.assertFalse(self.make().toggle("qterminal"))
        target=self.path.parent
        self.path=Path(self.tmp.name)/"link/user.json"
        self.path.parent.symlink_to(target,target_is_directory=True)
        target.chmod(0o700)
        self.assertEqual(self.make().pins,["qterminal","pcmanfm-qt"])
        self.assertFalse(self.make().toggle("qterminal"))
        self.assertEqual((target/"user.json").read_text(),'{"pinned":[]}')

    def test_replace_failure_preserves_old_file(self):
        u=self.make()
        self.assertTrue(u.toggle("qterminal"))
        original=self.path.read_bytes()
        with patch("user_dock.os.replace",side_effect=OSError):
            self.assertFalse(u.toggle("qterminal"))
        self.assertEqual(self.path.read_bytes(),original)
        self.assertEqual(u.pins,["pcmanfm-qt"])
        self.assertEqual(list(self.path.parent.iterdir()),[self.path])

    def test_symlink_refused(self):
        self.path.parent.mkdir(mode=0o700)
        victim=Path(self.tmp.name)/"victim"
        victim.write_text("unchanged")
        self.path.symlink_to(victim)
        u=self.make()
        self.assertFalse(u.toggle("qterminal"))
        self.assertEqual(victim.read_text(),"unchanged")


class LifecycleTests(unittest.TestCase):
    def test_empty_active_workspace_and_unknown_window(self):
        for tree_state in (workspace("дім"), workspace("Термінал",(1,"unknown")),
                           workspace("Термінал",focused=False), workspace("Термінал",(1,None)),
                           workspace("__i3_scratch")):
            with self.subTest(tree_state=tree_state):
                f=Fixture([])
                self.assertFalse(f.launcher.return_home(tree_state))
                self.assertFalse(f.commands)
        f=Fixture([workspace("Термінал")])
        self.assertEqual(f.launcher.observe(RunningOrder(["qterminal"])),[])
        self.assertEqual(f.commands,['workspace "дім"'])
        f.trees=[workspace("Термінал",(5,"other"))]
        f.launcher.observe(RunningOrder(["qterminal"]))
        self.assertEqual(f.commands,['workspace "дім"'])

    def test_quit_all_windows_and_home_if_last(self):
        f=Fixture([workspace("Термінал",(42,"qterminal"),(43,"qterminal")),
                   workspace("Термінал",(42,"qterminal")), workspace("Термінал")])
        self.assertTrue(f.launcher.quit_app(TERM))
        self.assertEqual(f.commands,['[con_id=42] kill; [con_id=43] kill','workspace "дім"'])
        self.assertEqual((f.calls[-1][0],f.calls[-1][-1]),("dbus-send","boolean:false"))
        self.assertFalse(f.launcher.closing)
        self.assertAlmostEqual(f.now,.4)
        f=Fixture([workspace("Термінал",(42,"qterminal"),(43,"other")),
                   workspace("Термінал",(43,"other"))])
        self.assertTrue(f.launcher.quit_app(TERM))
        self.assertEqual(f.commands,['[con_id=42] kill'])

    def test_failed_close_and_cancelled_close_can_focus(self):
        f=Fixture([tree((42,"qterminal"))])
        f.fail="command"
        self.assertFalse(f.launcher.quit_app(TERM))
        self.assertFalse(f.launcher.closing)
        f.fail=None
        self.assertTrue(f.launcher.quit_app(TERM))
        self.assertIn("qterminal",f.launcher.closing)
        self.assertLessEqual(f.now,1)
        self.assertTrue(f.launcher.begin_launch(TERM))
        self.assertFalse(f.launcher.closing)
        self.assertEqual(f.commands[-1],"[con_id=42] focus")
        f.launcher.closing["qterminal"]=0
        f.launcher.forcing["qterminal"]=None
        self.assertTrue(f.launcher.repeat_open(TERM))
        self.assertFalse(f.launcher.forcing)
        f.spawn.assert_not_called()

    def test_force_close_waits_for_delayed_window_before_home(self):
        live=workspace("Термінал",(42,"qterminal"))
        f=Fixture([live, live, live, workspace("Термінал")])
        f.launcher.closing["qterminal"]=0
        f.now=5
        self.assertTrue(f.launcher.force_app(TERM))
        self.assertEqual(f.commands,['[con_id=42] kill','workspace "дім"'])
        self.assertAlmostEqual(f.now,5.6)
        self.assertFalse(f.launcher.closing)

    def test_fast_polling_expires_after_eight_seconds(self):
        f=Fixture([tree()])
        f.launcher.begin_launch(TERM)
        f.now=7.999
        self.assertEqual(f.launcher.observation_interval(),250)
        f.now=8
        self.assertEqual(f.launcher.observation_interval(),2000)
        self.assertIn("qterminal",f.launcher.pending)

    def test_specific_window_requires_fresh_matching_app(self):
        f=Fixture([tree((42,"qterminal"),(43,"other"))])
        self.assertFalse(f.launcher.focus_window(TERM,"43"))
        self.assertFalse(f.launcher.focus_window(TERM,"42] kill"))
        self.assertTrue(f.launcher.focus_window(TERM,"42"))
        self.assertEqual(f.commands,['[con_id=42] focus'])

    def test_force_after_five_seconds_only_owned_term_then_kill(self):
        f=Fixture([tree()])
        self.assertTrue(f.launcher.begin_launch(TERM))
        foreign=Mock()
        foreign.poll.return_value=None
        f.launcher.children.append(foreign)
        f.trees=[tree((42,"qterminal"),(43,"qterminal"),(99,"other"))]
        self.assertTrue(f.launcher.quit_app(TERM))
        f.now=4.999
        self.assertFalse(f.launcher.force_app(TERM))
        f.child.terminate.assert_not_called()
        f.now=5
        f.launcher.observe(RunningOrder(["qterminal"]))
        self.assertEqual(f.launcher.snapshot["states"]["qterminal"],"force")
        self.assertTrue(f.launcher.force_app(TERM))
        f.child.terminate.assert_called_once()
        f.child.kill.assert_not_called()
        self.assertFalse(f.launcher.force_app(TERM))
        f.now=6.999
        f.launcher.observe(RunningOrder(["qterminal"]))
        f.child.kill.assert_not_called()
        f.now=7
        f.launcher.observe(RunningOrder(["qterminal"]))
        f.child.kill.assert_called_once()
        self.assertEqual(f.launcher.snapshot["states"]["qterminal"],"forcing")
        f.now=8
        f.launcher.observe(RunningOrder(["qterminal"]))
        f.child.kill.assert_called_once()
        self.assertEqual(f.launcher.snapshot["states"]["qterminal"],"forcing")
        foreign.terminate.assert_not_called()
        foreign.kill.assert_not_called()
        f.child.poll.return_value=-9
        f.trees=[tree((99,"other"))]
        f.launcher.observe(RunningOrder(["qterminal"]))
        self.assertFalse(f.launcher.closing)

    def test_foreign_windows_only_close_request(self):
        f=Fixture([tree((42,"qterminal"))])
        foreign=Mock()
        foreign.poll.return_value=None
        f.launcher.children=[foreign]
        self.assertTrue(f.launcher.quit_app(TERM))
        f.now=5
        self.assertTrue(f.launcher.force_app(TERM))
        self.assertEqual(f.commands,['[con_id=42] kill']*2)
        foreign.terminate.assert_not_called()
        foreign.kill.assert_not_called()

    def test_owned_exit_after_term_never_killed(self):
        f=Fixture([tree()])
        f.launcher.begin_launch(TERM)
        f.trees=[tree((42,"qterminal"))]
        f.launcher.quit_app(TERM)
        f.now=5
        f.launcher.force_app(TERM)
        f.child.poll.return_value=-15
        f.trees=[tree()]
        f.now=7
        f.launcher.observe(RunningOrder(["qterminal"]))
        f.child.kill.assert_not_called()

    def test_repeated_open_focus_or_wait_without_second_spawn(self):
        f=Fixture([tree()])
        self.assertTrue(f.launcher.begin_launch(TERM))
        self.assertFalse(f.launcher.repeat_open(TERM))
        self.assertFalse(f.launcher.begin_launch(TERM))
        f.launcher.observe(RunningOrder(["qterminal"]))
        self.assertEqual(f.launcher.snapshot["states"]["qterminal"],"opening")
        f.trees=[tree((42,"qterminal"))]
        self.assertTrue(f.launcher.repeat_open(TERM))
        self.assertTrue(f.commands[-1].endswith("[con_id=42] focus"))
        f.spawn.assert_called_once()

    def test_new_gui_launch_returns_without_sleep_and_observer_places(self):
        f=Fixture([tree()])
        self.assertTrue(f.launcher.begin_launch(TERM))
        self.assertEqual(f.now,0)
        self.assertEqual(f.launcher.observation_interval(),250)
        f.now=.25
        f.trees=[tree((42,"qterminal"))]
        f.launcher.observe(RunningOrder(["qterminal"]))
        self.assertTrue(f.commands[-1].endswith("[con_id=42] focus"))
        self.assertFalse(f.launcher.pending)
        self.assertEqual(f.launcher.observation_interval(),2000)


QML_TEST=r'''
import time
from PySide6.QtCore import QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from dock_model import decorated_dock
app=QGuiApplication([])
view=QQuickView()
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
config=load_config(HERE/"tests/legacy-shell.json")
live={"clock":"12:34","date":"Субота, 5 грудня","today":{"day":"5","month":"Грудень","weekday":"Субота"},"tone":"night",
      "battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on"}
snapshot={"windows":{"qterminal":[{"id":11,"title":"First"},{"id":12,"title":"Second"}]}}
view.setInitialProperties({"settings":config,"live":live,"screenName":"home","asyncAssets":False,
                           "dockModel":decorated_dock(config,["qterminal"],snapshot)})
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
root=view.rootObject()
view.show()
def until(predicate,seconds=3):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:
        QTest.qWait(10)
    assert predicate(), "deadline"
until(view.isExposed)
root.forceActiveFocus()
events=[]
root.launchRequested.connect(lambda a:events.append(("open",a)))
root.focusWindowRequested.connect(lambda a,c:events.append(("focus",a,c)))
root.pinRequested.connect(lambda a:events.append(("pin",a)))
root.quitRequested.connect(lambda a:events.append(("close",a)))
root.forceRequested.connect(lambda a:events.append(("force",a)))
def items(parent):
    yield parent
    for child in parent.childItems(): yield from items(child)
def named(name):return [o for o in items(root) if o.objectName()==name]
def visible_menu():return root.property("dockMenuApp")!=""
def pos(o):
    p=o.mapToItem(root,QPointF(o.width()/2,o.height()/2))
    return QPoint(round(p.x()),round(p.y()))
def tap(point):
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point,10)
    QTest.qWait(10)
def hold(point):
    QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    until(visible_menu,2)
    QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
    QTest.qWait(80)  # меню розкладається з наступним кадром
    assert visible_menu(),"release dismissed held menu"
def back():
    QTest.keyClick(view,Qt.Key.Key_Back)
    QTest.qWait(10)
def action(key,index=0):
    rows=[o for o in named("dockMenuRow") if o.isVisible() and o.property("actionKey")==key]
    assert len(rows)>index,(key,len(rows))
    tap(pos(rows[index]))
def confirm_menu_ready(key):
    if not named("dockContextMenu")[0].property("confirming"):
        return False
    scroll=named("dockMenuList")[0]
    rows={row.property("actionKey"):row for row in named("dockMenuRow") if row.isVisible()}
    if not {"confirm","cancel"}<=rows.keys() or scroll.height()<=0:
        return False
    confirm,cancel=rows["confirm"],rows["cancel"]
    row=rows[key]
    center=row.mapToItem(scroll,QPointF(row.width()/2,row.height()/2))
    return confirm.height()>0 and cancel.y()>=confirm.y()+confirm.height() and 0<center.y()<scroll.height()
def legacy_point(x,y): return QPoint(round(x*1.6),round(y*1.6))
term=legacy_point(240,593)
tap(term)
assert events==[("open","qterminal")],events
hold(term)
assert root.property("dockMenuApp")=="qterminal"
assert len(events)==1
surface=named("dockMenuSurface")[0]
assert 0<=surface.x() and surface.x()+surface.width()<=768.000001
assert 0<=surface.y() and surface.y()+surface.height()<=908.000001  # panelY 918 - 10
assert 250<=surface.width()<=320 and surface.property("radius")==16
assert all(o.height()>=44 for o in named("dockMenuRow"))
header=named("dockMenuHeading")[0]
assert header.property("font").pixelSize()==17 and header.property("font").weight()==600
assert header.property("lineHeight")==22
assert all(o.property("font").pixelSize()==17 and abs(o.property("font").letterSpacing()+.43)<=1/64
           and o.property("lineHeight")==22 for o in named("dockMenuRowText"))
action("focus",1)
assert events[-1]==("focus","qterminal","12"),events
assert not visible_menu()
hold(term)
back()
assert not visible_menu()
hold(term)
tap(legacy_point(15,100))
assert not visible_menu() and len(events)==2
# Movement past drag threshold cancels long press and short launch.
QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,term)
QTest.mouseMove(view,legacy_point(280,550),20)
deadline=time.monotonic()+.7
while time.monotonic()<deadline: QTest.qWait(10)
QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,legacy_point(280,550))
assert not visible_menu() and len(events)==2,events
# Force requires explicit confirmation, cancel is inert.
root.setProperty("dockModel",decorated_dock(config,["qterminal"],{"states":{"qterminal":"force"}}))
hold(term);action("force")
until(lambda:confirm_menu_ready("cancel"))
assert visible_menu() and len(events)==2
action("cancel")
assert not visible_menu() and len(events)==2
hold(term);action("force")
until(lambda:confirm_menu_ready("confirm"))
action("confirm")
assert events[-1]==("force","qterminal") and not visible_menu()
# Menu toggle is not a pinnable application.
QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,legacy_point(184,593))
deadline=time.monotonic()+.7
while time.monotonic()<deadline: QTest.qWait(10)
QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,legacy_point(184,593))
assert not visible_menu()
root.setProperty("screenName","apps")
back()
assert root.property("screenName")=="home"
root.setProperty("screenName","apps")
until(lambda:named("appsPanel")[0].property("searchOpacity")==1)
tap(QPoint(476,169))  # 101: third tile of the four-column grid
assert root.property("screenName")=="settings"
back()
assert root.property("screenName")=="apps"
back()
assert root.property("screenName")=="home"
back()
assert root.property("screenName")=="home"
# Back dismisses a Dock menu on apps before leaving the apps screen.
root.setProperty("screenName","apps")
hold(term);back()
assert not visible_menu() and root.property("screenName")=="apps"
back()
# Both extreme tiles clamp the popup; outside touch on a different tile is consumed.
import copy
wide=copy.deepcopy(config)
wide["apps"] += [dict(config["apps"][0],app_id="fixture"+str(i),name="Fixture"+str(i)) for i in range(3)]
wide["dock"]["apps"]=wide["apps"]
root.setProperty("dockModel",decorated_dock(wide,[],{}))
QTest.qWait(80)
tiles=sorted((pos(o) for o in named("dockAppTile")),key=lambda p:p.x())
for point in (tiles[0],tiles[-1]):
    hold(point)
    surface=named("dockMenuSurface")[0]
    assert 23.999999<=surface.x() and surface.x()+surface.width()<=744.000001
    assert surface.property("color").alphaF()==1.0
    before=len(events)
    tap(tiles[len(tiles)//2])
    assert not visible_menu() and len(events)==before
# Long window lists scroll inside the bounded surface.
root.setProperty("dockModel",decorated_dock(config,["qterminal"],{"windows":{"qterminal":[{"id":i+1,"title":str(i)} for i in range(20)]}}))
hold(term)
scroll=named("dockMenuList")[0]
assert scroll.property("contentHeight")>scroll.height()
start=pos(scroll)
QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(start.x(),start.y()+160))
for delta in range(0,200,20):
    QTest.mouseMove(view,QPoint(start.x(),start.y()+160-round(delta*1.6)),20)
QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(start.x(),start.y()-128))
until(lambda:scroll.property("contentY")>0)
back()
# Confirmation resets when force disappears while the menu stays open.
root.setProperty("dockModel",decorated_dock(config,["qterminal"],{"states":{"qterminal":"force"}}))
hold(term);action("force")
until(lambda:confirm_menu_ready("confirm"))
root.setProperty("dockModel",decorated_dock(config,[],{}))
QTest.qWait(20)
assert not named("dockContextMenu")[0].property("confirming")
back()
# The combined transient request + observed opening uses one 1-second delay.
root.setProperty("requesting","qterminal");root.setProperty("requestKind","open")
QTest.qWait(200)
root.setProperty("dockModel",decorated_dock(config,[],{"states":{"qterminal":"opening"}}))
root.setProperty("requesting","")
QTest.qWait(400)
assert not any(o.property("active") for o in named("tileWait"))
until(lambda:any(o.property("active") for o in named("tileWait")),1.2)
root.setProperty("dockModel",decorated_dock(config,[],{}))
QTest.qWait(20)
assert not any(o.property("active") for o in named("tileWait"))
root.setProperty("dockModel",decorated_dock(config,["qterminal"],{"states":{"qterminal":"closing"}}))
until(lambda:any(o.property("active") for o in named("tileWait")))
assert not warnings,warnings
view.close()
print("PASS QML hold/drag/tap/back/menu confirmation and waiting")
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class InteractionTests(unittest.TestCase):
    def test_actual_qml_menu_gestures_back_and_force_confirmation(self):
        result=subprocess.run([sys.executable,"-c",QML_TEST],cwd=SHELL,
                              env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                                   "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
                              capture_output=True,text=True,timeout=25)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=="__main__":
    unittest.main()
