# SPDX-License-Identifier: GPL-2.0-or-later
"""Real offscreen smoke test; synthetic user home only."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import unittest

SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from pathlib import Path
import tempfile,time
from PySide6.QtCore import QUrl,Qt
from PySide6.QtGui import QGuiApplication,QImage
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES,Notes
from programs_model import ProgramsModel
from files_model import PreviewProvider
from main import load_config,external_settings,HERE
from dock_model import decorated_dock

app=QGuiApplication([])
def until(test):
    deadline=time.monotonic()+5
    while not test():
        assert time.monotonic()<deadline,'deadline'
        QTest.qWait(10)
with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp); (home/'example.txt').write_text('Привіт',encoding='utf-8'); (home/'folder').mkdir()
    photo=QImage(24,16,QImage.Format.Format_RGB32); photo.fill(0xff224466)
    assert photo.save(str(home/'image.png'))
    notes=Notes(home); ident=notes.create(); notes.save(ident,'Стара нотатка')
    config=external_settings(load_config(HERE/'config/shell.example.json')); config['files_in_dock']=True
    view=QQuickView(); provider=PreviewProvider(); view.engine().addImageProvider('sklo-files',provider)
    model=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    live={'clock':'12:34','date':'Середа','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.resize(768,1024); view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    view.setInitialProperties(dict(settings=config,live=live,screenName='home',asyncAssets=False,
        programModel=model,programTiles=list(TILES),dockModel=decorated_dock(config,[])))
    warnings=[]; view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/'qml/Main.qml')))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show(); until(view.isExposed); root=view.rootObject()
        def items(parent):
            yield parent
            for child in parent.childItems(): yield from items(child)
        def named(name): return [x for x in items(root) if x.objectName()==name and x.isVisible()]
        for tone in ('night','day'):
            root.setProperty('live',dict(live,tone=tone))
            root.showProgram('sklo-files'); until(lambda: named('filesProgram') and model.files and not model.files.busy)
            assert named('filesList') and any(r['name']=='example.txt' for r in model.files.rows)
            page=named('filesProgram')[0]; page.setProperty('gridMode',True); until(lambda:named('filesGrid'))
            model.files.open('example.txt'); until(lambda:model.files.preview=='text')
            assert model.files.previewText=='Привіт'; root.back(); until(lambda:not model.files.preview)
            model.files.open('image.png'); until(lambda:model.files.preview=='image')
            assert model.files.previewSource.startswith('image://sklo-files/')
            QTest.qWait(80); root.back(); until(lambda:not model.files.preview)
            model.files.navigate(str(home/'Документи/Нотатки')); until(lambda:not model.files.busy)
            model.files.open(ident+'.txt'); until(lambda:root.property('programId')=='sklo-notes' and model.selectedNote==ident)
            assert model.noteText=='Стара нотатка'; root.back(); until(lambda:root.property('screenName')=='home')
            assert not named('filesProgram') and not model.files.rows
            assert len(provider.cache)<=24
    finally:
        model.stop(); view.close(); view.setSource(QUrl()); app.processEvents(); delete(view)
    assert not warnings,warnings
'''

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
class FilesQmlTest(unittest.TestCase):
    def test_program_preview_notes_dock_and_lifecycle(self):
        result=subprocess.run([sys.executable,'-B','-X','faulthandler','-c',SCRIPT],cwd=SHELL,
            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software','QT_SCALE_FACTOR':'1','QML_DISABLE_DISK_CACHE':'1'},
            capture_output=True,text=True,timeout=45)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
