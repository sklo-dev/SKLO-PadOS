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
from PySide6.QtCore import QPointF,QUrl,Qt
from PySide6.QtGui import QGuiApplication,QImage,QInputMethodEvent
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete,isValid
from builtin_programs import TILES,Notes
from programs_model import ProgramsModel
from files_model import PreviewProvider
from main import load_config,external_settings,migrate_file_apps,HERE
from dock_model import decorated_dock

app=QGuiApplication([])
def until(test):
    deadline=time.monotonic()+5
    while not test():
        assert time.monotonic()<deadline,'deadline'
        QTest.qWait(10)
with tempfile.TemporaryDirectory() as tmp:
    home=Path(tmp); folder=home/'Тест-Файли'; folder.mkdir()
    (folder/'приклад.txt').write_text('Перший рядок\nДругий рядок\nОсь і текст.',encoding='utf-8')
    photo=QImage(24,16,QImage.Format.Format_RGB32); photo.fill(0xff224466)
    assert photo.save(str(folder/'image.png'))
    notes=Notes(home); ident=notes.create(); notes.save(ident,'Стара нотатка')
    config=migrate_file_apps(external_settings(load_config(HERE/'tests/legacy-shell.json')))
    view=QQuickView(); provider=PreviewProvider(); view.engine().addImageProvider('sklo-files',provider)
    model=ProgramsModel(view,home=home,sound=False,files_provider=provider)
    live={'clock':'12:34','date':'Середа','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
    view.resize(768,1024); view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    from keyboard_bridge import attach_keyboard
    keyboard_bridge=attach_keyboard(view)
    view.setInitialProperties(dict(settings=config,live=live,screenName='home',asyncAssets=False,
        programModel=model,programTiles=list(TILES),dockModel=decorated_dock(config,[])))
    warnings=[]; view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
    try:
        view.setSource(QUrl.fromLocalFile(str(HERE/'qml/Main.qml')))
        assert view.status()==QQuickView.Status.Ready,view.errors()
        view.show(); until(view.isExposed); root=view.rootObject()
        def items(parent):
            yield parent
            for child in parent.childItems():
                if isValid(child): yield from items(child)
        def named(name): return [x for x in items(root) if x.objectName()==name and x.isVisible()]
        def tap(item):
            point=item.mapToScene(item.boundingRect().center()).toPoint()
            QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,point)
        def check_header(title, back_label):
            assert named('filesTitle')[0].property('text')==title
            buttons=[x for x in items(root) if x.isVisible() and str(x.property('label')).startswith('‹')
                     and x.property('label')!='‹ Попереднє']
            assert buttons==named('filesBack') and len(buttons)==1
            assert buttons[0].property('label')==back_label
        def display_dock():
            return root.property('displayDockModel').toVariant()
        assert any(tile['app_id']=='sklo-files' for tile in display_dock()['items'])
        assert all(tile['app_id']!='pcmanfm-qt' for tile in display_dock()['items'])
        for tone in ('night','day'):
            root.setProperty('live',dict(live,tone=tone))
            root.showProgram('sklo-files'); until(lambda: named('filesProgram') and model.files and not model.files.busy)
            assert named('filesList') and any(r['name']==folder.name for r in model.files.rows)
            check_header('Файли','‹ Назад')
            page=named('filesProgram')[0]
            if tone=='night':
                page.beginDialog('mkdir')
                field=named('filesNameField')[0]
                assert field.parentItem().parentItem().mapToScene(QPointF()).y()==185
                field.setProperty('text','Через Enter')
                field.forceActiveFocus()
                QTest.keyClick(view,Qt.Key.Key_Return)
                until(lambda:(home/'Через Enter').is_dir() and not model.files.busy)
                assert page.property('dialog')==''
                page.beginDialog('mkdir')
                field=named('filesNameField')[0]
                field.setProperty('text','Тек')
                field.forceActiveFocus()
                # Direct local key event: no external IME or preedit.
                assert keyboard_bridge.send(field,"text","а")
                assert field.property('text')=='Тека'
                QTest.keyClick(view,Qt.Key.Key_Return)
                until(lambda:not model.files.busy)
                assert (home/'Тека').is_dir() and not (home/'Тек').exists()
                model.files.open(folder.name)
                until(lambda:not model.files.busy)
                page.setProperty('choosing',True)
                next(x for x in items(page) if x.property('label')=='Домівка ›').clicked.emit()
                until(lambda:not model.files.busy)
                assert not page.property('choosing') and model.files.path==str(home)
            model.files.open(folder.name); until(lambda:not model.files.busy)
            check_header(folder.name,'‹ Назад')
            assert named('filesFolderPathEnd')[0].property('text')==folder.name
            assert named('filesList') and not named('filesDocumentSheet')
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
            model.files.open('приклад.txt'); until(lambda:model.files.preview=='text')
            check_header('приклад.txt','‹ Тест-Файли')
            assert named('filesDocumentDetails')[0].property('text')=='Текст · 69 Б'
            assert named('filesDocumentSheet') and not named('filesGrid') and not named('filesFolderPathEnd')
            assert model.files.previewText.startswith('Перший рядок')
            tap(named('filesBack')[0]); until(lambda:not model.files.preview)
            check_header(folder.name,'‹ Назад')
            assert named('filesGrid') and model.files.path==str(folder)
            model.files.open('image.png'); until(lambda:model.files.preview=='image')
            assert model.files.previewSource.startswith('image://sklo-files/')
            check_header('image.png','‹ Тест-Файли')
            assert named('filesDocumentDetails')[0].property('text')==f'Зображення · {(folder/"image.png").stat().st_size} Б'
            QTest.qWait(80); QTest.keyClick(view,Qt.Key.Key_Back); until(lambda:not model.files.preview)
            check_header(folder.name,'‹ Назад')
            QTest.keyClick(view,Qt.Key.Key_Back); until(lambda:not model.files.busy)
            check_header('Файли','‹ Назад')
            model.files.navigate(str(home/'Документи/Нотатки')); until(lambda:not model.files.busy)
            model.files.open(ident+'.txt'); until(lambda:root.property('programId')=='sklo-notes' and model.selectedNote==ident)
            assert model.noteText=='Стара нотатка'; root.back(); until(lambda:root.property('screenName')=='home')
            assert not named('filesProgram') and not model.files.rows
            assert len(provider.cache)<=24

        root.showProgram('sklo-files'); until(lambda:named('filesProgram') and not model.files.busy)
        model.files.open(folder.name); until(lambda:not model.files.busy)
        model.files.open('приклад.txt'); until(lambda:model.files.preview=='text')
        root.longBack()
        assert root.property('screenName')=='home' and not model.files.preview
        root.showProgram('sklo-files'); until(lambda:named('filesProgram') and not model.files.busy)
        named('filesProgram')[0].beginDialog('mkdir')
        field=named('filesNameField')[0]
        field.setProperty('text','Не створювати')
        field.forceActiveFocus()
        # Exercise the actual keyboard target, then immediate long Back.
        tap(field)
        keyboard=next(x for x in items(root) if x.objectName()=="shellKeyboard")
        until(lambda:keyboard.property("opened"))
        root.longBack()
        # The page must be unloaded, NOT the view root.
        assert isValid(root) and view.rootObject() is not None
        assert root.property('screenName')=='home' and not (home/'Не створювати').exists()
        QTest.qWait(150)
        assert not named('filesProgram') and not keyboard.property('opened')
        # Repeat without a keyboard: programmatic focus must not open it.
        root.showProgram('sklo-files'); until(lambda:named('filesProgram') and not model.files.busy)
        named('filesProgram')[0].beginDialog('mkdir')
        field=named('filesNameField')[0]
        field.setProperty('text','Не створювати')
        field.forceActiveFocus()
        assert not keyboard.property('opened')
        root.longBack()
        assert isValid(root) and root.property('screenName')=='home' and not (home/'Не створювати').exists()
        # External request enters the normal program navigation, without launcher commands.
        assert root.openExternalFolder(str(folder))
        until(lambda: named('filesProgram') and model.files.path==str(folder) and not model.files.busy)
        page=named('filesProgram')[0]
        field=named('filesSearch')[0]
        field.setProperty('text','ПРИКЛАД')
        tap(named('filesSearchApply')[0])
        until(lambda:not model.files.busy and model.files.query=='ПРИКЛАД')
        assert [r['name'] for r in model.files.rows]==['приклад.txt']
        model.files.setQuery(''); until(lambda:not model.files.busy)
        assert field.property('text')==''
        model.files.select('приклад.txt')
        page.beginDialog('trash'); tap(named('filesConfirmAction')[0])
        until(lambda:not model.files.busy and not (folder/'приклад.txt').exists())
        model.files.navigate('trash:'); until(lambda:model.files.inTrash and not model.files.busy)
        row=next(r for r in model.files.rows if r['label']=='приклад.txt')
        model.files.select(row['name'])
        tap(named('filesRestore')[0]); until(lambda:page.property('dialog')=='restore')
        tap(named('filesRestore-skip')[0])
        until(lambda:not model.files.busy and (folder/'приклад.txt').exists())
        model.files.navigate(str(folder)); until(lambda:not model.files.busy)
        model.files.select('приклад.txt')
        page.beginDialog('trash'); tap(named('filesConfirmAction')[0])
        until(lambda:not model.files.busy and not (folder/'приклад.txt').exists())
        model.files.navigate('trash:'); until(lambda:model.files.inTrash and not model.files.busy)
        tap(named('filesEmptyTrash')[0])
        assert page.property('dialog')=='emptyTrash' and page.property('emptyCount')==1
        page.closeDialog()
        assert model.files.trashCount==1
        tap(named('filesEmptyTrash')[0]); tap(named('filesConfirmAction')[0])
        until(lambda:not model.files.busy and model.files.trashCount==0)
        root.longBack()
        assert root.property('screenName')=='home'
        # Simulate the existing sway completion signal from another workspace.
        tokens=[]
        root.dockHomeRequested.connect(tokens.append)
        root.setProperty('homeWorkspace',False)
        assert root.openExternalFolder(str(folder))
        until(lambda:len(tokens)==1)
        assert root.property('screenName')=='home'
        root.dockHomeReady(tokens[0],True)
        until(lambda:model.files.path==str(folder) and not model.files.busy)
        assert root.property('homeWorkspace') and root.property('screenName')=='program'
        root.longBack()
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
