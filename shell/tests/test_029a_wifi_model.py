# SPDX-License-Identifier: GPL-2.0-or-later
"""Exercise exact SettingsModel Wi-Fi methods with a synchronous fake worker.
No Qt, NetworkManager, DBus, password file or actual network mutation.
"""
import ast
from pathlib import Path
import unittest

SOURCE=Path(__file__).resolve().parents[1]/"settings_model.py"
def methods():
    root=ast.parse(SOURCE.read_text())
    model=next(node for node in root.body if isinstance(node,ast.ClassDef) and node.name=="SettingsModel")
    selected=[]
    for node in model.body:
        if isinstance(node,ast.FunctionDef) and node.name in ("wifiForget","wifiConnect","_wifi_connect","respond"):
            node.decorator_list=[]
            selected.append(node)
    assert len(selected)==4
    ns={}
    exec(compile(ast.Module(body=selected,type_ignores=[]),str(SOURCE),"exec"),ns)
    return {node.name:ns[node.name] for node in selected}

class Harness:
    def __init__(self):
        self._page="wifi";self.busy=False;self._dialog={};self._pair=None;self.calls=[];self.error=""
        self._data={"wifi":{"saved":[{"id":"saved","label":"Test"}],
                     "networks":[{"id":"ap","label":"Test","secure":True,"security":"psk","saved":True}]}}
        self.nm=self
    def _set_dialog(self,dialog):self._dialog=dialog
    def _set_error(self,message):self.error=message
    def _submit(self,fn):
        if self.busy:return False
        fn();return True
    def forget(self,ident):
        self.calls.append(("forget",ident))
        self._data["wifi"]["saved"]=[]
        self._data["wifi"]["networks"][0]["saved"]=False
        return self._data["wifi"]
    def connect(self,ident,password):
        self.calls.append(("connect",ident,password))
        return self._data["wifi"]

for name,fn in methods().items():setattr(Harness,name,fn)

class WifiTests(unittest.TestCase):
    def setUp(self):self.m=Harness()
    def test_forget_requires_confirmation(self):
        m=self.m;m.wifiForget("saved")
        self.assertEqual(m._dialog["source"],"wifi-forget")
        self.assertIn("пароль",m._dialog["message"])
        self.assertEqual(m.calls,[])
        m.respond(False,"")
        self.assertEqual(m.calls,[])
        self.assertEqual(m._dialog,{})
    def test_forget_and_reconnect_with_password(self):
        m=self.m;m.wifiForget("saved");m.respond(True,"")
        self.assertEqual(m.calls,[("forget","saved")])
        m.wifiConnect("ap")
        self.assertEqual(m._dialog["kind"],"password")
        m.respond(False,"")
        self.assertEqual(m.calls,[("forget","saved")])
        m.wifiConnect("ap");m.respond(True,"synthetic-only")
        self.assertEqual(m.calls,[("forget","saved"),("connect","ap","synthetic-only")])
        self.assertEqual(m._dialog,{})
    def test_unknown_stale_busy_wrong_page_refused(self):
        m=self.m;m.wifiForget("absent");self.assertFalse(m._dialog)
        m.busy=True;m.wifiForget("saved");self.assertFalse(m._dialog)
        m.busy=False;m._page="root";m.wifiForget("saved");self.assertFalse(m._dialog)
        m._page="wifi";m.wifiForget("saved");m._page="root";m.respond(True,"")
        self.assertEqual(m.calls,[])
        m._page="wifi";m.wifiForget("saved");m._data["wifi"]["saved"]=[];m.respond(True,"")
        self.assertEqual(m.calls,[])
    def test_double_confirmation_not_repeated(self):
        m=self.m;m.wifiForget("saved");m.respond(True,"");m.respond(True,"")
        self.assertEqual(m.calls,[("forget","saved")])

if __name__=="__main__":unittest.main()
