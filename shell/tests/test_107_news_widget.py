# SPDX-License-Identifier: GPL-2.0-or-later
"""Картка SKLO News на Домівці: показ, запуск програми, межі для чужого виводу."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SHELL))
LINE = dict(v=1, updated="15:06", working=2, stopped=1, channels=[
    dict(name="Тато з Запоріжжя", phase="published", detail="Опубліковано", quick=3, paused=False),
    dict(name="Тато та Техніка", phase="working", detail="Монтує відео", quick=1, paused=True),
    dict(name="Тато в Мюнхені", phase="idle", detail="Вийде о 17:30", quick=1, paused=False)])
SCRIPT = r'''
import json,os,sys,time
from datetime import datetime,timezone
from pathlib import Path
from PySide6.QtCore import QObject,QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
import news_model
news_model.installed=lambda path:Path(path).is_file()   # the test helper is not owned by root
news_model.NewsSummary.__init__.__kwdefaults__["check"]=news_model.installed
from main import HERE,load_config
from builtin_programs import TILES
from programs_model import ProgramsModel
app=QGuiApplication([])
home=Path(os.environ["HOME"]);helper=home/"widget.py";runs=home/"runs"
def answer(value):helper.write_text("open(%r,'a').write('x')\nprint(%r)"%(str(runs),value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)))
LINE=json.loads(os.environ["LINE"])
now=[1000.0];screen=[True]
def scene(with_news):
    model=ProgramsModel(home=home,sound=False,zone=lambda:timezone.utc,wall=lambda:datetime(2026,12,30,15,6,tzinfo=timezone.utc).timestamp(),
                        vault_screen_on=lambda:screen[0],news_helper=helper if with_news else None)
    model.news._clock=lambda:now[0]
    view=QQuickView();view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView);view.resize(768,1024)
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    live=dict(clock="15:06",date="Середа, 30 грудня",tone=os.environ.get("TONE","night"),volume=11,bluetooth="on",wifi=dict(state="up",arcs=3),battery=dict(state="battery",percent=78,severity="normal"))
    view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,programModel=model,programTiles=list(TILES),asyncAssets=False))
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")));assert view.status()==QQuickView.Status.Ready,view.errors()
    view.show();return model,view
warnings=[]
def items(parent):
    yield parent
    for child in parent.childItems():yield from items(child)
def named(view,name):return [i for i in items(view.rootObject()) if i.objectName()==name and i.isVisible()]
def wait(predicate,seconds=8):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:QTest.qWait(10)
    assert predicate(),"deadline"
def rect(item):
    p=item.mapToScene(QPointF(0,0));return p.x(),p.y(),item.width(),item.height()
def shot(view,name):
    if os.environ.get("SHOT"):QTest.qWait(300);assert view.grabWindow().save(os.environ["SHOT"]+"/"+name+".png")
count=lambda:len(runs.read_text()) if runs.exists() else 0

plain,first=scene(False)
wait(lambda:named(first,"homeReminders"));assert not named(first,"homeNews");place=rect(named(first,"homeReminders")[0])
first.hide()

answer(LINE)
model,view=scene(True);root=view.rootObject()
wait(lambda:len(named(view,"homeNewsChannel"))==3)
# The card stands exactly where the reminders were; the others do not move.
assert rect(named(view,"homeNews")[0])==place and not named(view,"homeReminders"),(rect(named(view,"homeNews")[0]),place)
for x in ("homeCalendar","homeTimer","homeNotes"):assert rect(named(view,x)[0])==rect(first.rootObject().findChild(QObject,x)),x
assert all(rect(i)[2]>=44 and rect(i)[3]>=44 for i in named(view,"homeNewsChannel"))
shot(view,"widget-large")
launched=[];root.launchRequested.connect(launched.append)
p=named(view,"homeNewsChannel")[1].mapToScene(QPointF(20,20));QTest.mouseClick(view,Qt.LeftButton,Qt.NoModifier,QPoint(int(p.x()),int(p.y())))
wait(lambda:launched==["sklo-news"])
# Not more often than every two minutes, never with the screen off or another page in front.
n=count();model.news.refresh();QTest.qWait(300);assert count()==n
now[0]+=130;screen[0]=False;model.news.refresh();QTest.qWait(300);assert count()==n
screen[0]=True;root.setProperty("screenName","apps");now[0]+=130;model.news.refresh();QTest.qWait(300);assert count()==n
answer(dict(v=1,error="MacBook не відповідає"));root.setProperty("screenName","home")
wait(lambda:model.news.property("error")!="");assert count()==n+1 and len(named(view,"homeNewsChannel"))==3   # last known state stays
shot(view,"widget-offline")
root.findChild(QObject,"homePanel").setProperty("clockLarge",False);QTest.qWait(200)
card,below=rect(named(view,"homeNews")[0]),rect(named(view,"homeNotes")[0]);last=rect(named(view,"homeNewsChannel")[2])
assert card[1]+card[3]+16<=below[1]+.01 and last[1]+last[3]<=card[1]+card[3]-16+.01,(card,below,last)
shot(view,"widget-compact")
assert not warnings,warnings
model.stop();plain.stop();print("OK",flush=True);os._exit(0)
'''


class NewsWidget(unittest.TestCase):
    def test_parse(self):
        from news_model import parse
        raw = json.dumps(LINE).encode()
        self.assertEqual(parse(raw)["channels"][1]["paused"], True)
        for bad in (b"", b"x", b"[]", b'{"v":2}', raw + b" " * 9000, json.dumps(dict(LINE, channels=LINE["channels"][:2])).encode(),
                    json.dumps(dict(LINE, channels=[dict(c, phase="<b>") for c in LINE["channels"]])).encode(), json.dumps(dict(LINE, working="x")).encode()):
            self.assertIsNone(parse(bad))
        self.assertEqual(parse(b'{"v":1,"error":"' + b"a" * 500 + b'"}'), {"error": "a" * 160})

    def test_only_root_owned_helper(self):
        from news_model import installed
        with tempfile.NamedTemporaryFile() as f:
            self.assertFalse(installed(f.name))
        self.assertFalse(installed("/nonexistent/widget.py"))

    def test_home(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, LINE=json.dumps(LINE), PYTHONPATH=str(SHELL), QT_QPA_PLATFORM="offscreen",
                       QT_QUICK_BACKEND="software", XDG_CONFIG_HOME=home + "/.config", XDG_CACHE_HOME=home + "/.cache")
            r = subprocess.run([sys.executable, "-B", "-c", SCRIPT], cwd=SHELL, env=env, capture_output=True, text=True, timeout=90)
            self.assertEqual((r.returncode, r.stdout.strip()[-2:]), (0, "OK"), r.stdout + r.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
