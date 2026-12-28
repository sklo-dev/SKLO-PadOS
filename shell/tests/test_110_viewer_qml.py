# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 5б нового вигляду: окрема програма «Перегляд»."""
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
from PySide6.QtGui import QGuiApplication,QImage,QPainter,QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import isValid,delete
from main import HERE,load_config,external_settings,migrate_file_apps
from builtin_programs import TILES
from programs_model import ProgramsModel
from files_model import PreviewProvider
from keyboard_bridge import attach_keyboard
from screenshot_backend import FOLDER

app=QGuiApplication([])
home=Path(os.environ["HOME"])
folder=home/"Проби"; folder.mkdir(mode=0o700)
for index in range(30):
    (folder/f"a{index:02}.zip").write_bytes(b"0")
(folder/"z-note.txt").write_text("\n".join(f"Рядок {n}" for n in range(200)),encoding="utf-8")
def picture(path,color):
    image=QImage(600,800,QImage.Format.Format_RGB32); image.fill(QColor(color))
    painter=QPainter(image); painter.fillRect(100,100,200,200,QColor("#7fe2cc")); painter.end()
    assert image.save(str(path)); path.chmod(0o600)
picture(folder/"z-one.png","#224466"); picture(folder/"z-two.png","#663322")
(home/"Pictures").mkdir(mode=0o700); (home/"Pictures"/FOLDER).mkdir(mode=0o700)
screen_path=home/"Pictures"/FOLDER/"Знімок екрана 2026-12-11 о 13.08.42.png"
picture(screen_path,"#112233")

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
def wait(predicate,seconds=8):
    deadline=time.monotonic()+seconds
    while not predicate() and time.monotonic()<deadline:QTest.qWait(10)
    assert predicate(),("deadline",warnings,root.property("programId"))
def one(name):
    wait(lambda:named(name)); return named(name)[0]
def variant(value): return value.toVariant() if hasattr(value,"toVariant") else value
def point(item,x=None,y=None):
    return item.mapToScene(QPointF(item.width()/2 if x is None else x,item.height()/2 if y is None else y)).toPoint()
def tap(item):
    assert item.isEnabled(),item.objectName()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point(item))
    QTest.qWait(60)
def idle(): wait(lambda:not programs.files.busy); QTest.qWait(60)
def program(): return root.property("programId")
def back(): root.back(); QTest.qWait(60)
def released():
    assert not programs.files.preview and not programs.files.previewText and not programs.files.previewSource
    assert provider.image.isNull()
def shot(name):
    target=os.environ.get("SKLO_SHOTS")
    if target:
        for tone in ("day","night"):
            root.setProperty("live",dict(live,tone=tone)); QTest.qWait(500)
            assert view.grabWindow().save(f"{target}/{name}-{tone}.png")
        root.setProperty("live",live); QTest.qWait(300)

# Із сітки без файла: чесний порожній стан і перехід у «Файли».
assert any(t["app_id"]=="sklo-viewer" and t["name"]=="Перегляд" for t in TILES)
root.showProgram("sklo-viewer")
assert one("viewerEmpty").property("text")=="Нічого не відкрито" and not named("filesProgram")
assert programs.files is None
shot("viewer-empty")
tap(one("viewerOpenFiles")); wait(lambda:program()=="sklo-files" and named("filesProgram")); idle()
assert programs.files.path==str(home)
back(); wait(lambda:root.property("screenName")=="apps")

# Файли → Перегляд → Файли: та сама сторінка, тека, сортування й прокрутка.
root.showProgram("sklo-files"); page=one("filesProgram"); idle()
programs.files.navigate(str(folder)); idle()
programs.files.cycleSort(); idle(); programs.files.cycleSort(); idle()
order=(programs.files.sort,programs.files.reverse)
assert order!=("name",False)
programs.files.cycleSort(); idle(); programs.files.cycleSort(); idle(); programs.files.cycleSort(); idle(); programs.files.cycleSort(); idle()
assert programs.files.sort=="name" and not programs.files.reverse
listing=one("filesList"); listing.setProperty("contentY",listing.property("contentHeight")-listing.height())
QTest.qWait(100); offset=listing.property("contentY"); assert offset>200
def open_from_files(name):
    idle()
    wait(lambda:any(variant(i.property("modelData"))["name"]==name for i in named("fileRow")))
    tap(next(i for i in named("fileRow") if variant(i.property("modelData"))["name"]==name))
    wait(lambda:page.property("dialog")=="open")
    assert one("filesOpenWith").property("label")=="Відкрити у «Перегляд»"
    tap(one("filesOpenWith"))
    wait(lambda:program()=="sklo-viewer" and named("viewerProgram") and not programs.files.busy)
open_from_files("z-one.png")
assert not named("filesProgram") and isValid(page)
assert one("filesTitle").property("text")=="z-one.png" and not named("viewerEmpty")
assert not provider.image.isNull()
def kept():
    wait(lambda:program()=="sklo-files" and named("filesProgram"))
    assert named("filesProgram")[0] is page or named("filesProgram")[0]==page
    assert isValid(listing) and abs(listing.property("contentY")-offset)<1,listing.property("contentY")
    assert programs.files.path==str(folder) and programs.files.sort=="name"
    released()

# Гортання, подвійний дотик, копіювання шляху.
tap(one("viewerNext")); wait(lambda:programs.files.previewName=="z-two.png")
tap(one("viewerPrevious")); wait(lambda:programs.files.previewName=="z-one.png"); idle()
photo=one("viewerImage")
def double():
    QTest.qWait(600)
    QTest.mouseDClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point(photo.parentItem()))
    QTest.qWait(80)
double(); assert abs(photo.property("scale")-2.5)<.01,photo.property("scale")
double(); assert abs(photo.property("scale")-1)<.01
tap(one("viewerCopyPath")); assert app.clipboard().text()==str(folder/"z-one.png")
shot("viewer-image")
back(); kept()

# Текст: розмір шрифту, прокрутка, кнопка «Закрити».
open_from_files("z-note.txt")
text=one("viewerText"); assert text.property("readOnly")
before=text.property("font").pixelSize(); tap(one("viewerLarger")); assert text.property("font").pixelSize()==before+2
tap(one("viewerSmaller")); assert text.property("font").pixelSize()==before
scroll=one("viewerTextScroll"); assert scroll.property("contentHeight")>scroll.height()
shot("viewer-text")
tap(one("filesViewerClose")); kept()

# «Додому» з перегляду звільняє все.
open_from_files("z-one.png")
root.longBack(); wait(lambda:root.property("screenName")=="home")
released()
assert not programs.files.active and not programs.files.rows
assert not named("viewerProgram") and not named("filesProgram")

# Знімок із Домівки: «Назад» повертає на Домівку.
root.openScreenshot(str(screen_path))
wait(lambda:program()=="sklo-viewer" and programs.files.preview=="image" and not programs.files.busy)
assert one("filesTitle").property("text")==screen_path.name and not named("filesProgram")
assert not programs.files.rows
shot("viewer-screenshot")
back(); wait(lambda:root.property("screenName")=="home"); released()
assert not programs.files.active

# Знімок, відкритий поверх «Файлів»: «Назад» — у ту саму теку.
root.setProperty("screenName","apps")
root.showProgram("sklo-files"); page=one("filesProgram"); idle()
programs.files.navigate(str(folder)); idle()
listing=one("filesList"); listing.setProperty("contentY",300); QTest.qWait(100); offset=listing.property("contentY")
root.openScreenshot(str(screen_path))
wait(lambda:program()=="sklo-viewer" and programs.files.preview=="image" and not programs.files.busy)
assert programs.files.path==str(folder)
back(); kept()
back(); wait(lambda:programs.files.path==str(home) and not programs.files.busy)
back(); wait(lambda:root.property("screenName")=="apps")
programs.stop(); view.close(); view.setSource(QUrl()); app.processEvents(); delete(view)
assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class ViewerTests(unittest.TestCase):
    def test_open_return_and_release(self):
        with tempfile.TemporaryDirectory() as home:
            result = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-c", SCRIPT], cwd=SHELL,
                env={**os.environ, "HOME": home, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
                     "QT_SCALE_FACTOR": "1", "QML_DISABLE_DISK_CACHE": "1", "PYTHONPATH": str(SHELL)},
                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)


if __name__ == "__main__":
    unittest.main()
