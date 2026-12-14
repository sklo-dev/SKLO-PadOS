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
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from PySide6.QtCore import QMimeData,QByteArray,QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from vault_model import VaultModel,MIME,CLIP_WARNING
from vault_fixture import VaultFixture

app=QGuiApplication([])
clock=[0.]
monotonic=[0.]
screen=[True]
screen_gen=[10]
store=VaultFixture()
m=VaultModel(store=store,screen_on=lambda:screen[0],clock=lambda:clock[0],monotonic=lambda:monotonic[0],screen_generation=lambda:screen_gen[0])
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
    # Clipboard manager republishes the same text without our MIME marker.
    app.clipboard().setText("synthetic value")
    assert not app.clipboard().mimeData().hasFormat(MIME)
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
    m.copy("password",ident,"secret");ready()
    app.clipboard().setText("synthetic value")
    # Off and on occurred between polls; bl_power currently says on.
    screen_gen[0]+=1
    m.check();locked()
    assert not app.clipboard().text()
    unlock()
    screen_gen[0]+=1
    before=len(store.calls)
    m.editEntry("password",ident);locked()
    assert len(store.calls)==before
    unlock()
    known=screen_gen[0]
    screen_gen[0]=None
    m.check();locked()
    m.unlock(master,master);assert not m.busy
    screen_gen[0]=known
    m.check();locked()
    unlock()
    m.copy("password",ident,"secret");ready()
    original_clip=m._clipboard
    class Unavailable:
        def mimeData(self):raise RuntimeError("fixture unavailable")
    m._clipboard=Unavailable()
    m._clipboard_changed()
    assert m.clipboardWarning==CLIP_WARNING
    advance(30)
    assert m.clipboardWarning==CLIP_WARNING
    assert m._clip_marker
    m._clipboard=original_clip
    assert original_clip.text()=="synthetic value"
    advance(3)
    assert not original_clip.text() and not m._clip_marker
    m.copy("password",ident,"secret");ready()
    class FailingClear:
        def mimeData(self):return original_clip.mimeData()
        def clear(self):raise RuntimeError("fixture clear failure")
    m._clipboard=FailingClear()
    advance(30)
    assert m._clip_marker and original_clip.text()=="synthetic value"
    advance(3)
    assert m._clip_marker
    m._clipboard=original_clip
    advance(3)
    assert not original_clip.text() and not m._clip_marker
    # A successful clear call is not a successful verification when the
    # returned MIME data is unavailable, even if text() reports empty.
    m.copy("password",ident,"secret");ready()
    class UnknownAfterClear:
        calls=0
        def mimeData(self):
            return None if self.calls else original_clip.mimeData()
        def text(self):return ""
        def clear(self):self.calls+=1
    unknown=UnknownAfterClear();m._clipboard=unknown
    advance(30)
    assert unknown.calls==1 and m._clip_marker and m.clipboardWarning==CLIP_WARNING
    assert m._clip_retries==1
    advance(3)
    assert m._clip_marker and m.clipboardWarning==CLIP_WARNING and m._clip_retries==2
    m._clipboard=original_clip
    original_clip.setText("unrelated fixture")
    assert not m._clip_marker and not m.clipboardWarning
    m.setIdleMinutes(5);ready()
    m.copy("password",ident,"secret");ready()
    class NoOpClear:
        calls=0
        def mimeData(self):return original_clip.mimeData()
        def clear(self):self.calls+=1
    noop=NoOpClear();m._clipboard=noop
    advance(30)
    for _ in range(3):advance(3)
    assert noop.calls==4 and m._clip_marker and m.clipboardWarning==CLIP_WARNING
    advance(30)
    assert noop.calls==4 and original_clip.text()=="synthetic value"
    # Warning survives editor operations, successful save and lock.
    m.newEntry("password")
    assert m.draft and m.clipboardWarning==CLIP_WARNING
    m.saveEntry(dict(title="Second synthetic",login="another fixture",secret="second synthetic"))
    ready()
    assert m.clipboardWarning==CLIP_WARNING and m.notice=="Збережено"
    m.cancelEditor()
    assert m.clipboardWarning==CLIP_WARNING
    m.lock();locked()
    assert m.clipboardWarning==CLIP_WARNING
    unlock()
    second=next(r["id"] for r in m.rows if r["title"]=="Second synthetic")
    # Explicit copy gives exactly four new attempts. Failure never replaces
    # the previous value, and exposes both independent warning and error.
    m.copy("password",second,"secret");ready()
    assert noop.calls==5
    for _ in range(3):advance(3)
    assert noop.calls==8 and m.clipboardWarning==CLIP_WARNING
    assert "не скопійовано" in m.error and not m._pending_copy
    advance(30)
    assert noop.calls==8 and original_clip.text()=="synthetic value"
    # A fresh explicit copy can succeed on a later retry.
    m.copy("password",second,"secret");ready()
    assert noop.calls==9 and m._pending_copy
    m._clipboard=original_clip
    advance(3)
    assert original_clip.text()=="second synthetic" and not m.clipboardWarning
    assert not m._pending_copy and m._clip_marker
    # Exhaust again, then manual exit must preserve the evidence and monitor
    # future screen events without silently restarting automatic retries.
    m._clipboard=noop
    advance(30)
    for _ in range(3):advance(3)
    before=noop.calls
    m.deactivate();locked()
    assert m.clipboardWarning==CLIP_WARNING and m._timer.isActive()
    advance(30);assert noop.calls==before
    screen[0]=False;m.check()
    assert noop.calls==before+1
    for _ in range(3):advance(3)
    assert noop.calls==before+4
    advance(30);assert noop.calls==before+4
    # A sleep after exhaustion is another observed event.
    advance(2,sleep=True)
    assert noop.calls==before+5
    for _ in range(3):advance(3)
    assert noop.calls==before+8
    m._clipboard=original_clip
    original_clip.setText("unrelated fixture")
    assert not m._clip_marker and not m.clipboardWarning and original_clip.text()=="unrelated fixture"
    screen[0]=True;m.activate();unlock()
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
    m.deactivate();locked()
    m.activate()
    assert m.cooldown==5 and not m.canUnlock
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
    # The worker consumes a one-time notice even if a refresh follows.
    original_save=store.save_entry
    warning="Записано, але не вдалося очистити старі резервні копії"
    def save_with_warning(*args):
        original_save(*args)
        store.warning=warning
    store.save_entry=save_with_warning
    m.newEntry("password")
    m.saveEntry(dict(title="Synthetic warning fixture",secret="fixture"))
    ready()
    assert m.notice==warning and store.warning==""
    store.save_entry=original_save
    m.copy("password",ident,"secret");ready()
    assert m.notice=="Скопійовано — очиститься за 30 с"
    # Clearing a stale copy-progress notice must not leave it visible.
    m._notice="Очищення попереднього значення перед копіюванням"
    original_clip.setText("unrelated fixture")
    assert not m.notice and not m._clip_marker
    entered,release=Event(),Event()
    def slow_save(*args):
        entered.set()
        assert release.wait(5)
        original_save(*args)
    store.save_entry=slow_save
    try:
        m.newEntry("password")
        m.saveEntry(dict(title="Synthetic save while locking",secret="fixture"))
        assert entered.wait(2)
        m.lock()
        assert not m.unlocked and not m.draft and not m.rows
        release.set()
        ready();locked()
        store.save_entry=original_save
        unlock()
        assert any(r["title"]=="Synthetic save while locking" for r in m.rows)
    finally:
        release.set()
        store.save_entry=original_save
finally:
    m.stop()

# Conflict directory traversal must not serialize KDBX operations.
with TemporaryDirectory() as tmp:
    entered,release=Event(),Event()
    store2=VaultFixture()
    def summary():
        entered.set()
        assert release.wait(5)
        return (2,11)
    store2.conflict_summary=summary
    separate=VaultModel(home=Path(tmp),store=store2)
    try:
        separate.activate()
        until(entered.is_set)
        until(lambda:separate.canUnlock)
        separate.unlock(master,master)
        until(lambda:separate.unlocked and not separate.busy)
        separate.lock()
        until(lambda:store2.db is None)
        assert not release.is_set()
        release.set()
        until(lambda:"2 · 11 байт" in separate.conflicts)
        def fail_summary():raise OSError("fixture traversal")
        store2.conflict_summary=fail_summary
        separate._refresh_conflicts()
        until(lambda:separate.conflicts=="Не вдалося перевірити конфліктні копії")
        store2.conflict_summary=lambda:(0,0)
        separate._refresh_conflicts()
        until(lambda:separate.conflicts=="")
    finally:
        release.set()
        separate.stop()

# Closing the shell grants one final bounded series even after exhaustion.
with TemporaryDirectory() as tmp:
    closing=VaultModel(home=Path(tmp),store=VaultFixture(),
                       clock=lambda:clock[0],monotonic=lambda:monotonic[0])
    closing.activate()
    closing._write_clip("synthetic closing value")
    noop=NoOpClear();noop.dataChanged=original_clip.dataChanged;closing._clipboard=noop
    closing._restart_clip_cleanup()
    for _ in range(3):
        clock[0]+=3;monotonic[0]+=3;closing.check()
    assert noop.calls==4 and closing.clipboardWarning
    dispatched=[]
    QTimer.singleShot(0,lambda:dispatched.append(True))
    closing.stop()
    assert dispatched==[True]
    assert noop.calls==8 and closing.clipboardWarning
    assert original_clip.text()=="synthetic closing value"
    original_clip.clear()

# Normal UI integration: a fresh model uses the same home after restart.
with TemporaryDirectory() as tmp:
    home=Path(tmp)
    persistent_store=VaultFixture()
    persistent_store.created=True
    persistent_clock=[500.]
    def model():
        return VaultModel(home=home,store=persistent_store,
                          clock=lambda:persistent_clock[0],
                          monotonic=lambda:persistent_clock[0])
    first=model()
    try:
        first.activate()
        until(lambda:first.canUnlock)
        for _ in range(5):
            first.unlock("synthetic wrong master","")
            until(lambda:not first.busy)
        assert first.cooldown==5
    finally:
        first.stop()
    second=model()
    try:
        second.activate()
        until(lambda:second.cooldown==5)
        assert not second.canUnlock
        second.unlock(master,master)
        assert not second.busy and not second.unlocked
        persistent_clock[0]+=5
        second.check()
        assert second.canUnlock
        second.unlock(master,master)
        until(lambda:second.unlocked and not second.busy)
    finally:
        second.stop()
'''
@unittest.skipUnless(importlib.util.find_spec("PySide6"),"Потрібний PySide6")
class VaultModelTests(unittest.TestCase):
    def test_lock_throttle_clipboard_and_codes_visibility(self):
        result=subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
            env={**os.environ,"QT_QPA_PLATFORM":"offscreen","PYTHONPATH":str(SHELL/"tests")+os.pathsep+str(SHELL)},
            capture_output=True,text=True,timeout=40)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
