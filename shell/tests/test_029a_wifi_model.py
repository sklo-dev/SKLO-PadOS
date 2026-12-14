# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise exact SettingsModel Wi-Fi methods with a synchronous fake worker.
No Qt, NetworkManager, DBus, password file or actual network mutation.
"""
import ast
from pathlib import Path
import unittest

UUID="11111111-1111-4111-8111-111111111111"
OTHER="22222222-2222-4222-8222-222222222222"

SOURCE=Path(__file__).resolve().parents[1]/"settings_model.py"
def methods():
    root=ast.parse(SOURCE.read_text())
    model=next(node for node in root.body if isinstance(node,ast.ClassDef) and node.name=="SettingsModel")
    selected=[]
    for node in model.body:
        if isinstance(node,ast.FunctionDef) and node.name in ("wifiForget","wifiConnectSaved","wifiConnect","_wifi_connect","respond"):
            node.decorator_list=[]
            selected.append(node)
    assert len(selected)==5
    ns={}
    exec(compile(ast.Module(body=selected,type_ignores=[]),str(SOURCE),"exec"),ns)
    return {node.name:ns[node.name] for node in selected}

class Harness:
    def __init__(self):
        self._page="wifi";self.busy=False;self._dialog={};self._pair=None;self.calls=[];self.error=""
        self._data={"wifi":{"saved":[{"id":"saved","uuid":UUID,"label":"Test","apId":"ap","connected":False}],
                     "networks":[{"id":"ap","label":"Test","secure":True,"security":"psk","saved":True}]}}
        self.nm=self
    def _set_dialog(self,dialog):self._dialog=dialog
    def _set_error(self,message):self.error=message
    def _submit(self,fn):
        if self.busy:return False
        fn();return True
    def forget(self,ident,uuid):
        self.calls.append(("forget",ident,uuid))
        self._data["wifi"]["saved"]=[]
        self._data["wifi"]["networks"][0]["saved"]=False
        return self._data["wifi"]
    def connect_saved(self,ident,uuid,ap):
        self.calls.append(("saved",ident,uuid,ap))
        return self._data["wifi"]
    def connect(self,ident,password):
        self.calls.append(("connect",ident,password))
        return self._data["wifi"]

for name,fn in methods().items():setattr(Harness,name,fn)

class WifiTests(unittest.TestCase):
    def setUp(self):self.m=Harness()
    def test_forget_requires_confirmation(self):
        m=self.m;m.wifiForget("saved",UUID)
        self.assertEqual(m._dialog["source"],"wifi-forget")
        self.assertIn("пароль",m._dialog["message"])
        self.assertEqual(m.calls,[])
        m.respond(False,"")
        self.assertEqual(m.calls,[])
        self.assertEqual(m._dialog,{})
    def test_forget_and_reconnect_with_password(self):
        m=self.m;m.wifiForget("saved",UUID);m.respond(True,"")
        self.assertEqual(m.calls,[("forget","saved",UUID)])
        m.wifiConnect("ap")
        self.assertEqual(m._dialog["kind"],"password")
        m.respond(False,"")
        self.assertEqual(m.calls,[("forget","saved",UUID)])
        m.wifiConnect("ap");m.respond(True,"synthetic-only")
        self.assertEqual(m.calls,[("forget","saved",UUID),("connect","ap","synthetic-only")])
        self.assertEqual(m._dialog,{})
    def test_unknown_stale_busy_wrong_page_refused(self):
        m=self.m;m.wifiForget("absent",UUID);self.assertFalse(m._dialog)
        m.busy=True;m.wifiForget("saved",UUID);self.assertFalse(m._dialog)
        m.busy=False;m._page="root";m.wifiForget("saved",UUID);self.assertFalse(m._dialog)
        m._page="wifi";m.wifiForget("saved",UUID);m._page="root";m.respond(True,"")
        self.assertEqual(m.calls,[])
        m._page="wifi";m.wifiForget("saved",UUID);m._data["wifi"]["saved"]=[];m.respond(True,"")
        self.assertEqual(m.calls,[])
    def test_061b1_dialog_uuid_cannot_follow_reused_path(self):
        m=self.m;m.wifiForget("saved",UUID)
        self.assertEqual(m._dialog["uuid"],UUID)
        m._data["wifi"]["saved"][0]["uuid"]=OTHER
        m.respond(True,"")
        self.assertFalse(m.calls)
        self.assertIn("не підтверджено",m.error)
        m.wifiForget("saved",UUID)
        self.assertFalse(m._dialog)
        m.wifiConnectSaved("saved",UUID)
        self.assertFalse(m.calls)
        m.wifiConnectSaved("saved",OTHER)
        self.assertEqual(m.calls,[("saved","saved",OTHER,"ap")])

    def test_double_confirmation_not_repeated(self):
        m=self.m;m.wifiForget("saved",UUID);m.respond(True,"");m.respond(True,"")
        self.assertEqual(m.calls,[("forget","saved",UUID)])

if __name__=="__main__":unittest.main()
