# SPDX-License-Identifier: GPL-2.0-or-later
"""Offscreen exercise of the real Main/ProgramPanel/TerminalProgram path."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import tempfile
from pathlib import Path
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from terminal_model import TerminalModel

class Thread:
    def is_alive(self): return False
    def join(self, timeout=None): pass

class FakeSession:
    def __init__(self, cols, rows, home=None):
        self.size = (cols, rows)
        self.alive = True
        self.thread = Thread()
        self.sent = []
        self.pages = []
        self.snap = (1, (((0, 4, 'test', '', '', False, False, False, False, False),),), 4, 0, False, False)
    def state(self): return self.snap, self.alive, '', (False, True)
    def resize(self, cols, rows): self.size = (cols, rows)
    def send(self, data): self.sent.append(data); return self.alive
    def page(self, direction): self.pages.append(direction)
    def close(self): self.alive = False

app = QGuiApplication([])
with tempfile.TemporaryDirectory() as home:
    view = QQuickView()
    model = ProgramsModel(view, home=Path(home), sound=False)
    model._terminal = TerminalModel(model, home=Path(home), factory=FakeSession)
    model._terminal.exitReady.connect(model.closeReady.emit)
    terminal = model._terminal
    config = external_settings(load_config(HERE/'config/shell.example.json'))
    config['terminal_in_dock'] = True
    live={'clock':'12:34','date':'Середа','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.resize(768,1024)
    view.setInitialProperties({'settings':config,'live':live,'screenName':'home','asyncAssets':False,
                               'programModel':model,'programTiles':list(TILES)})
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    def until(predicate):
        for _ in range(300):
            if predicate(): return
            QTest.qWait(10)
        raise AssertionError('deadline')
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/'qml/Main.qml')))
        assert view.status()==QQuickView.Status.Ready, view.errors()
        root=view.rootObject(); view.show(); until(view.isExposed)
        keyboard=[]; launches=[]
        root.showKeyboardRequested.connect(lambda:keyboard.append(True))
        root.launchRequested.connect(launches.append)
        def items(item):
            yield item
            for child in item.childItems(): yield from items(child)
        def find(name):
            return next((i for i in items(root) if i.objectName()==name and i.isVisible()),None)
        def tap(item):
            point=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
        root.showProgram('sklo-terminal')
        until(lambda:find('terminalProgram') is not None)
        assert not keyboard and not launches
        assert terminal.rows.rowCount()==1
        session=terminal.current()
        assert not find('terminalInput').hasActiveFocus()
        tap(find('terminalDisplay'))
        until(lambda:find('terminalInput').hasActiveFocus())
        assert keyboard == [True]
        QTest.keyClick(view,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier)
        assert session.sent[-1]==b'\x03',session.sent
        QTest.keyClick(view,Qt.Key.Key_Escape)
        assert session.sent[-1]==b'\x1b'
        terminal.copyRows(0,0)
        assert app.clipboard().text()=='test'
        app.clipboard().setText('echo test')
        terminal.requestPaste(); assert terminal.confirmation=='paste'
        terminal.accept(); assert session.sent[-1]==b'\x1b[200~echo test\x1b[201~'
        for _ in range(5): terminal.add()
        assert len(terminal.tabs)==4 and not terminal.canAdd
        terminal.choose(0); assert terminal.current() is session
        terminal.requestClose(); assert terminal.confirmation=='tab'
        terminal.cancel(); assert session.alive
        terminal.requestClose(); terminal.accept(); assert not session.alive
        root.setProperty('live',dict(live,tone='day'))
        QTest.qWait(50)
        root.closeProgram('home'); assert terminal.confirmation=='exit'
        terminal.cancel(); assert root.property('screenName')=='program'
        root.closeProgram('home'); terminal.accept()
        until(lambda:root.property('screenName')=='home')
        assert not terminal.tabs and not launches
        assert find('terminalProgram') is None
    finally:
        model.stop(); view.close(); view.setSource(QUrl()); app.processEvents(); delete(view)
    assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec('PySide6'), 'Потрібний PySide6')
class TerminalQml(unittest.TestCase):
    def test_real_qml_with_fake_sessions(self):
        result=subprocess.run([sys.executable,'-B','-X','faulthandler','-c',SCRIPT],cwd=SHELL,
                              env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software',
                                   'QT_SCALE_FACTOR':'1','QML_DISABLE_DISK_CACHE':'1'},
                              capture_output=True,text=True,timeout=35)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
