# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 5б нового вигляду: Термінал зі справжніми сеансами bash."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import os
import time
from pathlib import Path
from PySide6.QtCore import QPointF,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import isValid,delete
from main import HERE,load_config,external_settings,migrate_file_apps
from builtin_programs import TILES
from programs_model import ProgramsModel
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])
home=Path(os.environ["HOME"])
view=QQuickView()
config=migrate_file_apps(external_settings(load_config(HERE/"tests/legacy-shell.json")))
programs=ProgramsModel(view,home=home,sound=False)
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
view.resize(768,1024)
bridge=attach_keyboard(view)
live=dict(clock="09:41",date="Четвер, 17 грудня",tone="night",volume=11,bluetooth="on",
          wifi=dict(state="up",arcs=3),battery=dict(state="battery",percent=78,severity="normal"))
warnings=[]
view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
view.setInitialProperties(dict(settings=config,live=live,screenName="apps",programModel=programs,
    programTiles=list(TILES),asyncAssets=False))
view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
assert view.status()==QQuickView.Status.Ready,view.errors()
view.show(); root=view.rootObject()

def items(parent=None):
    parent=parent or root
    yield parent
    for child in parent.childItems():
        if isValid(child): yield from items(child)
def named(name): return [i for i in items() if i.objectName()==name and i.isVisible()]
def wait(predicate,seconds=10):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:QTest.qWait(20)
    assert predicate(),("deadline",warnings,screen() if programs.terminal else None)
def one(name):
    wait(lambda:named(name)); return named(name)[0]
def variant(value): return value.toVariant() if hasattr(value,"toVariant") else value
def point(item): return item.mapToScene(QPointF(item.width()/2,item.height()/2)).toPoint()
def tap(item):
    assert item.isEnabled(),item.objectName()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point(item))
    QTest.qWait(60)
def key(name): return next(i for i in named("terminalKey") if i.property("keyName")==name)
def menu_row(action): return next(i for i in named("terminalMenuRow") if i.property("actionKey")==action)
def screen():
    rows=programs.terminal.rows
    return [rows.data(rows.index(i,0),rows.Text) or "" for i in range(rows.rowCount())]
def has(text): return any(text in line for line in screen())
def type_line(text):
    session=programs.terminal.current()
    assert session.send(text.encode()+b"\r")
def procs(marker):
    """PID-и процесів sleep з указаною тривалістю."""
    found=[]
    for entry in os.scandir("/proc"):
        if entry.name.isdigit():
            try: line=Path(entry.path,"cmdline").read_bytes().split(b"\0")
            except OSError: continue
            if line[:2]==[b"sleep",marker.encode()]: found.append(int(entry.name))
    return found
def tabs(): return programs.terminal.tabs
def ready(index):
    wait(lambda:len(tabs())>index and tabs()[index]["name"]=="bash" and not tabs()[index]["busy"])
    wait(lambda:has("P$"))
def shot(name):
    folder=os.environ.get("SKLO_SHOTS")
    if folder:
        for tone in ("day","night"):
            root.setProperty("live",dict(live,tone=tone)); QTest.qWait(500)
            assert view.grabWindow().save(f"{folder}/{name}-{tone}.png")
        root.setProperty("live",live); QTest.qWait(300)

root.showProgram("sklo-terminal")
page=one("terminalProgram"); ready(0)
terminal=programs.terminal
assert not named("terminalHeader") and not named("terminalBack")
assert [t.property("label") for t in named("terminalTab")]==["1: bash"]
keys=named("terminalKey")
assert [k.property("keyName") for k in keys]==["Esc","Tab","Ctrl","^C","←","↓","↑","→","|","/","~","keyboard"]
assert all(k.width()>=44 and k.height()>=44 for k in keys)
assert all(b.width()>=44 and b.height()>=44 for n in ("terminalAdd","terminalMenuButton","terminalTabClose") for b in named(n))
def bottom(item): return item.mapToScene(QPointF(0,item.height())).y()
assert 1000<=bottom(one("terminalKeys"))<=1024

# Панель над клавіатурою; поле стискається й лишає видимим останній рядок.
full=one("terminalDisplay").height()
tap(one("terminalDisplay"))
keyboard=next(i for i in items() if i.objectName()=="shellKeyboard")
wait(lambda:keyboard.property("opened"))
wait(lambda:one("terminalDisplay").height()<full-150)
top=keyboard.mapToScene(QPointF()).y()
wait(lambda:top-12<=bottom(one("terminalKeys"))<=top+1)
type_line("seq 1 60; echo LAST-LINE")
wait(lambda:has("LAST-LINE"))
wait(lambda:6+(terminal.cursorY+1)*page.property("line")<=one("terminalDisplay").height())
shot("terminal-keyboard")

# Клавіші панелі йдуть у PTY, клавіатура лишається відкритою.
ready(0)
for name in ("~","/","|"): tap(key(name))
wait(lambda:has("P$ ~/|"))
assert keyboard.property("opened")
tap(key("^C")); ready(0)
type_line("sleep 311")
wait(lambda:procs("311") and tabs()[0]["busy"] and tabs()[0]["name"]=="sleep")
wait(lambda:named("terminalTab")[0].property("state_")=="активний")
assert named("terminalTab")[0].property("label")=="1: sleep"
# Залиплий Ctrl діє на одну наступну клавішу.
tap(key("Ctrl")); assert key("Ctrl").property("latched")
QTest.keyClick(view,Qt.Key.Key_C)
wait(lambda:not procs("311"))
assert not key("Ctrl").property("latched")
ready(0)
tap(key("keyboard")); wait(lambda:not keyboard.property("opened"))
tap(key("keyboard")); wait(lambda:keyboard.property("opened"))
root.back(); wait(lambda:not keyboard.property("opened"))
assert root.property("screenName")=="program"

# Меню: ⋮, очищення екрана без вводу в PTY, виділення, back() по черзі.
type_line("echo MARK-$((40+2))"); wait(lambda:has("MARK-42")); ready(0)
tap(one("terminalMenuButton"))
assert {i.property("actionKey") for i in named("terminalMenuRow")}>={"copy","paste","clear","smaller","larger","newTab","closeTab"}
shot("terminal-menu")
tap(menu_row("clear"))
wait(lambda:not has("MARK-42") and screen()[0].startswith("P$"))
assert not named("terminalContextMenu") and not keyboard.property("opened")
tap(one("terminalMenuButton")); root.back(); wait(lambda:not named("terminalContextMenu"))
assert root.property("screenName")=="program" and not terminal.confirmation
tap(one("terminalMenuButton")); tap(menu_row("all")); assert page.property("firstRow")==0
root.back(); assert page.property("firstRow")<0 and root.property("screenName")=="program"

# Вкладки: межа чотири, окремі екрани.
tap(one("terminalAdd")); ready(1)
tap(one("terminalMenuButton")); tap(menu_row("newTab")); ready(2)
tap(one("terminalAdd")); ready(3)
assert len(tabs())==4 and not one("terminalAdd").isEnabled()
tap(one("terminalMenuButton")); assert not menu_row("newTab").property("actionEnabled")
root.back()
type_line("echo ONLY-FOUR"); wait(lambda:has("ONLY-FOUR"))
tap(named("terminalTab")[1]); wait(lambda:terminal.selected==1 and not has("ONLY-FOUR"))

# Вільна оболонка закривається без запитання; з фоновим процесом — лише з підтвердженням.
tap(named("terminalTabClose")[3]); wait(lambda:len(tabs())==3)
assert not terminal.confirmation
type_line("sleep 312 &"); wait(lambda:procs("312")); ready(1)
tap(named("terminalTabClose")[1])
assert terminal.confirmation=="tab" and procs("312")
assert "2: bash" in one("terminalConfirmText").property("text")
assert one("terminalStay").property("label")=="Залишитися"
assert one("terminalConfirm").property("label")=="Завершити і закрити"
tap(one("terminalStay")); assert not terminal.confirmation and len(tabs())==3 and procs("312")
type_line("sleep 313"); wait(lambda:procs("313") and tabs()[1]["busy"])
shot("terminal-tabs")
tap(named("terminalTabClose")[1])
assert "2: sleep" in one("terminalConfirmText").property("text")
shot("terminal-confirm")
root.back(); assert not terminal.confirmation and len(tabs())==3 and procs("313")
tap(named("terminalTabClose")[1]); tap(one("terminalConfirm"))
wait(lambda:len(tabs())==2 and not procs("312") and not procs("313"))

# Вихід із програми з активним процесом.
type_line("sleep 314 & sleep 315"); wait(lambda:procs("314") and procs("315"))
wait(lambda:tabs()[terminal.selected]["busy"])
root.back(); wait(lambda:terminal.confirmation=="exit")
assert "sleep" in one("terminalConfirmText").property("text")
tap(one("terminalStay")); assert root.property("screenName")=="program" and procs("315")
root.back(); wait(lambda:terminal.confirmation=="exit"); tap(one("terminalConfirm"))
wait(lambda:root.property("screenName")!="program")
wait(lambda:not procs("314") and not procs("315"))
assert not terminal.tabs and not named("terminalProgram")

# Лише вільні оболонки: вихід без діалогу.
root.showProgram("sklo-terminal"); page=one("terminalProgram"); ready(0)
root.back()
wait(lambda:root.property("screenName")!="program")
assert not terminal.confirmation and not terminal.tabs
programs.stop(); view.close(); view.setSource(QUrl()); app.processEvents(); delete(view)
assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6") and importlib.util.find_spec("pyte")
                     and hasattr(os, "pidfd_open"), "Потрібні Linux, PySide6 і pyte")
class TerminalNewLookTests(unittest.TestCase):
    def test_tabs_menu_keys_and_processes(self):
        with tempfile.TemporaryDirectory() as home:
            (Path(home)/".bashrc").write_text("PS1='P$ '\n")
            result = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-c", SCRIPT], cwd=SHELL,
                env={**os.environ, "HOME": home, "SHELL": "/bin/bash", "QT_QPA_PLATFORM": "offscreen",
                     "QT_QUICK_BACKEND": "software", "QT_SCALE_FACTOR": "1", "QML_DISABLE_DISK_CACHE": "1",
                     "PYTHONPATH": str(SHELL)},
                capture_output=True, text=True, timeout=150)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)


if __name__ == "__main__":
    unittest.main()
