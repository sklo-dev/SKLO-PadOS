# SPDX-License-Identifier: GPL-2.0-or-later
"""048 model: offscreen Qt, fake store, deterministic screen/suspend/idle."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import time
from threading import Event
from PySide6.QtCore import QMimeData,QByteArray
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from vault_model import VaultModel,MIME
from vault_fixture import VaultFixture

app=QGuiApplication([])
clock=[0.]
monotonic=[0.]
screen=[True]
store=VaultFixture()
m=VaultModel(store=store,screen_on=lambda:screen[0],clock=lambda:clock[0],monotonic=lambda:monotonic[0])
master="Synthetic vault master 048"
def until(predicate):
    end=time.monotonic()+3
    while not predicate():
        assert time.monotonic()<end,"deadline"
        QTest.qWait(5)
def advance(n,sleep=False):
    clock[0]+=n
    if not sleep:monotonic[0]+=n
    m.check()
def unlock():
    m.unlock(master,master)
    until(lambda:m.unlocked and not m.busy)
def ready():
    until(lambda:not m.busy)
def locked():
    assert not m.unlocked and not m.rows and not m.draft and not m.codes
    until(lambda:store.db is None)
try:
    m.activate()
    unlock()
    m.newEntry("password")
    m.saveEntry(dict(title="Synthetic account",login="synthetic",secret="synthetic value"))
    ready()
    assert len(m.rows)==1
    ident=m.rows[0]["id"]
    m.editEntry("password",ident);ready()
    assert m.draft["secret"]=="synthetic value"
    m.cancelEditor()
    m.copy("password",ident,"secret");ready()
    assert app.clipboard().text()=="synthetic value"
    advance(29)
    assert app.clipboard().text()=="synthetic value"
    advance(1)
    assert not app.clipboard().text()
    m.copy("password",ident,"secret");ready()
    app.clipboard().setText("some other fixture")
    advance(30)
    assert app.clipboard().text()=="some other fixture"
    m.copy("password",ident,"secret");ready()
    marker=bytes(app.clipboard().mimeData().data(MIME))
    mime=QMimeData();mime.setText("changed fixture");mime.setData(MIME,QByteArray(marker))
    app.clipboard().setMimeData(mime)
    advance(30)
    assert app.clipboard().text()=="changed fixture"
    m.copy("password",ident,"secret");ready()
    m.deactivate();locked()
    advance(30)
    assert not app.clipboard().text()
    m.activate();unlock()
    m.setIdleMinutes(1);ready()
    m.editEntry("password",ident);ready()
    advance(59)
    assert m.unlocked
    advance(1);locked()
    unlock()
    # Timer not dispatched yet: touch itself must not extend expired session.
    clock[0]+=60;monotonic[0]+=60
    m.touch();locked()
    unlock()
    m.copy("password",ident,"secret");ready()
    assert app.clipboard().text()=="synthetic value"
    advance(1)
    screen[0]=False;m.check();locked()
    assert not app.clipboard().text()
    screen[0]=True;m.check();unlock()
    m.copy("password",ident,"secret");ready()
    assert app.clipboard().text()=="synthetic value"
    advance(2,sleep=True);locked()
    assert not app.clipboard().text()
    unlock()
    m.setVisible(False);locked()
    m.setVisible(True)
    # A worker completing after lock cannot restore decrypted UI.
    store.slow=Event()
    m.unlock(master,master)
    m.lock()
    store.slow.set();ready();locked()
    store.slow=None
    for _ in range(5):
        m.unlock("synthetic wrong master","")
        ready()
    assert m.cooldown==5
    m.unlock(master,master);assert not m.busy
    advance(5)
    m.unlock("synthetic wrong master","");ready()
    assert m.cooldown==10
    advance(10);unlock()
    assert m.cooldown==0
    m.selectTab("totp");ready();m.check();ready()
    assert any(k=="codes" for k,v in store.calls)
    m.selectTab("password");ready()
    before=sum(k=="codes" for k,v in store.calls)
    m.check();ready()
    assert sum(k=="codes" for k,v in store.calls)==before
finally:
    m.stop()
'''
@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class VaultModelTests(unittest.TestCase):
    def test_lock_throttle_clipboard_and_codes_visibility(self):
        result=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","PYTHONPATH":str(SHELL/"tests")+os.pathsep+str(SHELL)},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
