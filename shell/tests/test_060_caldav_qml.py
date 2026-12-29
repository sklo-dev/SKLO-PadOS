# SPDX-License-Identifier: GPL-2.0-or-later
"""Real QML integration with synthetic in-process transport and vault."""
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from datetime import timezone
import tempfile,time,sys,threading
from pathlib import Path
from PySide6.QtCore import QUrl,Qt,QPointF,QPoint
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from main import load_config,HERE
from builtin_programs import TILES
from programs_model import ProgramsModel
from settings_model import SettingsModel
from keyboard_bridge import attach_keyboard
from caldav_model import CalDAVModel,LOCKED
from caldav_service import Service
sys.path.insert(0,str(HERE/"tests"))
from test_060_caldav import FakeServer,FakeVault,MASTER,LOGIN,SECRET,BASE,NOW

app=QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    view=QQuickView()
    clock=[100.]
    mono=[100.]
    screen=[True]
    screen_gen=[100]
    model=ProgramsModel(view,home=Path(tmp),sound=False,zone=lambda:timezone.utc,
        wall=lambda:NOW,vault_screen_on=lambda:screen[0])
    settings=SettingsModel(view,fixture=True)
    server=FakeServer()
    vault=FakeVault()
    service=Service(tmp,vault=vault,send=server,wall=lambda:NOW)
    cal=CalDAVModel(model.calendar,home=tmp,zone=lambda:timezone.utc,screen_on=lambda:screen[0],
                   service=service,clock=lambda:clock[0],monotonic=lambda:mono[0],auth=model._vault_auth,screen_generation=lambda:screen_gen[0])
    model.calendar._caldav=cal
    cal.viewChanged.connect(model.calendar.refresh)
    live={"clock":"12:34","date":"Субота","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},"wifi":{"state":"up","arcs":3},"bluetooth":"on","volume":10}
    view.resize(768,1024)
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    bridge=attach_keyboard(view)
    view.setInitialProperties(dict(settings=load_config(HERE/"tests/legacy-shell.json"),live=live,
        screenName="apps",programModel=model,programTiles=list(TILES),settingsModel=settings,asyncAssets=False))
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    def until(pred):
        end=time.monotonic()+5
        while not pred():
            assert time.monotonic()<end,("deadline",cal.status,warnings)
            QTest.qWait(20)
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show()
        until(view.isExposed)
        root=view.rootObject()
        def items(item):
            yield item
            for child in item.childItems():
                yield from items(child)
        def named(name):
            return next((i for i in items(root) if i.objectName()==name and i.isVisible()),None)
        def click(item):
            point=item.mapToScene(QPointF(item.width()/2,item.height()/2))
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,
                             QPoint(round(point.x()),round(point.y())))
        root.showProgram("sklo-calendar")
        until(lambda:named("calendarProgram") and not cal.busy)
        page=named("calendarProgram")
        assert cal.status==LOCKED and not server.calls
        page.setProperty("accountsOpen",True)
        until(lambda:named("caldavMaster"))
        named("caldavMaster").setProperty("text",MASTER)
        click(named("caldavUnlock"))
        until(lambda:cal.unlocked and not cal.busy)
        assert not server.calls
        # The account form uses the actual VaultField controls, and clears
        # credentials before handing a copy to the worker.
        click(named("caldavAdd"))
        until(lambda:named("caldavLogin"))
        # Set generic mode via the actual accounts component.
        form=next(i for i in items(root) if i.property("provider")=="icloud" and i.property("adding") is True)
        form.setProperty("provider","caldav")
        named("caldavServer").setProperty("text",BASE)
        named("caldavLogin").setProperty("text",LOGIN)
        named("caldavPassword").setProperty("text",SECRET)
        form.add()
        until(lambda:not cal.busy and len(cal.accounts)==1)
        assert not form.property("adding")
        assert not named("caldavLogin")
        ident=cal.accounts[0]["id"]
        cid=cal.accounts[0]["calendars"][0]["id"]
        cal.selectCalendar(ident,cid,True,"#654321")
        until(lambda:not cal.busy)
        cal.sync()
        until(lambda:not cal.busy and cal.cacheStatus)
        assert server.thread_ids and all(i!=threading.get_ident() for i in server.thread_ids)
        page.setProperty("accountsOpen",False)
        model.calendar.show("day","2026-12-12")
        until(lambda:len(model.calendar.events)>=3)
        row=next(r for r in model.calendar.events if r.get("readonly"))
        page.edit(row)
        assert not page.property("editor")
        assert not model.calendar.saveEvent(row["id"],"Не можна","2026-12-12T10:00",30,"none",10)
        assert model.calendar.saved_rows==[]
        assert any("лише читання" in str(i.property("text")) for i in items(root))
        count=len(server.calls)
        # Keep the existing five-minute idle rule: actual interaction is
        # required throughout the 30-minute session.
        for _ in range(7):
            clock[0]+=240;mono[0]+=240
            cal.touch();cal.check()
        clock[0]+=119;mono[0]+=119
        cal.touch();cal.check()
        assert len(server.calls)==count
        clock[0]+=1;mono[0]+=1
        cal.check()
        until(lambda:not cal.busy)
        assert len(server.calls)>count
        screen[0]=False
        cal.check()
        until(lambda:not cal.unlocked and vault.db is None)
        assert cal.status==LOCKED
        count=len(server.calls)
        clock[0]+=1800;mono[0]+=1800
        cal.check()
        assert len(server.calls)==count
        screen[0]=True
        cal.check()
        assert not cal.unlocked and len(server.calls)==count
        for _ in range(5):
            cal.unlock("synthetic-wrong")
            until(lambda:not cal.busy)
        assert not cal.canUnlock and cal.cooldown==5
        assert model._vault_auth.begin(clock[0]) is None
        clock[0]+=5;mono[0]+=5
        cal.check()
        assert cal.canUnlock
        cal.unlock(MASTER)
        until(lambda:cal.unlocked and not cal.busy)
        assert model._vault_auth.failures==0
        # A quick blank/wake between polls must also close Calendar's vault.
        screen_gen[0]+=1
        cal.check()
        until(lambda:not cal.unlocked and vault.db is None)
        assert cal.status==LOCKED
        assert screen[0]
        # A transition while already locked clears the actual typed form.
        page.setProperty("accountsOpen",True)
        until(lambda:named("caldavMaster"))
        named("caldavMaster").setProperty("text",MASTER)
        screen_gen[0]+=1
        cal.check()
        assert named("caldavMaster").property("text")==""
        named("caldavMaster").setProperty("text",MASTER)
        screen_gen[0]+=1
        cal.unlock(MASTER)
        assert not cal.busy and not cal.unlocked
        assert named("caldavMaster").property("text")==""
        cal.unlock(MASTER)
        until(lambda:cal.unlocked and not cal.busy)
        known=screen_gen[0]
        screen_gen[0]=None
        cal.check()
        until(lambda:not cal.unlocked and vault.db is None)
        cal.unlock(MASTER);assert not cal.busy
        # Vault created later in the same shell must not fall back to legacy.
        from vault_model import VaultModel
        from vault_fixture import VaultFixture
        peer=VaultModel(store=VaultFixture(),auth=model._vault_auth,screen_on=lambda:screen[0],screen_generation=lambda:screen_gen[0],clock=lambda:clock[0],monotonic=lambda:mono[0])
        try:
            peer.activate()
            assert not peer.screenReady and not peer.canUnlock
            peer.unlock(MASTER,MASTER)
            assert not peer.busy and not peer.unlocked
        finally:peer.stop()
        screen_gen[0]=known
        cal.check()
        cal.unlock(MASTER)
        until(lambda:cal.unlocked and not cal.busy)
        root.back()
        until(lambda:not page.property("accountsOpen"))
        root.back()
        until(lambda:root.property("screenName")=="apps")
        assert not cal._active
        assert not warnings,warnings
    finally:
        model.stop();settings.stop()
        view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
'''


class CalDAVQmlTests(unittest.TestCase):
    def test_060b2_separate_counter_status(self):
        script=r"""
from datetime import timezone
from PySide6.QtCore import QCoreApplication
from caldav_model import CalDAVModel
from types import SimpleNamespace
import tempfile
app=QCoreApplication([])
with tempfile.TemporaryDirectory() as h:
    model=CalDAVModel(home=h,zone=lambda:timezone.utc,screen_on=lambda:True,
                      service=SimpleNamespace(lock=lambda:None))
    model._index=[dict(id="a",provider="caldav",calendars=[dict(id="x"),dict(id="y")])]
    model._snapshots=[
        dict(account="a",calendar="x",data=dict(updated=1800000000,skipped=3,broken=2,unsupported=1,rows=[])),
        dict(account="a",calendar="y",data=dict(updated=1800000000,skipped=4,rows=[]))]
    status=model.cacheStatus
    assert "пошкоджені: 2" in status and "непідтримувані: 1" in status
    assert "не показано (старий кеш): 4" in status
    first,second=model.accounts[0]["calendars"]
    assert (first["skipped"],first["broken"],first["unsupported"])==(3,2,1)
    assert second["skipped"]==4
    model.stop()
"""
        result=subprocess.run([sys.executable,"-B","-c",script],cwd=SHELL,
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen"),capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_account_form_readonly_and_screen_policy(self):
        result=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",QT_QUICK_BACKEND="software"),
            capture_output=True,text=True,timeout=35)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
