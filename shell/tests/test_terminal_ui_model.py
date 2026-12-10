# SPDX-License-Identifier: GPL-2.0-or-later
"""028b: actual TerminalModel, isolated fake Qt and fake PTY. No real shell."""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch


class Bound:
    def __init__(self):self.slots=[]
    def connect(self,slot):self.slots.append(slot)
    def emit(self,*args):
        for slot in self.slots:slot(*args)


class Signal:
    def __init__(self,*args):pass
    def __set_name__(self,owner,name):self.name=name
    def __get__(self,obj,owner):
        return self if obj is None else obj.__dict__.setdefault(self.name,Bound())


class Object:
    def __init__(self,parent=None):pass


class Index:
    def __init__(self,row=-1):self._row=row
    def row(self):return self._row
    def isValid(self):return self._row>=0


class ListModel(Object):
    dataChanged=Signal()
    def index(self,row,column):return Index(row)
    def beginResetModel(self):pass
    def endResetModel(self):pass


class Timer(Object):
    def __init__(self,parent=None):self.timeout=Bound()
    def setInterval(self,ms):pass
    def start(self):pass
    def stop(self):pass


class Session:
    def __init__(self,cols,rows,home=None):
        self.alive=True
        self.closed=0
        self.thread=SimpleNamespace(is_alive=lambda:False,join=lambda *args:None)
        self.snapshot=(1,(),0,0,False,False)
        self.sent=[]
    def state(self):return self.snapshot,self.alive,"",(False,False)
    def resize(self,cols,rows):pass
    def close(self):self.closed+=1;self.alive=False
    def send(self,data):self.sent.append(data);return self.alive


def load_model():
    core=ModuleType("PySide6.QtCore")
    core.QAbstractListModel,core.QModelIndex,core.QObject=ListModel,Index,Object
    core.Property=lambda *args,**kwargs:property
    core.Signal=Signal
    core.Slot=lambda *args,**kwargs:lambda fn:fn
    core.Qt=SimpleNamespace(ItemDataRole=SimpleNamespace(UserRole=256,DisplayRole=0))
    core.QTimer=Timer
    gui=ModuleType("PySide6.QtGui")
    gui.QGuiApplication=Object
    backend=ModuleType("terminal_backend")
    backend.SUPERVISOR_TIMEOUT=0
    backend.Session=Session
    backend.dimensions=lambda cols,rows:(cols,rows)
    backend.key_bytes=lambda *args:b"x"
    backend.paste_bytes=lambda text,bracketed:text.encode()
    spec=importlib.util.spec_from_file_location("test_028b_model",Path(__file__).resolve().parents[1]/"terminal_model.py")
    mod=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{"PySide6":ModuleType("PySide6"),"PySide6.QtCore":core,
                                 "PySide6.QtGui":gui,"terminal_backend":backend}):
        spec.loader.exec_module(mod)
    return mod.TerminalModel


class TerminalUiModelTests(unittest.TestCase):
    def setUp(self):
        self.m=load_model()(factory=Session)
        self.m.activate()
        self.addCleanup(self.m.stop)
        self.first=self.m.current()
        self.m.add()
        self.second=self.m.current()
        self.m.add()
        self.third=self.m.current()

    def test_inactive_cancel_preserves_selection(self):
        m=self.m
        m.requestCloseTab(0)
        self.assertEqual((m.confirmation,m.closeLabel),("tab","1"))
        self.assertIs(m.current(),self.third)
        m.choose(0);m.add()
        self.assertIs(m.current(),self.third)
        self.assertEqual(len(m.tabs),3)
        m.cancel()
        self.assertEqual(m.closeLabel,"")
        self.assertIs(m.current(),self.third)
        self.assertTrue(self.first.alive)

    def test_inactive_accept_adjusts_index_without_switch(self):
        m=self.m
        m.requestCloseTab(0)
        m.accept()
        self.assertEqual(self.first.closed,1)
        self.assertTrue(self.second.alive and self.third.alive)
        self.assertIs(m.current(),self.third)
        self.assertEqual(m.selected,1)
        self.assertEqual([x["label"] for x in m.tabs],["2","3"])
        self.assertEqual(m.closeLabel,"")
        m.accept()
        self.assertEqual(self.first.closed,1)

    def test_inactive_after_selected_preserves_index(self):
        m=self.m
        m.choose(0)
        m.requestCloseTab(2)
        m.accept()
        self.assertIs(m.current(),self.first)
        self.assertEqual(m.selected,0)
        self.assertTrue(self.second.alive)
        self.assertEqual(self.third.closed,1)

    def test_close_current_and_last(self):
        m=self.m
        m.requestClose();m.accept()
        self.assertEqual(self.third.closed,1)
        self.assertIs(m.current(),self.second)
        m.requestClose();m.accept()
        self.assertIs(m.current(),self.first)
        self.assertEqual(len(m.tabs),1)
        m.requestClose();m.accept()
        self.assertEqual(self.first.closed,1)
        self.assertEqual(m.tabs,[])
        self.assertEqual(m.selected,-1)
        self.assertTrue(m.canAdd)

    def test_dead_session_and_invalid_index(self):
        m=self.m
        for index in (-1,3,200):
            m.requestCloseTab(index)
            self.assertEqual(m.confirmation,"")
        self.second.alive=False
        m.requestCloseTab(1)
        self.assertEqual(m.confirmation,"")
        self.assertEqual(self.second.closed,1)
        self.assertIs(m.current(),self.third)

    def test_exit_overrides_tab_confirmation_not_wrong_session(self):
        m=self.m
        m.requestCloseTab(0)
        self.assertFalse(m.prepareExit())
        self.assertEqual((m.confirmation,m.closeLabel),("exit",""))
        result=[]
        m.exitReady.connect(result.append)
        m.cancel()
        self.assertEqual(result,[False])
        m.accept()
        self.assertTrue(self.first.alive and self.second.alive and self.third.alive)

    def test_hint_once_per_model_not_per_activation(self):
        m=self.m
        self.assertTrue(m.takeHint())
        self.assertFalse(m.takeHint())
        m.deactivate();m.activate()
        self.assertFalse(m.takeHint())


if __name__=="__main__":unittest.main()
