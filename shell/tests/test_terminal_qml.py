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
from types import SimpleNamespace
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QGuiApplication, QInputMethodEvent
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from back_button import SHELL_BACK
from builtin_programs import TILES
from dock_model import decorated_dock
from launcher import Launcher
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from sway_ipc import HOME_TICK
from switcher_controller import SwitcherController
from terminal_model import TerminalModel
from window_observer import WindowObserver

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

class TestLauncher(Launcher):
    def __init__(self):
        super().__init__()
        self.focused = []
        self.workspace = 'дім'
        self.home_focused = True

    def checked_tree(self):
        return {'type':'root','nodes':[
            {'type':'workspace','name':'дім','nodes':[
                {'id':12,'app_id':'shell','focused':self.workspace=='дім'}]},
            {'type':'workspace','name':'Термінал','nodes':[
                {'id':11,'app_id':'qterminal','pid':999999,'focused':self.workspace=='Термінал'}]},
        ]}

    def command(self, command):
        if command == '[con_id=11] focus':
            self.workspace = 'Термінал'
            self.focused.append(command)
        else:
            assert command == 'workspace --no-auto-back-and-forth "дім"', command
            self.workspace = 'дім'
        return True

    def keyboard(self, visible=True): pass

app = QGuiApplication([])
with tempfile.TemporaryDirectory() as home:
    view = QQuickView()
    model = ProgramsModel(view, home=Path(home), sound=False)
    model._terminal = TerminalModel(model, home=Path(home), factory=FakeSession)
    model._terminal.exitReady.connect(model.closeReady.emit)
    terminal = model._terminal
    config = external_settings(load_config(HERE/'config/shell.example.json'))
    config['terminal_in_dock'] = True
    config['files_in_dock'] = True
    live={'clock':'12:34','date':'Середа','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.resize(768,1024)
    dock = decorated_dock(config, ['qterminal', 'pcmanfm-qt'])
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
        displayed = property_value(root, 'displayDockModel')
        assert displayed['pinnedCount'] == 2 and displayed['hasExtra']
        assert [item['app_id'] for item in displayed['items']] == [
            'sklo-terminal', 'sklo-files', 'qterminal', 'pcmanfm-qt']
        assert [entry['action'] for entry in displayed['items'][-1]['menu']] == ['close']
        assert [item['app_id'] for item in dock['items']] == ['qterminal', 'pcmanfm-qt']
        root.setProperty('settings', dict(config, terminal_in_dock=False))
        assert [item['app_id'] for item in terminal_tiles()] == ['qterminal']
        root.setProperty('settings', dict(config, files_in_dock=False))
        assert [item['app_id'] for item in property_value(root, 'displayDockModel')['items']] == [
            'sklo-terminal', 'pcmanfm-qt', 'qterminal']
        root.setProperty('settings', config)
        root.setProperty('dockModel', decorated_dock(config, []))
        assert [item['app_id'] for item in terminal_tiles()] == ['sklo-terminal']
        root.setProperty('dockModel', decorated_dock(config, [], {'states':{'qterminal':'opening'}}))
        assert terminal_tiles()[1]['state'] == 'opening'
        root.setProperty('dockModel', dock)

        launcher = TestLauncher()
        switcher = SwitcherController(root, SimpleNamespace(menuOpen=False, dialog={}),
                                      launcher, worker, {'qterminal':config['apps'][0]}, view)
        observer = WindowObserver(launcher, worker, SimpleNamespace(launch_future=None), None, view)
        observer.home_shortcut.connect(switcher.close_for_home)
        observer.home_arrived.connect(root.homeArrived, Qt.ConnectionType.QueuedConnection)
        observer.long_back_requested.connect(root.longBack)
        observer.workspace_visible.connect(lambda name: root.setProperty('homeWorkspace', name=='дім'))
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
            return view.grabWindow().pixelColor(round(grid_origin.x()+350),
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
        for tone in ('day','night'):
            root.setProperty('live', dict(live,tone=tone))
            for fg, bg in (('black','white'), ('white','black'), ('black','red'), ('white','green')):
                pair = canvas.runColors(fg,bg)
                ink, paper = pair.toVariant() if hasattr(pair,'toVariant') else pair
                levels = sorted((luminance(ink),luminance(paper)))
                assert (levels[1]+.05)/(levels[0]+.05) >= 4.5, (tone, fg, bg, ink, paper)
                if fg != bg and bg in ('black','white'):
                    assert ink == ('#000000' if fg=='black' else '#ffffff')

        paints = []
        canvas.painted.connect(lambda: paints.append(time.monotonic()))
        start = time.monotonic()
        for update in range(1,81):
            color = '#713030' if update==80 else '#006040'
            session.snap = (3+update, (row(f'Український текст {update}',color), session.snap[1][1]),4,0,False,False)
            QTest.qWait(4)
        until(lambda: sample(0)=='#713030')
        assert 0 < len(paints) <= 3+(time.monotonic()-start)/.05, len(paints)

        arrivals = []
        observer.home_arrived.connect(arrivals.append, Qt.ConnectionType.QueuedConnection)
        for attempt, (layered, tick_first) in enumerate(((False,False),(True,False),(True,True)), 1):
            root.setProperty('layered', layered)
            launcher.layered = layered
            root.closeProgram('home')
            assert terminal.confirmation=='exit'
            switcher.toggle()
            assert not terminal.confirmation and not root.property('programCloseTarget')
            until(lambda: not switcher.busy)
            switcher.select('qterminal','11',False)
            until(lambda: len(launcher.focused)==attempt)
            assert launcher.focused[-1]=='[con_id=11] focus'
            assert not switcher.opened and root.property('screenName')=='program'
            assert terminal.current() is session and session.alive
            arrived_at = attempt*10.0
            observer.workspace_changed('Термінал', arrived_at-1)
            if layered:
                assert find('terminalProgram') is None
            launcher.workspace = 'дім'
            if tick_first:
                observer.shortcut_requested(HOME_TICK, arrived_at)
                until(lambda: len(arrivals)==attempt)
                arrived_at += .1
            observer.workspace_changed('дім', arrived_at)
            worker.submit(lambda: None).result(timeout=3)
            until(lambda: len(arrivals)>=attempt)
            assert arrivals==[True]*attempt
            assert find('terminalProgram') is page and page.isVisible()
            assert terminal.current() is session and session.alive and not terminal.confirmation
        observer.shortcut_requested(HOME_TICK, arrived_at+1)
        until(lambda: terminal.confirmation=='exit')
        assert arrivals[-1] is False and session.alive
        terminal.cancel()
        root.setProperty('layered', False)
        launcher.layered = False
        for _ in range(5): terminal.add()
        assert len(terminal.tabs)==4 and not terminal.canAdd
        terminal.choose(0); assert terminal.current() is session
        terminal.requestClose(); assert terminal.confirmation=='tab'
        terminal.cancel(); assert session.alive
        terminal.requestClose(); terminal.accept(); assert not session.alive
        root.setProperty('live',dict(live,tone='day'))
        QTest.qWait(50)
        observer.shortcut_requested(SHELL_BACK)
        assert terminal.confirmation=='exit'
        assert root.property('programCloseTarget')=='home'
        terminal.cancel(); assert root.property('screenName')=='program'
        assert terminal.current().alive
        observer.shortcut_requested(SHELL_BACK)
        assert terminal.confirmation=='exit'
        terminal.accept()
        until(lambda:root.property('screenName')=='home')
        assert not terminal.tabs and not launches
        assert find('terminalProgram') is None

        root.showProgram('sklo-terminal')
        until(lambda:find('terminalProgram') is not None)
        terminal.current().close()
        observer.shortcut_requested(SHELL_BACK)
        assert root.property('screenName')=='home'
        assert not terminal.confirmation and not terminal.tabs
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
