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
from PySide6.QtGui import QGuiApplication,QImage,QInputMethodEvent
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
        def display_dock():
            return root.property('displayDockModel').toVariant()
        assert any(tile['app_id']=='sklo-files' for tile in display_dock()['items'])
        assert all(tile['app_id']!='pcmanfm-qt' for tile in display_dock()['items'])
        windows=[{'id':1,'title':'Перше вікно'},{'id':2,'title':'Друге вікно'}]
        base_dock=decorated_dock(config,['pcmanfm-qt'],{'windows':{'pcmanfm-qt':windows}})
        root.setProperty('dockModel', base_dock)
        dock=display_dock()
        backup=dock['items'][dock['pinnedCount']]
        assert dock['hasExtra'] and backup['app_id']=='pcmanfm-qt' and backup['running']
        assert [row['action'] for row in backup['menu']]==['focus','focus','close']
        original=next(tile for tile in root.property('dockModel').toVariant()['items']
                      if tile['app_id']=='pcmanfm-qt')
        assert any(row['action']=='pin' for row in original['menu'])
        root.setProperty('dockModel', decorated_dock(config,[]))

        for tone in ('night','day'):
            root.setProperty('live',dict(live,tone=tone))
            root.showProgram('sklo-files'); until(lambda: named('filesProgram') and model.files and not model.files.busy)
            assert named('filesList') and any(r['name']=='example.txt' for r in model.files.rows)
            page=named('filesProgram')[0]
            if tone=='night':
                page.beginDialog('mkdir')
                field=named('filesNameField')[0]
                assert field.parentItem().parentItem().y()==40
                field.setProperty('text','Через Enter')
                field.forceActiveFocus()
                QTest.keyClick(view,Qt.Key.Key_Return)
                until(lambda:(home/'Через Enter').is_dir() and not model.files.busy)
                assert page.property('dialog')==''
                page.beginDialog('mkdir')
                field=named('filesNameField')[0]
                field.setProperty('text','Тек')
                field.forceActiveFocus()
                app.sendEvent(field,QInputMethodEvent('а',[]))
                assert field.property('preeditText')=='а' and field.property('text')=='Тек'
                visible_at_commit=[]
                def commit_preedit():
                    # The offscreen platform has no Squeekboard input context.
                    visible_at_commit.append(field.isVisible())
                    event=QInputMethodEvent()
                    event.setCommitString('а')
                    app.sendEvent(field,event)
                page.keyboardHideRequested.connect(commit_preedit)
                next(x for x in items(page) if x.property('label')=='Готово' and x.isVisible()).clicked.emit()
                page.keyboardHideRequested.disconnect(commit_preedit)
                until(lambda:not model.files.busy)
                assert visible_at_commit==[True]
                assert (home/'Тека').is_dir() and not (home/'Тек').exists()
                model.files.navigate(str(home/'folder'))
                until(lambda:not model.files.busy)
                page.setProperty('choosing',True)
                next(x for x in items(page) if x.property('label')=='Вгору').clicked.emit()
                until(lambda:not model.files.busy)
                assert not page.property('choosing') and model.files.path==str(home)
                model.files.navigate(str(home/'folder'))
                until(lambda:not model.files.busy)
                page.setProperty('choosing',True)
                next(x for x in items(page) if x.property('label')=='Домівка ›').clicked.emit()
                until(lambda:not model.files.busy)
                assert not page.property('choosing') and model.files.path==str(home)
            page.setProperty('gridMode',True); until(lambda:named('filesGrid'))
            thumb=next(r['thumb'] for r in model.files.rows if r['name']=='image.png')
            def thumb_hides_icon():
                for image in items(page):
                    source=image.property('source')
                    if isinstance(source,QUrl) and source.toString()==thumb:
                        return any(not sibling.isVisible() for sibling in image.parentItem().childItems()
                                   if isinstance(sibling.property('source'),QUrl)
                                   and sibling.property('source').fileName()=='file-image.svg')
                return False
            until(thumb_hides_icon)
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
