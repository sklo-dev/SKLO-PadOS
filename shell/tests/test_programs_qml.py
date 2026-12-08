# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual lazy program pages through Main.qml, optional Qt 6.8.2 offscreen."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
from pathlib import Path
import tempfile
from unittest.mock import patch
from PySide6.QtCore import QObject, QPoint, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from builtin_programs import TILES
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
app=QGuiApplication([])
with tempfile.TemporaryDirectory() as tmp:
    config=load_config(HERE/'config/shell.example.json')
    original=config['apps'][0]
    for tile in TILES:
        config['apps'].append(dict(original,app_id=tile['app_id']))
        config['dock']['apps'].append(dict(original,app_id=tile['app_id']))
    filtered=external_settings(config)
    assert all(t['app_id'] not in {x['app_id'] for x in TILES} for t in filtered['apps']+filtered['dock']['apps'])
    view=QQuickView()
    alerts=[]; fake=[0.0]
    def notify(summary,body):
        alerts.append((summary,body)); return True
    model=ProgramsModel(view,home=Path(tmp),sound=False,notify=notify,monotonic=lambda:fake[0])
    live={'clock':'12:34','date':'Субота','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.resize(768,1024)
    view.setInitialProperties({'settings':filtered,'live':live,'screenName':'apps','asyncAssets':False,
                               'programModel':model,'programTiles':list(TILES)})
    warnings=[]
    view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    view.setSource(QUrl.fromLocalFile(str(HERE/'qml/Main.qml')))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    view.show(); QTest.qWait(60)
    loader=root.findChild(QObject,'programLoader')
    assert loader and not loader.property('active')
    requested=[]; root.launchRequested.connect(requested.append)
    keyboard=[]; root.showKeyboardRequested.connect(lambda:keyboard.append(True))
    def find(name):
        obj=root.findChild(QObject,name)
        assert obj is not None,name
        return obj
    def open_program(ident, name):
        assert root.property('screenName')=='apps'
        root.showProgram(ident); QTest.qWait(60)
        assert root.property('screenName')=='program',root.property('screenName')
        assert loader.property('active') and loader.property('item') is not None
        assert find(name)
        assert not requested
    def close_program():
        root.back(); QTest.qWait(60)
        assert root.property('screenName')=='apps'
        assert not loader.property('active') and loader.property('item') is None
    open_program('sklo-notes','notesProgram')
    assert not keyboard
    model.newNote(); QTest.qWait(50)
    editor=find('notesEditor')
    assert not editor.property('activeFocus')
    p=editor.mapToScene(editor.boundingRect().center()).toPoint()
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
    QTest.qWait(50)
    assert keyboard and editor.property('activeFocus')
    editor.setProperty('text','Тестова нотатка')
    QTest.qWait(600)
    ident=model.selectedNote
    assert model.notes.load(ident)=='Тестова нотатка'
    model.editNote('Не збережено')
    with patch.object(model.notes,'save',side_effect=OSError('injected')):
        root.back(); QTest.qWait(30)
        assert root.property('screenName')=='program'
    close_program()
    assert model.notes.load(ident)=='Не збережено'
    open_program('sklo-calculator','calculatorProgram')
    for key in ('2','+','3','='): model.calcKey(key)
    assert model.result=='5'
    close_program()
    open_program('sklo-calculator','calculatorProgram')
    assert model.history[0]['result']=='5'
    close_program()
    for tone in ('night','day'):
        root.setProperty('live',dict(live,tone=tone))
        open_program('sklo-clock','clockProgram')
        clock=find('clockProgram')
        assert find('stopwatchPage')
        clock.setProperty('tab',1); QTest.qWait(50); assert find('timerPage')
        clock.setProperty('tab',2); QTest.qWait(50); assert find('alarmPage')
        assert not model.wakeAvailable
        assert model.alarmSave('',7,30,[0,1,2,3,4])
        assert len(model.alarms)>=1
        close_program()
    model.timerStart(2)
    fake[0]=3.0
    model.tick(); model.tick()
    assert alerts==[("Таймер","Час вичерпано")],alerts
    assert not warnings,warnings
    model.stop()
    view.close()
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class ProgramsQmlTests(unittest.TestCase):
    def test_actual_screens_and_loader_lifecycle(self):
        result = subprocess.run([sys.executable,"-B","-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
               "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1"},
          capture_output=True,text=True,timeout=35)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn(".qml:",result.stderr)
