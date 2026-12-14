# SPDX-License-Identifier: GPL-2.0-or-later
"""047: real QML loading, touch gestures, geometry and timer lifecycle."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QPointF,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import load_config,HERE
from builtin_programs import TILES
from programs_model import ProgramsModel

app=QGuiApplication([])
# Use an injected monotonic clock to prove active elapsed time, not just tick count.
from games_model import GamesModel
from games_logic import Mines, Cards
from unittest.mock import patch
import random
with TemporaryDirectory() as h:
    clock=[10.0]
    game=GamesModel(home=h,monotonic=lambda:clock[0])
    game.setPresented(True)
    game.games["mines"]=Mines(2,random.Random(1))
    game.select("mines")
    game.mine(0,False)
    mines=game.games["mines"]
    assert mines.status=="playing"
    clock[0]=11.6;game._step()
    assert mines.elapsed==1
    game.setPresented(False);clock[0]=111.6
    game.setPresented(True);clock[0]=112.1;game._step()
    assert mines.elapsed==2
    for i in range(mines.size):
        if i not in mines.mines and i not in mines.opened:game.mine(i,False)
    assert mines.status=="won" and game.records["mines"][2]==2
    assert not game.timerRunning
    game.back()
    game.games["cards"]=Cards()
    cards=game.games["cards"]
    cards.homes=[list(range(i*13,i*13+12)) for i in range(4)]
    cards.tableau=[[12],[25],[38],[],[],[],[]]
    cards.hidden=[0]*7;cards.stock=[];cards.waste=[51]
    game.select("cards")
    game.cardHome(0,0)
    assert cards.won and game.records["cards"]==1
    game.finishCards();assert game.records["cards"]==1
    with patch.object(game.store,"save_snapshot",side_effect=OSError("test")):
        assert not game.prepare_close()
        for _ in range(150):
            if game.saveFailed:break
            QTest.qWait(20)
        assert game.saveFailed
        game.discardUnsaved()
        assert game.prepare_close()
    game.close()
with TemporaryDirectory() as h:
    from threading import Event,get_ident
    from time import monotonic
    game=GamesModel(home=h);game.setPresented(True);game.select("merge")
    g=game.games["merge"];g.board=[2,2]+[0]*14
    entered=Event();release=Event();snapshots=[];thread_ids=[]
    original=game.store.save_snapshot
    def slow(snapshot):
        snapshots.append(snapshot);thread_ids.append(get_ident());entered.set()
        assert release.wait(5)
        original(snapshot)
    results=[];game.closeReady.connect(results.append)
    with patch.object(game.store,"save_snapshot",side_effect=slow):
        assert not game.save()
        assert entered.wait(1)
        assert thread_ids[0]!=get_ident()
        game.direction("left")
        assert snapshots[0]["games"]["merge"]["score"]==0 and g.score==4
        assert not game.prepare_close()
        # Simulate the deadline without waiting 3s; do not allow discard
        # while the original writer can still replace the file.
        game._close_timeout()
        assert results==[False] and not game.saveFailed
        game.discardUnsaved();assert not game._discard
        assert not game.prepare_close()
        release.set()
        deadline=monotonic()+3
        while results!=[False,True] and monotonic()<deadline:QTest.qWait(20)
        assert results==[False,True],results
        assert [x["games"]["merge"]["score"] for x in snapshots]==[0,4]
        assert game.store.load()[1]["merge"].score==4
    game.close()
with TemporaryDirectory() as h:
    from threading import Timer,Event
    from time import monotonic
    game=GamesModel(home=h);game.setPresented(True);game.select("cards")
    g=game.games["cards"]
    entered=Event();release=Event();completed=Event();snapshots=[]
    nested={"values":[[1,2]]}
    with patch.object(g,"state",return_value=nested):
        copied=game._snapshot()
    nested["values"][0].append(3)
    assert copied["games"]["cards"]=={"values":[[1,2]]}
    original=game.store.save_snapshot
    def slow(snapshot):
        snapshots.append(snapshot)
        if len(snapshots)==1:
            entered.set();assert release.wait(8)
        original(snapshot)
        if len(snapshots)==2:completed.set()
    with patch.object(game.store,"save_snapshot",side_effect=slow):
        game.save();assert entered.wait(1)
        first=[x[:] for x in g.tableau]
        g.tableau[0].append(51);game._changed()
        assert snapshots[0]["games"]["cards"]["tableau"]==first
        # Restore a valid deck and create a real final state.
        g.tableau=first;game.deal()
        final=g.state()
        start=monotonic()
        timer=Timer(3.2,release.set);timer.start()
        game.close()
        assert monotonic()-start<3.5
        assert completed.wait(3)
        timer.join()
        assert snapshots[1]["games"]["cards"]==final
with TemporaryDirectory() as h:
    game=GamesModel(home=h);game.setPresented(True);game.select("merge")
    game.close()
    path=Path(h)/".config/sklo-shell/games.json";before=path.read_bytes()
    with patch("games_store.read_file",side_effect=OSError("read failure")):
        blocked=GamesModel(home=h)
    assert blocked.store.read_failed and "заблоковано" in blocked.warning
    blocked.setPresented(True);blocked.select("merge");blocked.close()
    assert path.read_bytes()==before
with TemporaryDirectory() as h:
    screen=[True]
    model=ProgramsModel(home=h,sound=False,vault_screen_on=lambda:screen[0])
    view=QQuickView()
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    live={"clock":"12:34","date":"Субота","tone":"night",
          "today":{"day":"12","month":"Грудень","weekday":"Субота"},
          "battery":{"state":"battery","percent":84,"severity":"normal"},
          "wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":11}
    view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),
        live=live,screenName="apps",programTiles=list(TILES),asyncAssets=False,programModel=model))
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    view.show();QTest.qWait(80)

    def items(item):
        yield item
        for child in item.childItems():
            yield from items(child)

    def named(name):
        return [i for i in items(root) if i.objectName()==name and i.isVisible()]

    def click(item,x=None,y=None,hold=0):
        p=item.mapToScene(QPointF(item.width()/2 if x is None else x,item.height()/2 if y is None else y)).toPoint()
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        if hold:QTest.qWait(hold)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        QTest.qWait(30)

    def drag(item,x,y,x2,y2):
        p=item.mapToScene(QPointF(x,y)).toPoint()
        q=item.mapToScene(QPointF(x2,y2)).toPoint()
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        QTest.mouseMove(view,q,30)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,q)
        QTest.qWait(50)

    def field():
        return named("gamesBoard")[0]

    def buttons():
        return named("gamesAction")

    def action(label):
        click(next(i for i in buttons() if i.property("label")==label))

    def menu_back():
        root.back()
        QTest.qWait(40)
        assert model.games.kind==""
        assert not model.games.timerRunning
        assert len(named("gamesTile"))==4

    def choose(kind):
        click(next(i for i in named("gamesTile") if i.property("modelData")==kind))
        assert model.games.kind==kind,model.games.kind
        assert all(i.height()>=48 and i.width()>=48 for i in buttons())
        assert not view.grabWindow().isNull()

    assert model.games is None
    root.showProgram("sklo-games");QTest.qWait(100)
    assert model.games is not None
    assert len(named("gamesTile"))==4
    assert all(i.height()>=48 and i.width()>=48 for i in named("gamesTile"))

    choose("merge")
    g=model.games.games["merge"];g.board=[2,2]+[0]*14
    model.games.changed.emit();QTest.qWait(30)
    f=field()
    drag(f,f.width()*.6,f.height()*.5,f.width()*.3,f.height()*.5)
    assert g.score==4,g.state()
    action("Скасувати")
    assert g.board==[2,2]+[0]*14 and g.score==0
    assert not model.games.timerRunning
    menu_back()

    choose("mines")
    model.games.restart(2);QTest.qWait(80)
    f=field()
    assert f.property("logicalCells")==240
    assert len(list(items(f)))<=4,len(list(items(f)))
    cell=f.property("cell");x=f.property("gridLeft")+cell*.5;y=f.property("gridTop")+cell*.5
    click(f,x,y,hold=650)
    g=model.games.games["mines"]
    assert g.flags=={0} and g.mines is None,g.state()
    click(f,x,y,hold=650)
    assert not g.flags
    click(f,x,y)
    assert 0 in g.opened and 0 not in g.mines
    assert model.games.timerRunning
    portrait=cell
    view.resize(1024,768);QTest.qWait(120)
    f=field()
    assert f.property("transposed"),(f.width(),f.height())
    landscape=f.property("cell")
    assert all(i.height()>=48 and i.width()>=48 for i in buttons())
    action("Збільшити")
    assert f.property("cell")>=48,f.property("cell")
    assert not view.grabWindow().isNull()
    print("Mines 240: board QQuickItems =",len(list(items(f))),"fit portrait =",portrait,"fit landscape =",landscape,"zoom =",f.property("cell"))
    view.resize(768,1024);QTest.qWait(100)
    menu_back()

    root.setProperty("live",{**live,"tone":"day"});QTest.qWait(150)
    choose("cards")
    g=model.games.games["cards"]
    g.tableau=[[24,10],[12],[],[],[],[],[]];g.hidden=[0]*7
    g.stock=[i for i in range(52) if i not in (24,10,12)]
    g.waste=[];g.homes=[[],[],[],[]]
    model.games.changed.emit();QTest.qWait(50)
    f=field();w=f.property("cardW");x=f.property("cardLeft");y=f.property("tableauY")
    drag(f,x+w*.4,y+6,x+w+6+w*.4,y+25)
    assert g.tableau[1]==[12,24,10],g.tableau
    click(f,x+w*.5,2+f.property("cardH")*.5)
    assert len(g.waste)==1
    # Record actual QML drawing calls on a synthetic canvas context.
    engine=view.engine()
    engine.globalObject().setProperty("fixtureBoard",engine.newQObject(f))
    def stock_labels():
        result=engine.evaluate("""(function(){
            const calls=[], ctx={fillText:(t,x,y)=>calls.push([t,x,y])};
            for(const method of ["beginPath","moveTo","lineTo","quadraticCurveTo","closePath",
                "fill","stroke","arc","save","translate","rotate","bezierCurveTo","restore","fillRect"])
                ctx[method]=()=>{};
            fixtureBoard.cards(ctx);
            const x=fixtureBoard.cardLeft+fixtureBoard.cardW/2, y=2+fixtureBoard.cardH/2;
            return calls.filter(c=>Math.abs(c[1]-x)<.01&&Math.abs(c[2]-y)<.01).map(c=>c[0]);
        })()""")
        assert not result.isError(),result.toString()
        return result.toVariant()
    assert stock_labels()==[str(len(g.stock))]
    g.waste.extend(g.stock);g.stock=[]
    model.games.changed.emit();QTest.qWait(30)
    assert stock_labels()==["Знову"],stock_labels()
    assert not model.games.timerRunning
    menu_back()

    choose("snake")
    g=model.games.games["snake"]
    action("Почати")
    assert model.games.timerRunning
    head=g.body[0]
    QTest.keyClick(view,Qt.Key.Key_Left if field().property("transposed") else Qt.Key.Key_Up)
    QTest.qWait(340)
    assert g.body[0]!=head and g.direction=="up",g.state()
    f=field()
    # Portrait board may transpose according to available height; swipe in
    # the displayed coordinates corresponding to the logical right.
    if f.property("transposed"):
        drag(f,f.width()*.5,f.height()*.3,f.width()*.5,f.height()*.6)
    else:
        drag(f,f.width()*.3,f.height()*.5,f.width()*.6,f.height()*.5)
    QTest.qWait(220)
    assert g.direction=="right",g.state()
    # Hidden workspace and all overlays stop the timer and save.
    root.setProperty("homeWorkspace",False);QTest.qWait(40)
    assert not model.games.timerRunning and g.paused
    body=g.body[:];QTest.qWait(350);assert g.body==body
    root.setProperty("homeWorkspace",True);QTest.qWait(40)
    assert not model.games.timerRunning
    model.games.pauseSnake();assert model.games.timerRunning
    screen[0]=False;QTest.qWait(350)
    assert not model.games.timerRunning and g.paused
    screen[0]=True;model.tick();QTest.qWait(20)
    model.games.pauseSnake();assert model.games.timerRunning
    root.setProperty("layered",True)
    root.setProperty("shadeOpen",True);QTest.qWait(40)
    assert not model.games.timerRunning
    root.setProperty("shadeOpen",False);QTest.qWait(40)
    model.games.pauseSnake();assert model.games.timerRunning
    root.setProperty("switcherModel",{"opened":True});QTest.qWait(40)
    assert not model.games.timerRunning
    root.setProperty("switcherModel",None);root.setProperty("layered",False);QTest.qWait(40)
    assert not model.games.timerRunning and g.paused
    menu_back()
    root.closeProgram("apps");QTest.qWait(80)
    assert model.games is None
    assert (Path(h)/".config/sklo-shell/games.json").is_file()
    root.showProgram("sklo-games");QTest.qWait(80)
    choose("merge")
    assert model.games.games["merge"].board==[2,2]+[0]*14
    assert model.games.records["merge"]==4
    root.back();QTest.qWait(30);root.closeProgram("apps");QTest.qWait(40)
    view.close();model.stop()
    assert not warnings,warnings
    print("QML smoke passed")
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"),"PySide6 required")
class GamesQmlTests(unittest.TestCase):
    def test_061_3_oversized_file_survives_play_and_close(self):
        script=r"""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtGui import QGuiApplication
from games_model import GamesModel
from games_store import MAX_BYTES
from unittest.mock import patch
app=QGuiApplication([])
with TemporaryDirectory() as h:
    path=Path(h)/".config/sklo-shell/games.json"
    path.parent.mkdir(parents=True,mode=0o700)
    path.parent.chmod(0o700)
    before=b" "*MAX_BYTES+b"x"
    path.write_bytes(before);path.chmod(0o600)
    for _ in range(2):
        game=GamesModel(home=h)
        try:
            assert game.store.read_failed and "заблоковано" in game.warning
            with patch.object(game.store,"save_snapshot",wraps=game.store.save_snapshot) as writer:
                game.setPresented(True);game.select("merge")
                game.games["merge"].board=[2,2]+[0]*14
                game.direction("left")
                assert game.games["merge"].score==4
                game.back()
                game.setPresented(False)
                assert game.prepare_close()
                game.close()
                writer.assert_not_called()
            assert path.read_bytes()==before
        finally:game.close()
"""
        result=subprocess.run([sys.executable,"-B","-c",script],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software"},
            capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_061b1_discard_prompt_does_not_retry_write(self):
        script=r"""
from pathlib import Path
from tempfile import TemporaryDirectory
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from games_model import GamesModel
from unittest.mock import patch
from time import monotonic
app=QGuiApplication([])
with TemporaryDirectory() as h:
    game=GamesModel(home=h)
    game.setPresented(True);game.select("merge")
    g=game.games["merge"];g.board=[2,2]+[0]*14
    def until(check):
        end=monotonic()+3
        while not check():
            assert monotonic()<end
            QTest.qWait(20)
    game.save();until(lambda:game._job is None)
    path=Path(h)/".config/sklo-shell/games.json"
    before=path.read_bytes()
    game.direction("left")
    with patch.object(game.store,"save_snapshot",side_effect=OSError("fixture")) as failure:
        assert not game.prepare_close()
        until(lambda:game.saveFailed)
        failure.assert_called_once()
    # QML's gameVisible becomes false when requestDiscard opens the dialog.
    # This test exercises the actual QML functions as well as the model.
    from main import HERE
    from PySide6.QtQml import QQmlComponent
    view=QQuickView()
    view.resize(768,1024)
    component=QQmlComponent(view.engine(),QUrl.fromLocalFile(str(HERE/"qml/Theme.qml")))
    theme=component.create()
    assert theme is not None,component.errors()
    view.setInitialProperties({"theme":theme,"typeface":"sans-serif","controller":game})
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/GamesProgram.qml")))
    assert view.rootObject() is not None,view.errors()
    page=view.rootObject()
    view.show();QTest.qWait(30)
    assert game.saveFailed
    closed=[]
    def close():
        closed.append(True)
        assert game.prepare_close()
        game.close()
    page.closeRequested.connect(close)
    with patch.object(game.store,"save_snapshot",wraps=game.store.save_snapshot) as writer:
        page.requestDiscard()
        QTest.qWait(100)
        assert page.property("confirming") and game.saveFailed
        assert game._job is None and path.read_bytes()==before
        writer.assert_not_called()
        page.restart()
        QTest.qWait(30)
        assert closed==[True] and game._discard
        assert path.read_bytes()==before
        writer.assert_not_called()
    view.close()
"""
        result=subprocess.run([sys.executable,"-B","-c",script],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software"},
            capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_real_main_touch_geometry_and_lifecycle(self):
        result=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software"},
            capture_output=True,text=True,timeout=35)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn("Context2D:",result.stderr)
        self.assertNotIn("GamesProgram.qml:",result.stderr)
        self.assertIn("QML smoke passed",result.stdout)


if __name__=="__main__":
    unittest.main()
