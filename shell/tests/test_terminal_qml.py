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
    from keyboard_bridge import attach_keyboard
    keyboard_bridge=attach_keyboard(view)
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
            assert item is not None
            point=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
            QTest.qWait(20)
        def visible_items(name):
            return [i for i in items(root) if i.objectName()==name and i.isVisible()]
        def hold(row_index=0):
            from PySide6.QtCore import QPointF
            display=find('terminalDisplay')
            page=find('terminalProgram')
            point=display.mapToScene(QPointF(40,6+(row_index+.5)*page.property('line'))).toPoint()
            QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
            until(lambda:find('terminalContextMenu') is not None)
            QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
            QTest.qWait(30)
        def menu_action(key):
            row=next(i for i in visible_items('dockMenuRow') if i.property('actionKey')==key)
            assert row.property('actionEnabled'),key
            tap(row)
            until(lambda:find('terminalContextMenu') is None)
        def special_key(label):
            return next(i for i in visible_items('shellKey') if i.property('label')==label)
        def keyboard_open():
            return next(i for i in items(root) if i.objectName()=='shellKeyboard').property('opened')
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
        assert find('terminalHeader') and find('terminalBack') and find('terminalAdd')
        assert find('terminalTabs') is None and not visible_items('terminalTabClose')
        assert find('terminalKeyboardBar') is None and find('terminalToEnd') is None
        page=find('terminalProgram')
        assert page.property('showHint')
        tap(find('terminalAdd'))
        until(lambda:len(terminal.tabs)==2 and len(visible_items('terminalTabClose'))==2)
        second=terminal.current()
        close_first=next(i for i in visible_items('terminalTabClose') if i.property('tabIndex')==0)
        tap(close_first)
        assert terminal.confirmation=='tab' and terminal.current() is second and session.alive
        assert terminal.closeLabel==terminal.tabs[0]['label']
        terminal.cancel()
        assert terminal.current() is second and session.alive
        # Closing the inactive second session must not close or switch the first.
        terminal.choose(0)
        close_second=next(i for i in visible_items('terminalTabClose') if i.property('tabIndex')==1)
        tap(close_second)
        assert terminal.confirmation=='tab' and terminal.current() is session
        assert terminal.closeLabel==terminal.tabs[1]['label']
        terminal.accept()
        until(lambda:len(terminal.tabs)==1 and find('terminalTabs') is None)
        assert not second.alive and session.alive and terminal.current() is session
        hold()
        assert not page.property('showHint')
        assert {i.property('actionKey') for i in visible_items('dockMenuRow')} >= {'rows','all','copy','paste','smaller','larger'}
        menu_action('rows')
        assert page.property('firstRow')==0
        # Next tap chooses end of selection; holding again preserves it.
        from PySide6.QtCore import QPointF
        p=find('terminalDisplay').mapToScene(QPointF(40,6+1.5*page.property('line'))).toPoint()
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        assert page.property('lastRow')==1
        hold()
        menu_action('copy')
        assert app.clipboard().text()=='test\n'
        hold()
        menu_action('all')
        assert page.property('firstRow')==0 and page.property('lastRow')==1
        hold()
        before=page.property('fontSize')
        menu_action('larger')
        assert page.property('fontSize')==before+1
        hold()
        menu_action('smaller')
        assert page.property('fontSize')==before
        app.clipboard().setText('echo from menu')
        hold()
        menu_action('paste')
        assert terminal.confirmation=='paste'
        terminal.cancel()
        session.snap=(99,session.snap[1],4,0,False,True)
        terminal.poll()
        until(lambda:find('terminalToEnd') is not None)
        tap(find('terminalToEnd'))
        assert session.pages[-1]==0
        assert keyboard==[], ('after toEnd', keyboard)
        session.snap=(100,session.snap[1],4,0,False,False)
        terminal.poll()
        until(lambda:find('terminalToEnd') is None)
        tap(find('terminalDisplay'))
        until(lambda:find('terminalInput').hasActiveFocus())
        assert not keyboard
        until(keyboard_open)
        QTest.qWait(150)
        assert find('terminalKeyboardBar') is None
        assert {i.property('label') for i in visible_items('shellKey')} >= {'Esc','Tab','Ctrl','Alt','Fn',*'1234567890',*'qwertyuiop'}
        assert [i.property('text') for i in visible_items('shellSpaceLanguage')]==['EN']
        before=len(session.sent)
        hold()
        QTest.keyClick(view,Qt.Key.Key_Escape)
        until(lambda:find('terminalContextMenu') is None)
        assert len(session.sent)==before
        page.clearSelection()
        tap(find('terminalBack'))
        until(lambda:not keyboard_open())
        assert session.alive and not terminal.confirmation
        tap(find('terminalDisplay'))
        until(keyboard_open)
        QTest.qWait(150)
        assert not keyboard
        space=special_key('')
        point=space.mapToScene(space.boundingRect().center()).toPoint()
        before=len(session.sent)
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
        keyboard_panel=find('shellKeyboard')
        until(lambda:keyboard_panel.property('trackpadActive'))
        QTest.mouseMove(view,point+QPointF(36,0).toPoint())
        until(lambda:len(session.sent)==before+2)
        QTest.mouseMove(view,point+QPointF(18,0).toPoint())
        until(lambda:len(session.sent)==before+3)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point+QPointF(18,0).toPoint())
        assert session.sent[before:]==[b'\x1b[C',b'\x1b[C',b'\x1b[D']
        assert not keyboard_panel.property('trackpadActive') and not keyboard_panel.property('domainOpen')
        tap(special_key('Fn'))
        tap(special_key('|'))
        assert session.sent[-1]==b'|'
        tap(special_key('Esc'))
        assert session.sent[-1]==b'\x1b'
        tap(special_key('Fn'))
        tap(special_key('🌐'))
        assert special_key('ї')
        tap(special_key('🌐'))
        assert special_key('c')
        tap(special_key('Ctrl'))
        tap(special_key('c'))
        assert session.sent[-1]==b'\x03'
        tap(special_key('Alt'))
        tap(special_key('f'))
        assert session.sent[-1]==b'\x1bf'
        tap(special_key('Fn'))
        for label,expected in [('↑',b'\x1b[A'),('↓',b'\x1b[B'),('←',b'\x1b[D'),('→',b'\x1b[C'),('PgUp',b'\x1b[5~'),('PgDn',b'\x1b[6~'),('Home',b'\x1b[H'),('End',b'\x1b[F'),('Ins',b'\x1b[2~'),('Del',b'\x1b[3~')]:
            tap(special_key(label));assert session.sent[-1]==expected,(label,session.sent[-1])
        for n,expected in enumerate([b'\x1bOP',b'\x1bOQ',b'\x1bOR',b'\x1bOS',b'\x1b[15~',b'\x1b[17~',b'\x1b[18~',b'\x1b[19~',b'\x1b[20~',b'\x1b[21~',b'\x1b[23~',b'\x1b[24~'],1):
            tap(special_key('F'+str(n)));assert session.sent[-1]==expected,(n,session.sent[-1])
        tap(special_key('Ctrl'));tap(special_key('F1'))
        assert session.sent[-1]==b'\x1b[1;5P'
        tap(special_key('Fn'))
        QTest.keyClick(view,Qt.Key.Key_C,Qt.KeyboardModifier.ControlModifier)
        assert session.sent[-1]==b'\x03',session.sent
        QTest.keyClick(view,Qt.Key.Key_Escape)
        assert session.sent[-1]==b'\x1b'
        QTest.keyClick(view,Qt.Key.Key_F,Qt.KeyboardModifier.AltModifier)
        assert session.sent[-1]==b'\x1bf', session.sent
        QTest.keyClick(view,Qt.Key.Key_F,Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.ShiftModifier)
        assert session.sent[-1]==b'\x1bF', session.sent
        for label, key, expected in (('Ctrl', Qt.Key.Key_C, b'\x03'), ('Alt', Qt.Key.Key_B, b'\x1bb')):
            button = special_key(label)
            tap(button)
            assert button.property('filled')
            QTest.keyClick(view,key)
            assert session.sent[-1]==expected and not button.property('filled'), session.sent
        tap(special_key('↵'))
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
        assert find('terminalKeyboardBar') is None
        assert not page.property('keyboardActive') and not keyboard_open()

        page = find('terminalProgram')
        canvas = find('terminalGrid')
        cursor = find('terminalCursor')
        # The old FontMetrics step could be smaller than the Canvas glyph.
        # Probe the context itself, including bold/italic and the actual prompt.
        for width,height in ((768,1024),(1536,2048)):
            view.resize(width,height)
            QTest.qWait(40)
            for size in (12,18,24,30):
                page.setProperty('fontSize',size)
                until(lambda:canvas.property('measuredPixels')==size)
                cell=page.property('cell')
                assert cell==round(cell) and cell>=canvas.property('widestAdvance')>0
                for bold,italic in ((False,False),(True,False),(False,True),(True,True)):
                    for char in 'andriy@SKLO-Pad:~$MW':
                        advance=canvas.probeAdvance(char,bold,italic)
                        assert 0<advance<=cell,(width,size,char,advance,cell)
                assert abs(cursor.x()-6-4*cell)<.001
                assert abs(cursor.width()-cell)<.001
                assert abs(canvas.property('step')-cell)<.001
                QTest.qWait(120)
                assert session.size[0]==max(10,min(160,int(canvas.width()/cell)))
        view.resize(768,1024)
        page.setProperty('fontSize',18)
        until(lambda:canvas.property('measuredPixels')==18)
        QTest.qWait(150)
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
        assert not find('terminalProgram').property('showHint')
        assert find('terminalKeyboardBar') is None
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
                              capture_output=True,text=True,timeout=60)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
