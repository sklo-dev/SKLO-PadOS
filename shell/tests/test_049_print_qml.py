# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise the shared dialog and scanner through the actual shell."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path('tests').resolve()))
from test_049_print_backend import Fixture
from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QGuiApplication, QImage, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from keyboard_bridge import attach_keyboard

app=QGuiApplication([])
def until(predicate, seconds=10):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end, 'deadline'
        QTest.qWait(20)

def exercise(tmp):
    tmp=Path(tmp); fixture=Fixture(tmp); os.environ.update(fixture.env())
    home=tmp/'home'; home.mkdir(mode=0o700)
    image=QImage(64,48,QImage.Format.Format_RGB32); image.fill(QColor('white'))
    assert image.save(str(tmp/'page.jpg'))
    view=QQuickView(); model=ProgramsModel(view,home=home,sound=False)
    bridge=attach_keyboard(view)
    live={'clock':'12:34','date':'Субота','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView); view.resize(768,1024)
    view.setInitialProperties({'settings':external_settings(load_config(HERE/'tests/legacy-shell.json')),'live':live,'screenName':'apps','asyncAssets':False,'programModel':model,'programTiles':list(TILES)})
    warnings=[]; view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/'qml/Main.qml')))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show(); until(view.isExposed); root=view.rootObject()
        def items(item):
            yield item
            for child in item.childItems(): yield from items(child)
        def named(name):return next((i for i in items(root) if i.objectName()==name and i.isVisible()),None)
        def tap(item):
            assert item is not None and item.isEnabled()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,item.mapToScene(item.boundingRect().center()).toPoint())
        def button(label):return next((i for i in items(root) if i.isVisible() and i.property('label')==label),None)
        def prepared():return model.printing.active and not model.printing.busy and len(model.printing.printers)==2
        root.showProgram('sklo-notes'); until(lambda:named('notesProgram'))
        model.newNote(); until(lambda:model.selectedNote and not model.noteBusy)
        model.editNote('Друк нотатки\nПеревірка')
        tap(named('notesPrintButton')); until(prepared)
        assert named('printDialog') and model.printing._source.read_bytes().startswith(b'%PDF-')
        assert model.printing._source.stat().st_mode & 0o777==0o600
        assert not list(model.printing._source.parent.glob('*.txt'))
        p=model.printing; p.printDocument(1,'auto',1,5,True,True,True)
        until(lambda:p.stage=='queued' and not p.busy)
        (tmp/'job-state').write_text('completed'); p.refreshJob(); until(lambda:p.stage=='reload' and not p.busy)
        assert '5' in p.reloadHint and len(fixture.calls('lp'))==1
        p.printBack(False); assert len(fixture.calls('lp'))==1 and not p.busy
        assert not button('Друк парних').isEnabled()
        p.cancelPrint(); assert p.stage=='done'; assert p.dismiss()
        assert len(fixture.calls('lp'))==1
        model.printNote(); until(prepared); p.printDocument(1,'auto',1,4,True,True,False)
        until(lambda:p.stage=='queued' and not p.busy); p.refreshJob(); until(lambda:p.stage=='reload' and not p.busy)
        named('printDialog').setProperty('stackConfirmed',True)
        assert button('Друк парних').isEnabled(); tap(button('Друк парних'))
        until(lambda:p.stage=='queued' and not p.busy); p.refreshJob(); until(lambda:p.stage=='done' and not p.busy)
        assert len(fixture.calls('lp'))==3; assert p.dismiss()
        root.closeProgram('apps'); until(lambda:root.property('screenName')=='apps')
        root.showProgram('sklo-scanner'); until(lambda:named('scannerProgram') and model.scanner.scanners and not model.scanner.busy)
        scan=model.scanner; assert named('scannerProgram').property('dpi')==300
        scan.scan(0,300,'Color'); until(lambda:scan.count==1 and not scan.busy)
        scan.scan(0,150,'Gray'); until(lambda:scan.count==2 and not scan.busy)
        scan.save('PDF'); until(lambda:scan.result and not scan.busy)
        path=Path(scan.result); assert path.is_file() and path.suffix=='.pdf'
        scan.openResult(); until(lambda:root.property('programId')=='sklo-files' and model.files and not model.files.busy and any(r['name']==path.name for r in model.files.rows))
        model.files.select(path.name); tap(named('filesPrintButton')); until(prepared)
        assert named('printDialog') and model.printing.pages==5
        assert model.printing.dismiss()
    finally:
        model.stop();view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
with tempfile.TemporaryDirectory() as tmp:exercise(tmp)
'''

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
class PrintQmlTests(unittest.TestCase):
    def test_shared_dialog_and_scanner(self):
        result=subprocess.run([sys.executable,'-B','-X','faulthandler','-c',SCRIPT],cwd=SHELL,
            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software','QT_SCALE_FACTOR':'1','QML_DISABLE_DISK_CACHE':'1'},capture_output=True,text=True,timeout=80)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
        self.assertNotIn('QBasicTimer',result.stderr)
