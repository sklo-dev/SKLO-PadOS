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
def until(predicate, seconds=30):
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
        assert p.stage=='submitting' and p.jobMessage==''
        until(lambda:p.stage=='queued' and not p.busy); p.refreshJob(); until(lambda:p.stage=='done' and not p.busy)
        assert len(fixture.calls('lp'))==3; assert p.dismiss()
        (tmp/'job-state').write_text('pending')
        model.printNote(); until(prepared); p.printDocument(1,'auto',1,4,True,True,False)
        until(lambda:p.stage=='queued' and not p.busy)
        (tmp/'job-slow').touch(); p.refreshJob(); until(lambda:(tmp/'job-started').exists())
        tap(button('Припинити перевірку стану')); until(lambda:not p.busy)
        assert p.message=='Перевірку стану припинено. Друк не скасовано' and not fixture.calls('cancel')
        assert not p.autoPoll
        p.refreshJob(); until(lambda:p.polling)
        (tmp/'cancel-pending').touch()
        tap(button("Скасувати завдання CUPS")); until(lambda:not p.busy and not p.cancelling)
        assert 'Скасування прийнято, чекаю підтвердження' in p.jobMessage and p.cancelRequested
        (tmp/'cancel-pending').unlink()
        (tmp/'job-started').unlink(missing_ok=True)
        p.refreshJob(); until(lambda:(tmp/'job-started').exists())
        tap(button('Припинити перевірку стану')); until(lambda:not p.busy)
        assert p.message=='Перевірку стану припинено. Підтвердження скасування не отримано'
        assert p.cancelRequested and not p.autoPoll
        assert fixture.calls('cancel')==[['Canon_TS3100_series-42']]
        (tmp/'job-slow').unlink(); (tmp/'job-state').write_text('completed')
        p.refreshJob(); until(lambda:p.stage=='done' and not p.busy)
        assert 'Друк завершився попри скасування' in p.jobMessage and not p.cancelRequested
        assert len(fixture.calls('lp'))==4 and p.dismiss()
        model.printNote(); until(prepared); p.printDocument(1,'auto',1,4,True,True,False)
        until(lambda:p.stage=='queued' and not p.busy)
        (tmp/'job-reasons').write_text('job-completed-with-errors')
        p.refreshJob(); until(lambda:p.stage=='done' and not p.busy)
        assert 'помилками' in p.jobMessage and p.dismiss()
        (tmp/'job-reasons').unlink()
        (tmp/'job-state').write_text('pending')
        model.printNote(); until(prepared); p.printDocument(1,'auto',1,4,True,True,False)
        until(lambda:p.stage=='queued' and not p.busy)
        (tmp/'cancel-fail').touch(); p.cancelPrint(); until(lambda:not p.busy and not p.cancelling)
        assert 'Результат скасування невідомий' in p.jobMessage
        (tmp/'cancel-fail').unlink(); (tmp/'job-state').write_text('unknown')
        p.refreshJob(); until(lambda:not p.busy)
        assert p.cancelRequested and 'Результат скасування невідомий' in p.jobMessage
        (tmp/'job-state').write_text('completed')
        p.refreshJob(); until(lambda:p.stage=='done' and not p.busy)
        assert 'Друк завершився попри скасування' in p.jobMessage and p.dismiss()
        (tmp/'job-state').write_text('pending')
        model.printNote(); until(prepared); p.printDocument(1,'auto',1,4,True,True,False)
        until(lambda:p.stage=='queued' and not p.busy)
        p.cancelPrint(); until(lambda:not p.busy and not p.cancelling)
        p.refreshJob(); until(lambda:p.stage=='done' and not p.busy)
        assert p.jobMessage=='Скасовано' and p.dismiss()
        (tmp/'job-state').write_text('completed')

        model.printNote(); until(prepared); p.printDocument(1,'auto',1,4,True,True,False)
        until(lambda:p.stage=='queued' and not p.busy)
        p.refreshJob(); until(lambda:p.stage=='reload' and not p.busy)
        (tmp/'uri-Canon_TS3100_series').write_text('ipps://different.local/ipp')
        before=len(fixture.calls('lp')); p.printBack(True)
        until(lambda:p.stage=='done' and not p.busy)
        assert len(fixture.calls('lp'))==before and p.dismiss()
        (tmp/'uri-Canon_TS3100_series').unlink()

        # Cancel during the actual fixture lp process, not discovery.
        model.printNote(); until(prepared)
        (tmp/'lp-slow').touch()
        p.printDocument(1,'auto',1,1,True,False,True)
        until(lambda:(tmp/'lp-started').exists())
        p.cancelPrint(); until(lambda:p.stage=='done' and not p.busy)
        assert p.message=='Надсилання припинено. Перевірте чергу CUPS перед повтором'
        assert p.dismiss()
        (tmp/'lp-slow').unlink()

        root.closeProgram('apps'); until(lambda:root.property('screenName')=='apps')
        root.showProgram('sklo-scanner'); until(lambda:named('scannerProgram') and model.scanner.scanners and not model.scanner.busy)
        scan=model.scanner; assert named('scannerProgram').property('dpi')==300
        scan.scan(0,300,'Color'); until(lambda:scan.count==1 and not scan.busy)
        scan.scan(0,150,'Gray'); until(lambda:scan.count==2 and not scan.busy)
        scan.scan(0,300,'Color'); until(lambda:scan.count==3 and not scan.busy)
        # Actual Main.qml host and switcher controller; compositor is synthetic.
        from switcher_controller import SwitcherController
        from concurrent.futures import Future
        from types import SimpleNamespace
        from threading import Event
        class Executor:
            def submit(self,fn,*args):
                f=Future()
                try:f.set_result(fn(*args))
                except Exception as e:f.set_exception(e)
                return f
        class Launcher:
            stopping=Event()
            focused=[]
            def checked_tree(self):return {"type":"root","nodes":[{"id":11,"app_id":"google-chrome","pid":999999}]}
            def show_power_menu(self,opened):pass
            def clear_power_menu(self):pass
            def _focus_app(self,cmd):self.focused.append(cmd);return True
            def log(self,message):raise AssertionError(message)
        launcher=Launcher()
        switcher=SwitcherController(root,SimpleNamespace(menuOpen=False,dialog={}),launcher,Executor(),
            {"google-chrome":{"name":"Chrome","icon":"browser","color":"#243546"}},view)
        root.setProperty("switcherModel",switcher)
        root.goHome();until(lambda:named('scanCloseDialog'))
        switcher.toggle();until(lambda:switcher.opened and not switcher.busy)
        assert not scan.closePending and not root.property("programCloseTarget")
        switcher.select("google-chrome","11",False)
        until(lambda:launcher.focused==["[con_id=11] focus"])
        assert not switcher.opened and not switcher.busy
        assert scan.count==3 and scan.unsaved and root.property("programId")=="sklo-scanner"
        switcher.stop()
        root.setProperty("switcherModel",None)
        root.goHome(); until(lambda:named('scanCloseDialog'))
        tap(button('Повернутися')); until(lambda:not scan.closePending)
        assert scan.count==3 and scan.unsaved and root.property('programId')=='sklo-scanner'
        root.goHome(); until(lambda:named('scanCloseDialog'))
        tap(button('Відкинути')); until(lambda:root.property('screenName')=='home')
        assert scan.count==0
        root.setProperty('screenName','apps')
        root.showProgram('sklo-scanner'); until(lambda:named('scannerProgram') and not scan.busy)
        scan.scan(0,300,'Color'); until(lambda:scan.count==1 and not scan.busy)
        scan.scan(0,150,'Gray'); until(lambda:scan.count==2 and not scan.busy)
        import print_backend as backend
        from unittest.mock import patch
        import stat
        pages=tuple(scan._pages)
        original=os.fsync
        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError("fixture")
            original(fd)
        with patch.object(backend.os,"fsync",side_effect=fsync):
            scan.save('PDF');until(lambda:scan.unconfirmed and not scan.busy)
            published=Path(scan.result);assert published.is_file()
            root.goHome();until(lambda:named('scanCloseDialog'))
            assert all(p.is_file() for p in pages) and scan.unsaved
            tap(button('Перевірити збереження'));until(lambda:not scan.busy)
            assert scan.closePending and scan.unconfirmed and all(p.is_file() for p in pages)
            assert list(published.parent.glob("*.pdf"))==[published]
            tap(button('Повернутися'));until(lambda:not scan.closePending)
            assert button('Відкрити у Файлах') is None
            assert button('Зберегти в новий файл') is not None
            opened=[];scan.folderRequested.connect(opened.append)
            scan.openResult()
            assert not opened and all(p.is_file() for p in pages) and scan.unsaved
            assert root.property('programId')=='sklo-scanner'
            root.goHome();until(lambda:named('scanCloseDialog'))
        # The old result can never be confirmed; explicit new save creates
        # an independent file. The close dialog must remain until success.
        with patch.object(backend,'confirm_save',side_effect=backend.PrintError('fixture')):
            tap(button('Перевірити збереження'));until(lambda:not scan.busy)
            assert scan.unconfirmed and scan.closePending
            (tmp/'save-slow').touch();(tmp/'save-started').unlink(missing_ok=True)
            tap(next(i for i in items(named('scanCloseDialog'))
                     if i.isVisible() and i.isEnabled() and i.property('label')=='Зберегти в новий файл'))
            until(lambda:(tmp/'save-started').exists())
            assert scan.busy and scan.unsaved and all(p.is_file() for p in pages)
            until(lambda:root.property('screenName')=='home')
            (tmp/'save-slow').unlink()
            assert len(list(published.parent.glob("*.pdf")))==2
            assert not any(p.exists() for p in pages) and published.is_file()
        root.setProperty('screenName','apps')
        root.showProgram('sklo-scanner');until(lambda:named('scannerProgram') and not scan.busy)
        scan.scan(0,300,'Color');until(lambda:scan.count==1 and not scan.busy)
        scan.scan(0,150,'Gray');until(lambda:scan.count==2 and not scan.busy)
        (tmp/'save-slow').touch(); scan.save('PDF'); until(lambda:(tmp/'save-started').exists())
        root.goHome(); until(lambda:named('scanCloseDialog'))
        assert scan.count==2 and scan.busy
        tap(button('Повернутися')); until(lambda:not scan.closePending)
        until(lambda:scan.result and not scan.busy)
        (tmp/'save-slow').unlink()
        path=Path(scan.result); assert path.is_file() and path.suffix=='.pdf'
        scan.openResult(); until(lambda:root.property('programId')=='sklo-files' and model.files and not model.files.busy and any(r['name']==path.name for r in model.files.rows))
        model.files.select(path.name); QTest.qWait(80); tap(named('filesPrintButton')); until(prepared)
        assert named('printDialog') and model.printing.pages==2
        assert model.printing.dismiss()
    finally:
        model.stop();view.close();view.setSource(QUrl());app.processEvents();delete(view)
    assert not warnings,warnings
def model_save_checks(tmp):
    import print_backend as backend
    from print_model import ScanModel
    from unittest.mock import patch
    from types import SimpleNamespace
    import stat
    tmp=Path(tmp);fixture=Fixture(tmp);os.environ.update(fixture.env())
    home=tmp/'home';home.mkdir(mode=0o700)
    scan=ScanModel(None,home);scan.activate()
    try:
        until(lambda:scan.scanners and not scan.busy)
        scan.scan(0,300,'Color');until(lambda:scan.count==1 and not scan.busy)
        page=scan._pages[0]
        with patch.object(backend.shutil,'disk_usage',return_value=SimpleNamespace(free=1)):
            scan.save('PDF');until(lambda:not scan.busy)
        assert 'Недостатньо місця' in scan.message and scan.unsaved and page.is_file()
        real=os.fsync
        def fsync(fd):
            if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError("fixture")
            real(fd)
        with patch.object(backend.os,'fsync',side_effect=fsync):
            scan.save('JPEG');until(lambda:scan.unconfirmed and not scan.busy)
        result=Path(scan.result)
        assert not scan.prepare_close()
        scan.deactivate()
        assert page.is_file() and scan.unconfirmed
        scan.activate()
        assert not scan.prepare_close()
        exits=[];scan.exitReady.connect(exits.append)
        scan.saveAndClose('PDF');until(lambda:exits==[True])
        assert not scan.unsaved and result.is_file()
        assert list(result.parent.iterdir())==[result]
        scan.deactivate();assert not page.exists()
    finally:scan.stop()
with tempfile.TemporaryDirectory() as tmp:model_save_checks(tmp)
with tempfile.TemporaryDirectory() as tmp:exercise(tmp)
'''

@unittest.skipUnless(importlib.util.find_spec('PySide6'),'Потрібний PySide6')
class PrintQmlTests(unittest.TestCase):
    def test_shared_dialog_and_scanner(self):
        result=subprocess.run([sys.executable,'-B','-X','faulthandler','-c',SCRIPT],cwd=SHELL,
            env={**os.environ,'QT_QPA_PLATFORM':'offscreen','QT_QUICK_BACKEND':'software','QT_SCALE_FACTOR':'1','QML_DISABLE_DISK_CACHE':'1'},capture_output=True,text=True,timeout=180)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn('.qml:',result.stderr)
        self.assertNotIn('QBasicTimer',result.stderr)
