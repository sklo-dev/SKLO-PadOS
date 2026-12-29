# SPDX-License-Identifier: GPL-2.0-or-later
"""Етап 2б нового вигляду: Калькулятор, Конвертер, Сканер і діалог друку."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SHELL = Path(__file__).resolve().parents[1]
SCRIPT = r'''
import os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0,str(Path('tests').resolve()))
from test_049_print_backend import Fixture, TOOLS
from PySide6.QtCore import QObject, QPointF, QUrl, Qt
from PySide6.QtGui import QGuiApplication, QImage, QImageReader, QColor
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from shiboken6 import delete
from builtin_programs import TILES, Calculator
from main import load_config, external_settings, HERE
from programs_model import ProgramsModel
from keyboard_bridge import attach_keyboard
import print_backend as backend

app=QGuiApplication([])
def until(predicate, seconds=30):
    end=time.monotonic()+seconds
    while not predicate():
        assert time.monotonic()<end, 'deadline'
        QTest.qWait(20)

calc=Calculator()
assert calc.preview('2+3')=='5' and calc.preview('5')=='' and calc.preview('2+')=='' and calc.preview('1÷0')==''
assert calc.history==[]

tmp=Path(tempfile.mkdtemp()); fixture=Fixture(tmp)
# Фальшивий pdftoppm: справжній PNG замість першої сторінки.
picture=QImage(60,84,QImage.Format.Format_RGB32); picture.fill(QColor('white'))
assert picture.save(str(tmp/'first.png'))
tool=fixture.bin/'pdftoppm'
tool.write_text('#!/bin/sh\nfor last; do :; done\ncp "$PRINT_FIXTURE/first.png" "$last.png"\n'); tool.chmod(0o700)
page=QImage(64,96,QImage.Format.Format_RGB32); page.fill(QColor('white'))
page.setDotsPerMeterX(11811); page.setDotsPerMeterY(11811)
assert page.save(str(tmp/'page.jpg'))
os.environ.update(fixture.env())
home=tmp/'home'; home.mkdir(mode=0o700)

view=QQuickView(); model=ProgramsModel(view,home=home,sound=False)
bridge=attach_keyboard(view)
live={'clock':'12:34','date':'Субота','tone':'night','battery':{'state':'battery','percent':84,'severity':'normal'},'wifi':{'state':'up','arcs':3},'bluetooth':'on','volume':10}
view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView); view.resize(768,1024)
view.setInitialProperties({'settings':external_settings(load_config(HERE/'tests/legacy-shell.json')),'live':live,'screenName':'apps','asyncAssets':False,'programModel':model,'programTiles':list(TILES)})
warnings=[]; view.engine().warnings.connect(lambda es:warnings.extend(e.toString() for e in es))
view.setSource(QUrl.fromLocalFile(str(HERE/'qml/Main.qml')))
assert view.status()==QQuickView.Status.Ready,view.errors()
view.show(); until(view.isExposed); root=view.rootObject()

def items(item):
    yield item
    for child in item.childItems(): yield from items(child)
def every(name):return [i for i in items(root) if i.objectName()==name and i.isVisible()]
def one(name):
    until(lambda:every(name)); return every(name)[0]
def button(label):return next((i for i in items(root) if i.isVisible() and i.property('label')==label),None)
def centre(item):return item.mapToScene(item.boundingRect().center()).toPoint()
def tap(item):
    assert item is not None and item.isEnabled()
    assert item.width()>=44 and item.height()>=44,(item.objectName(),item.property('label'),item.width(),item.height())
    QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,centre(item)); QTest.qWait(40)
def back():root.back(); QTest.qWait(40)
def apps():until(lambda:root.property('screenName')=='apps' and not every('programPanel'))
def shot(name):
    folder=os.environ.get('SKLO_SHOTS')
    if folder:
        for tone in ('night','day'):
            root.setProperty('live',{**live,'tone':tone}); QTest.qWait(400)
            view.grabWindow().save(f'{folder}/{name}-{tone}.png')
        root.setProperty('live',live); QTest.qWait(200)
def redesigned(ident,name):
    apps(); root.showProgram(ident); until(lambda:every(name))
    program=one(name); point=program.mapToScene(QPointF())
    assert (point.x(),point.y(),program.width())==(0,30,768),(point,program.width())
    assert button('‹ Назад') is None
    return program

# Калькулятор: окрема програма без Конвертера.
redesigned('sklo-calculator','calculatorProgram')
assert button('Конвертер') is None and not every('converterProgram')
for key in ('1','2','×','3'):tap(one('calculatorKey-'+key))
assert model.preview=='36' and one('calculatorPreview').property('text')=='= 36' and model.history==[]
tap(one('calculatorCopy')); assert QGuiApplication.clipboard().text()=='36'
tap(one('calculatorKey-=')); assert model.result=='36' and model.preview=='' and len(model.history)==1
tap(one('calculatorHistoryButton')); until(lambda:every('calculatorHistory'))
shot('calculator-history')
back(); assert not every('calculatorHistory') and root.property('screenName')=='program'
shot('calculator')
tap(one('calculatorHistoryButton')); tap(one('calculatorHistoryClear'))
assert model.history==[] and not every('calculatorHistoryClear')
tap(one('calculatorKey-AC'))
for key in ('1','÷','0','='):tap(one('calculatorKey-'+key))
assert 'нуль' in one('calculatorError').property('text')
tap(one('calculatorKey-AC')); assert not every('calculatorError')
back(); back(); apps()

# Конвертер: окрема програма, вбудована цифрова панель, копіювання.
converter=redesigned('sklo-converter','converterProgram')
assert model.converter.active
until(lambda:not model.converter.busy)
tap(one('converterCategory-Довжина'))
tap(one('converterKey-AC'))
for key in ('2','.','5'):tap(one('converterKey-'+key))
assert model.converter.amount=='2.5' and one('converterResult').property('text')=='250'
tap(one('converterKey-.')); assert model.converter.amount=='2.5'
tap(one('converterKey-±')); assert model.converter.amount=='-2.5'
tap(one('converterKey-±')); tap(one('converterKey-⌫')); tap(one('converterKey-00'))
assert model.converter.amount=='2.00'
assert one('converterRateLine').property('text')=='1 м = 100 см'
assert [r['key'] for r in model.converter.equivalents]==['мм','км','дюйм']
tap(one('converterCopy')); assert QGuiApplication.clipboard().text()==model.converter.result
tap(one('converterUnit-source-км')); assert model.converter.source=='км'
tap(one('converterUnit-target-мм')); assert model.converter.target=='мм'
tap(one('converterKey-⇄')); assert (model.converter.source,model.converter.target)==('мм','км')
tap(one('converterSwap')); assert model.converter.source=='км'
tap(every('converterEquivalent')[0]); assert model.converter.target=='см'
shot('converter')
tap(one('converterCategory-Температура'))
assert one('converterRateLine').property('text')=='°F = °C × 9/5 + 32'
amount=one('converterAmount')
tap(amount); until(lambda:every('shellKeyboard'))
bottom=amount.mapToScene(QPointF(0,amount.height())).y()
assert bottom<=1024-223,bottom
back(); until(lambda:not every('shellKeyboard'))
tap(one('converterCategory-Валюти')); until(lambda:not model.converter.busy)
tap(one('converterSource')); until(lambda:every('converterCurrencySearch'))
back(); assert not every('converterCurrencySearch') and root.property('screenName')=='program'
shot('converter-currency')
tap(one('converterCategory-Обсяг даних')); shot('converter-data')
back(); apps(); assert not model.converter.active

# Сканер: сторінка головна, поворот, видалення, друк, параметри.
redesigned('sklo-scanner','scannerProgram')
scan=model.scanner; until(lambda:scan.scanners and not scan.busy)
shot('scanner-idle')
tap(one('scannerParams')); until(lambda:every('scannerParamsSheet'))
tap(button('150 dpi')); tap(button('Сірий'))
shot('scanner-params')
back(); assert not every('scannerParamsSheet') and root.property('screenName')=='program'
program=one('scannerProgram')
assert program.property('dpi')==150 and program.property('mode')=='Gray'
tap(one('scannerScan')); until(lambda:scan.count==1 and not scan.busy)
tap(one('scannerScanMore')); until(lambda:scan.count==2 and not scan.busy)
tap(one('scannerMore')); until(lambda:scan.count==3 and not scan.busy)
assert program.property('selected')==2
assert one('scannerStage').height()>=600,one('scannerStage').height()
preview=one('scannerPreview'); until(lambda:preview.property('paintedWidth')>0)
assert preview.height()>=500
tap(one('scannerThumb0')); assert program.property('selected')==0
assert 'Сторінка 1 з 3' in one('scannerPageInfo').property('text')
first,second,third=scan._pages
original=first.read_bytes()
def shown(path):
    reader=QImageReader(str(path)); reader.setAutoTransform(True)
    image=reader.read(); assert not image.isNull()
    return image
assert (shown(first).width(),shown(first).height())==(64,96)
for turned in ((96,64),(64,96),(96,64),(64,96)):
    before=scan.pages[0]['url']
    tap(one('scannerRotate')); until(lambda:not scan.busy)
    assert (shown(first).width(),shown(first).height())==turned,turned
    assert scan.pages[0]['url']!=before and backend.jpeg_dimensions(first,150)==(64,96)
    until(lambda:one('scannerPreview').property('paintedWidth')>0)
assert first.read_bytes()[-200:]==original[-200:] and QImage(str(first)).dotsPerMeterX()==11811
assert first.stat().st_mode&0o777==0o600 and not list(first.parent.glob('turn-*'))
tap(one('scannerThumb1')); tap(one('scannerDelete'))
assert scan.count==2 and not second.exists() and first.exists() and third.exists()
# Нова сторінка після видалення не перезаписує наявну.
tap(one('scannerScanMore')); until(lambda:scan.count==3 and not scan.busy)
assert len(set(scan._pages))==3 and all(p.is_file() for p in scan._pages)
tap(button('Видалити останню')); assert scan.count==2
shot('scanner-scans')
tap(one('scannerPrint'))
until(lambda:model.printing.active and not model.printing.busy and len(model.printing.printers)==2)
assert model.printing.pages==2 and model.printing._source.read_bytes().startswith(b'%PDF-')
assert model.printing.preview.isValid() and not list(model.printing._source.parent.glob('*.jpg'))
dialog=one('printDialog'); picture=one('printPreview'); until(lambda:picture.property('paintedWidth')>0)
assert one('printTitle').property('text')=='Скановані сторінки · Сторінок: 2'
shot('print-dialog')
back(); until(lambda:not every('printDialog'))
assert root.property('programId')=='sklo-scanner' and scan.count==2
assert not fixture.calls('lp') and all(p.is_file() for p in scan._pages)
back(); until(lambda:every('scanCloseDialog'))
shot('scanner-close')
back(); assert not every('scanCloseDialog') and root.property('programId')=='sklo-scanner'
back(); tap(button('Відкинути')); until(lambda:root.property('screenName')!='program')

model.stop(); view.close(); view.setSource(QUrl()); app.processEvents(); delete(view)
assert not warnings,warnings
'''


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "Потрібний PySide6")
class ToolsQmlTests(unittest.TestCase):
    def test_redesigned_tools(self):
        result = subprocess.run([sys.executable, "-B", "-X", "faulthandler", "-c", SCRIPT], cwd=SHELL,
                                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software",
                                     "QT_SCALE_FACTOR": "1", "QML_DISABLE_DISK_CACHE": "1"},
                                capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn(".qml:", result.stderr)
        self.assertNotIn("QBasicTimer", result.stderr)


if __name__ == "__main__":
    unittest.main()
