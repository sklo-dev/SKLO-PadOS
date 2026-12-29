# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise queued delivery and the converter's lifecycle without Qt.
Actual QML and Qt integration remain in test_programs_qml.py.
"""
import importlib.util
from pathlib import Path
from queue import Empty, Queue
import sys
import tempfile
from threading import Event, get_ident
import time
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch
from converter import CURRENCY, DAY, RETRY, RateService
from test_converter import fixture_fetch, stamp


class BoundSignal:
    def __init__(self, queue):
        self.queue=queue;self.slots=[]
    def connect(self, slot, connection=None):self.slots.append((slot,connection))
    def emit(self,*args):
        for slot,connection in self.slots:
            if connection=='queued':self.queue.put((slot,args))
            else:slot(*args)


def load_model(queue):
    class Signal:
        def __init__(self,*args):pass
        def __set_name__(self,owner,name):self.name=name
        def __get__(self,obj,owner):
            if obj is None:return self
            return obj.__dict__.setdefault('signal_'+self.name,BoundSignal(queue))
    class Object:
        def __init__(self,parent=None):pass
    pyside=ModuleType('PySide6');core=ModuleType('PySide6.QtCore')
    core.QObject=Object;core.Signal=Signal
    core.Qt=SimpleNamespace(ConnectionType=SimpleNamespace(QueuedConnection='queued'))
    core.Property=lambda *a,**k:property
    core.Slot=lambda *a,**k:lambda f:f
    spec=importlib.util.spec_from_file_location('fakeqt_converter_model',Path(__file__).resolve().parents[1]/'converter_model.py')
    module=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{'PySide6':pyside,'PySide6.QtCore':core}):spec.loader.exec_module(module)
    return module.ConverterModel


class ModelTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.queue=Queue();self.owner=get_ident();self.calls=[];self.zone='Europe/Berlin';self.now=stamp(2026,12,9)
        self.gate=Event();self.gate.set();self.started=Event();self.unit_changes=[];self.change_threads=[]
        self.service=RateService(self.tmp.name,clock=lambda:self.now,zone=lambda:self.zone,fetch=self.fetch)
        self.model=load_model(self.queue)(home=self.tmp.name,service=self.service)
        self.addCleanup(self.model.worker.shutdown,wait=True);self.addCleanup(self.model.stop);self.addCleanup(self.gate.set)
        self.model.unitsChanged.connect(lambda:self.unit_changes.append(get_ident()))
        self.model.changed.connect(lambda:self.change_threads.append(get_ident()))
        # Avoid creating real file watchers when PySide6 is present. The test
        # calls the event handler directly for deterministic zone changes.
        self.model._watch_zone=lambda:None

    def fetch(self,source,day):
        self.calls.append((source,day,get_ident()));self.started.set()
        if not self.gate.wait(3):raise TimeoutError('fixture')
        return fixture_fetch(source,day)

    def until(self,predicate):
        deadline=time.monotonic()+4
        while not predicate() and time.monotonic()<deadline:
            try:slot,args=self.queue.get(timeout=.05)
            except Empty:continue
            slot(*args)
        self.assertTrue(predicate())

    def test_foreground_queued_delivery_and_units_signal(self):
        m=self.model;m.setCategory(CURRENCY);m.refresh();m.updateRates()
        self.assertFalse(m.busy);self.assertEqual(self.calls,[])
        self.gate.clear();m.activate();self.assertTrue(m.busy);self.assertTrue(self.started.wait(2))
        self.assertNotEqual(self.calls[0][2],self.owner)
        self.assertFalse(m.result);self.gate.set()
        self.until(lambda:not m.busy)
        self.assertEqual(len(self.calls),2)
        self.assertIn('EUR (Німеччина)',m.primaryCurrency)
        self.assertEqual((m.source,m.target,m.result),('EUR','UAH','48'))
        self.assertEqual(m.units[0]['key'],'EUR')
        before=len(self.unit_changes)
        m.setAmount('2');self.assertEqual(m.result,'96');m.setAmount('3');self.assertEqual(m.result,'144')
        m.setUnit('target','USD');self.assertEqual(m.result,'3.6');m.swap();self.assertEqual((m.source,m.target),('USD','EUR'))
        self.assertEqual(len(self.unit_changes),before)
        self.assertTrue(all(t==self.owner for t in self.change_threads+self.unit_changes))
        self.assertIn('ЄЦБ',m.rateStatus)
        m.setUnit('target','GBP');m.deactivate();m.activate();self.until(lambda:not m.busy)
        self.assertEqual((m.source,m.target),('EUR','GBP'));self.assertEqual(len(self.calls),2)

    def test_close_cancels_remaining_and_reopen(self):
        m=self.model;self.gate.clear();m.activate();self.assertTrue(self.started.wait(2))
        m.deactivate();self.gate.set();self.until(lambda:not m.busy)
        self.assertEqual(len(self.calls),1);self.assertFalse(m.active)
        m.refresh();self.assertEqual(len(self.calls),1)
        m.activate();self.until(lambda:not m.busy)
        self.assertEqual([x[0] for x in self.calls],['ECB','NBU'])

    def test_zone_change_and_manual(self):
        m=self.model;m.setCategory(CURRENCY);m.activate();self.until(lambda:not m.busy)
        self.zone='Europe/Warsaw';m._zone_changed('/etc');self.until(lambda:not m.busy)
        self.assertEqual((m.source,m.target),('PLN','UAH'));self.assertEqual(m.units[0]['key'],'PLN')
        self.assertEqual([x[0] for x in self.calls],['ECB','NBU','NBP'])
        m.updateRates();self.until(lambda:not m.busy);self.assertIn('15 хв',m.rateWarning)
        self.now+=RETRY;m.updateRates();self.until(lambda:not m.busy);self.assertEqual(len(self.calls),6)
        self.now+=DAY;m._zone_changed('/etc');self.until(lambda:not m.busy)
        self.assertEqual(len(self.calls),6)


if __name__=='__main__':unittest.main()
