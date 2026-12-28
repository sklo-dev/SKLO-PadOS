# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 3а нового вигляду: «Файли»."""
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
from PySide6.QtGui import QGuiApplication,QImage
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import isValid
from main import HERE,load_config,external_settings,migrate_file_apps
from builtin_programs import TILES
from programs_model import ProgramsModel
from files_model import PreviewProvider
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])
home=Path(os.environ["HOME"])
folder=home/"Проби"; folder.mkdir(mode=0o700)
(folder/"вкладена").mkdir(mode=0o700); (folder/"вкладена/x").touch()
def make(name,data,stamp):
    path=folder/name; path.write_bytes(data); os.utime(path,(stamp,stamp))
make("b.txt",b"12345678901234567890",3_000_000)
make("a.pdf",b"%PDF-1.4\n"+b"0"*3000,1_000_000)
make("c.zip",b"0"*10,2_000_000)
photo=QImage(24,16,QImage.Format.Format_RGB32); photo.fill(0xff224466)
assert photo.save(str(folder/"d.png")); os.utime(folder/"d.png",(1_500_000,1_500_000))

view=QQuickView(); provider=PreviewProvider()
view.engine().addImageProvider("sklo-files",provider)
config=migrate_file_apps(external_settings(load_config(HERE/"tests/legacy-shell.json")))
programs=ProgramsModel(view,home=home,sound=False,files_provider=provider)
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
def wait(predicate,seconds=6):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:QTest.qWait(10)
    assert predicate(),("deadline",warnings)
def one(name):
    wait(lambda:named(name)); return named(name)[0]
def variant(value): return value.toVariant() if hasattr(value,"toVariant") else value
def point(item,x=None,y=None):
    return item.mapToScene(QPointF(item.width()/2 if x is None else x,item.height()/2 if y is None else y)).toPoint()
def tap(item,x=None,y=None):
    assert item.isEnabled(),item.objectName()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point(item,x,y))
    QTest.qWait(60)
def idle(): wait(lambda:programs.files and not programs.files.busy); QTest.qWait(60)
def press(name): idle(); tap(one(name)); QTest.qWait(30)
def rows(): return [r["name"] for r in programs.files.rows]
def row(name):
    wait(lambda:any(variant(i.property("modelData"))["name"]==name for i in named("fileRow")))
    return next(i for i in named("fileRow") if variant(i.property("modelData"))["name"]==name)
def check(name): idle(); item=row(name); tap(item,item.width()-26,item.height()/2)
def back(): root.back(); QTest.qWait(80)

root.showProgram("sklo-files")
page=one("filesProgram"); idle()
# Уся площа під смугою стану, без верхньої «Назад».
assert page.width()==768 and page.mapToScene(QPointF()).y()==30,(page.width(),page.mapToScene(QPointF()).y())
def no_back():
    assert not any(str(i.property("label")).startswith("‹") and i.isVisible() for i in items())
no_back()
assert not named("filesActions") and not named("filesPasteStrip")
programs.files.navigate(str(folder)); idle()
assert one("filesTitle").property("text")=="Проби"
assert next(r for r in programs.files.rows if r["name"]=="вкладена")["items"]==1
wait(lambda:next(r for r in programs.files.rows if r["name"]=="d.png")["thumb"].startswith("image://sklo-files/"))

# Сортування: назва, дата, розмір в обох напрямках; теки завжди перші.
expected=[("name",False,["a.pdf","b.txt","c.zip","d.png"]),("name",True,["d.png","c.zip","b.txt","a.pdf"]),
          ("date",False,["b.txt","c.zip","d.png","a.pdf"]),("date",True,["a.pdf","d.png","c.zip","b.txt"])]
size=lambda n:(folder/n).stat().st_size
by_size=sorted(["a.pdf","b.txt","c.zip","d.png"],key=size,reverse=True)
expected+=[("size",False,by_size),("size",True,by_size[::-1])]
for index,(key,reverse,names) in enumerate(expected):
    if index: press("filesSort"); idle()
    assert (programs.files.sort,programs.files.reverse)==(key,reverse),(programs.files.sort,programs.files.reverse,key,reverse)
    assert rows()==["вкладена"]+names,(key,reverse,rows())
press("filesSort"); idle()
assert rows()==["вкладена","a.pdf","b.txt","c.zip","d.png"]

# Єдиний діалог «Відкрити у програмі…».
def dialog_for(name):
    idle(); tap(row(name),120); wait(lambda:page.property("dialog")=="open")
    assert one("filesOpenName").property("text")==name
    return variant(page.property("fileInfo"))
info=dialog_for("c.zip")
assert not named("filesOpenWith") and one("filesNoApp").property("text")=="Немає програми для цього типу файлу"
assert not named("filesDialogPrint") and not programs.files.preview
press("filesDialogCopyPath")
assert app.clipboard().text()==str(folder/"c.zip") and page.property("dialog")==""
info=dialog_for("a.pdf")
assert info["printable"] and named("filesDialogPrint")
assert bool(named("filesOpenWith"))!=bool(named("filesNoApp"))
back(); assert page.property("dialog")=="" and root.property("programId")=="sklo-files"
dialog_for("d.png"); assert one("filesOpenWith").property("label")=="Відкрити у «Перегляд»"; back()
dialog_for("b.txt"); press("filesOpenWith"); wait(lambda:programs.files.preview=="text")
assert one("filesDocumentSheet") and not named("filesList"); no_back()
back(); wait(lambda:not programs.files.preview); assert named("filesList")

# Панель дій лише з вибором; back(): меню, вибір, пошук, рівень теки, вихід.
idle(); check("b.txt")
assert programs.files.selected==["b.txt"] and named("filesActions")
assert not named("filesPrintButton") and named("filesRename")
check("a.pdf")
assert set(programs.files.selected)=={"a.pdf","b.txt"} and not named("filesRename")
back(); assert not programs.files.selected and not named("filesActions")
check("a.pdf"); assert named("filesPrintButton")
press("filesClearSelection"); assert not named("filesActions")
search=one("filesSearch"); search.setProperty("text","PDF")
wait(lambda:programs.files.query=="PDF" and not programs.files.busy)
assert rows()==["a.pdf"] and one("filesListingCount").property("text")=="Елементів: 1"
idle(); item=row("a.pdf")
QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point(item,120))
QTest.qWait(650)
QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point(item,120))
wait(lambda:named("fileContextMenu"))
assert named("filesActions")
back(); assert not named("fileContextMenu") and programs.files.selected==["a.pdf"]
back(); assert not programs.files.selected and programs.files.query=="PDF"
back(); wait(lambda:programs.files.query=="" and not programs.files.busy)
assert search.property("text")=="" and programs.files.path==str(folder)
back(); wait(lambda:programs.files.path==str(home) and not programs.files.busy)

# Клавіатура: поле й кнопка підтвердження над нею.
press("filesNewFolder"); field=one("filesNameField"); tap(field)
keyboard=next(i for i in items() if i.objectName()=="shellKeyboard")
wait(lambda:keyboard.property("opened")); QTest.qWait(300)
top=1024-float(keyboard.property("reservedHeight") or 223)
for name in ("filesNameField","filesConfirmAction"):
    item=one(name)
    assert item.mapToScene(QPointF(0,item.height())).y()<=top+1,(name,item.mapToScene(QPointF(0,item.height())).y(),top)
field.setProperty("text","Нова")
press("filesConfirmAction"); idle(); wait(lambda:(home/"Нова").is_dir() and not keyboard.property("opened"))

# Перейменування.
programs.files.navigate(str(folder)); idle()
check("c.zip"); press("filesRename")
assert one("filesNameField").property("text")=="c.zip"
one("filesNameField").setProperty("text","e.zip"); press("filesConfirmAction"); idle()
wait(lambda:(folder/"e.zip").exists() and not programs.files.busy); idle()

# Копіювання: смуга «Вставити сюди» не перекрита повідомленням.
check("b.txt"); press("filesCopy"); idle()
strip=one("filesPasteStrip"); status=one("filesStatus")
assert status.mapToScene(QPointF(0,status.height())).y()<=strip.mapToScene(QPointF()).y()
programs.files.navigate(str(home/"Нова")); idle()
press("filesPaste"); press("filesPolicy-skip"); idle()
wait(lambda:(home/"Нова/b.txt").exists() and not programs.files.busy); idle()
assert not named("filesPasteStrip") and (folder/"b.txt").exists()

# Переміщення з вибором теки; саму себе вибрати не можна.
programs.files.navigate(str(folder)); idle()
check("e.zip"); check("вкладена"); press("filesMove"); wait(lambda:programs.files.folders and not programs.files.busy)
QTest.qWait(80)
def target(path):
    wait(lambda:any(variant(i.property("modelData"))["path"]==str(path) for i in named("filesFolder")))
    return next(i for i in named("filesFolder") if variant(i.property("modelData"))["path"]==str(path))
assert not target(folder).isEnabled() and not target(folder/"вкладена").isEnabled()
tap(target(home/"Нова")); press("filesMoveConfirm"); press("filesPolicy-skip"); idle()
wait(lambda:(home/"Нова/e.zip").exists() and (home/"Нова/вкладена/x").exists() and not programs.files.busy); idle()
assert not (folder/"e.zip").exists()

# Кошик: підтвердження, позначка, відновлення кількох, остаточне видалення.
check("a.pdf"); check("b.txt"); check("d.png"); press("filesTrash")
assert (folder/"a.pdf").exists()
press("filesConfirmAction"); idle(); wait(lambda:not (folder/"d.png").exists() and not programs.files.busy); idle()
assert programs.files.trashBadge==3
def place(path):
    idle(); tap(next(i for i in named("filesPlace") if variant(i.property("modelData"))["path"]==path)); idle()
place("trash:"); wait(lambda:programs.files.inTrash and len(rows())==3)
assert not named("filesNewFolder") and one("filesEmptyTrash") and not named("filesActions")
def trashed(label): return next(r["name"] for r in programs.files.rows if r["label"]==label)
check(trashed("a.pdf")); check(trashed("b.txt"))
press("filesRestore"); assert page.property("dialog")=="restoreMany"
press("filesPolicy-skip"); idle()
wait(lambda:(folder/"a.pdf").exists() and (folder/"b.txt").exists() and len(rows())==1 and not programs.files.busy); idle()
check(trashed("d.png")); press("filesDeleteForever"); back()
assert page.property("dialog")=="" and len(rows())==1
press("filesDeleteForever"); press("filesConfirmAction"); idle()
wait(lambda:not rows() and not programs.files.busy)
assert not list((home/".local/share/Trash/files").iterdir())

# Зовсім вихід: назад до домівки, потім з програми.
back(); wait(lambda:not programs.files.inTrash and not programs.files.busy)
while root.property("screenName")=="program":
    idle(); back()
# Тон і сітка без попереджень.
for tone in ("day","night"):
    root.setProperty("live",dict(live,tone=tone))
    root.showProgram("sklo-files"); page=one("filesProgram"); idle()
    programs.files.navigate(str(folder)); idle()
    press("filesGridMode"); wait(lambda:named("filesGrid"))
    item=row("a.pdf"); tap(item,item.width()-30,28)
    assert programs.files.selected==["a.pdf"]
    root.longBack(); wait(lambda:root.property("screenName")=="home")
programs.stop(); view.close(); view.setSource(QUrl()); app.processEvents()
assert not warnings,warnings
'''


class FilesNewLookTests(unittest.TestCase):
    def test_new_look_behaviour(self):
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([sys.executable, "-B", "-c", SCRIPT], cwd=SHELL,
                env={**os.environ, "HOME": home, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
                     "QT_SCALE_FACTOR": "1", "QML_DISABLE_DISK_CACHE": "1", "PYTHONPATH": str(SHELL)},
                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)


if __name__ == "__main__":
    unittest.main()
