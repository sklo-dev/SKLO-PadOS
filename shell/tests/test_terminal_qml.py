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
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QGuiApplication, QInputMethodEvent
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES
from dock_model import decorated_dock
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from switcher_controller import SwitcherController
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
        self.snap = (1, (row('test'), row('')), 4, 0, False, False)
    def state(self): return self.snap, self.alive, '', (False, True)
    def resize(self, cols, rows): self.size = (cols, rows)
    def send(self, data): self.sent.append(data); return self.alive
    def page(self, direction): self.pages.append(direction)
    def close(self): self.alive = False

def row(text, bg=''):
    return ((0, 60, text.ljust(60), '', bg, False, False, False, False, False, ()),)

class Launcher:
    def __init__(self):
        self.stopping = Event()
        self.focused = []

    def show_power_menu(self, opened): pass
    def clear_power_menu(self): pass
    def checked_tree(self): return {'type':'root','nodes':[{'id':11,'app_id':'qterminal','pid':999999}]}
    def _focus_app(self, command):
        self.focused.append(command)
        return True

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
    dock = decorated_dock(config, ['qterminal'])
    view.setInitialProperties({'settings':config,'live':live,'screenName':'home','asyncAssets':False,
                               'programModel':model,'programTiles':list(TILES),'dockModel':dock})
    warnings=[]
    worker = ThreadPoolExecutor(max_workers=1)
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
        def property_value(item, name):
            value = item.property(name)
            return value.toVariant() if hasattr(value, 'toVariant') else value
        def terminal_tiles():
            return [item for item in property_value(root, 'displayDockModel')['items']
                    if item['app_id'] in ('qterminal', 'sklo-terminal')]
        tiles = terminal_tiles()
        assert [item['app_id'] for item in tiles] == ['sklo-terminal', 'qterminal'], tiles
        assert tiles[1]['running'] and [entry['action'] for entry in tiles[1]['menu']] == ['close'], tiles
        assert property_value(root, 'displayDockModel')['hasExtra']
        root.setProperty('settings', dict(config, terminal_in_dock=False))
        assert [item['app_id'] for item in terminal_tiles()] == ['qterminal']
        root.setProperty('settings', config)
        root.setProperty('dockModel', decorated_dock(config, []))
        assert [item['app_id'] for item in terminal_tiles()] == ['sklo-terminal']
        root.setProperty('dockModel', decorated_dock(config, [], {'states':{'qterminal':'opening'}}))
        assert terminal_tiles()[1]['state'] == 'opening'
        root.setProperty('dockModel', dock)

        launcher = Launcher()
        switcher = SwitcherController(root, SimpleNamespace(menuOpen=False, dialog={}),
                                      launcher, worker, {'qterminal':config['apps'][0]}, view)
        root.setProperty('switcherModel', switcher)
        root.showProgram('sklo-terminal')
        until(lambda:find('terminalProgram') is not None)
        assert not keyboard and not launches
        assert terminal.rows.rowCount()==2
        assert sum(i.objectName() == 'terminalGrid' for i in items(root)) == 1
        session=terminal.current()
        assert not find('terminalInput').hasActiveFocus()
        tap(find('terminalDisplay'))
        until(lambda:find('terminalInput').hasActiveFocus())
        assert keyboard == [True]
        QTest.keyClick(view,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier)
        assert session.sent[-1]==b'\x03',session.sent
        QTest.keyClick(view,Qt.Key.Key_Escape)
        assert session.sent[-1]==b'\x1b'
        QTest.keyClick(view,Qt.Key.Key_F,Qt.KeyboardModifier.AltModifier)
        assert session.sent[-1]==b'\x1bf', session.sent
        QTest.keyClick(view,Qt.Key.Key_F,Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)
        assert session.sent[-1]==b'\x1bF', session.sent
        for label, key, expected in (('Ctrl', Qt.Key.Key_C, b'\x03'), ('Alt', Qt.Key.Key_B, b'\x1bb')):
            button = next(i for i in items(root) if i.objectName()=='terminalSpecialKey' and i.property('label')==label)
            tap(button)
            assert button.property('filled')
            QTest.keyClick(view,key)
            assert session.sent[-1]==expected and not button.property('filled'), session.sent
        enter = QInputMethodEvent()
        enter.setCommitString('\n')
        app.sendEvent(find('terminalInput'), enter)
        assert session.sent[-1]==b'\r', session.sent
        before = len(session.sent)
        assert not terminal.key('ї', True, False)
        assert len(session.sent)==before and not terminal.message
        terminal.copyRows(0,0)
        assert app.clipboard().text()=='test'
        app.clipboard().setText('echo test')
        terminal.requestPaste(); assert terminal.confirmation=='paste'
        terminal.accept(); assert session.sent[-1]==b'\x1b[200~echo test\x1b[201~'
        app.clipboard().setText('x' * (65536-11))
        terminal.requestPaste()
        assert not terminal.confirmation and terminal.message == 'Буфер завеликий'

        page = find('terminalProgram')
        canvas = find('terminalGrid')
        cursor = find('terminalCursor')
        fractional = False
        for size in range(12, 31):
            page.setProperty('fontSize', size)
            cell = page.property('cell')
            fractional |= cell != round(cell)
            assert abs(cursor.x() - 6 - 4*cell) < 0.001
            assert abs(cursor.width() - cell) < 0.001
        assert fractional
        page.setProperty('fontSize', 18)
        grid_origin = canvas.mapToScene(canvas.boundingRect().topLeft())
        line = page.property('line')
        def sample(row):
            return view.grabWindow().pixelColor(round(grid_origin.x()+100),
                                                round(grid_origin.y()+(row+.5)*line)).name()
        session.snap = (2, (row('test','#006040'),row('','#404060')),4,0,False,False)
        terminal.poll()
        until(lambda: sample(0)=='#006040' and sample(1)=='#404060')
        session.snap = (3, (session.snap[1][0],row('','#803f10')),4,0,False,False)
        terminal.poll()
        until(lambda: sample(1)=='#803f10')
        assert sample(0)=='#006040'

        def luminance(value):
            channels = (QColor(value).redF(), QColor(value).greenF(), QColor(value).blueF())
            linear = [v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4 for v in channels]
            return sum(c*w for c,w in zip(linear, (.2126,.7152,.0722)))
        for palette, paper in (('dayAnsi','#E6F1F1'), ('nightAnsi','#060A10')):
            for value in property_value(canvas, palette).values():
                levels = sorted((luminance(value), luminance(paper)))
                assert (levels[1]+.05)/(levels[0]+.05) >= 4.5, (palette, value)

        paints = []
        canvas.painted.connect(lambda: paints.append(time.monotonic()))
        start = time.monotonic()
        updates = 0
        while time.monotonic()-start < .7:
            updates += 1
            session.snap = (3+updates, (row(str(updates),'#006040'), session.snap[1][1]),4,0,False,False)
            QTest.qWait(4)
        assert updates >= 55 and 3 < len(paints) <= 19, (updates, len(paints))

        root.closeProgram('home')
        assert terminal.confirmation=='exit'
        switcher.toggle()
        assert not terminal.confirmation and not root.property('programCloseTarget')
        until(lambda: not switcher.busy)
        switcher.select('qterminal','11',False)
        until(lambda: launcher.focused == ['[con_id=11] focus'])
        assert not switcher.opened and root.property('screenName')=='program'
        assert terminal.current() is session and session.alive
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
        if root := view.rootObject():
            root.setProperty('switcherModel', None)
        worker.shutdown()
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
