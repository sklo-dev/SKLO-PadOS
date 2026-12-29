# SPDX-License-Identifier: GPL-2.0-or-later
"""048 fake storage only for testing the Qt boundary, never real credentials."""
from vault_store import WrongPassword, VaultError


class VaultFixture:
    def __init__(self):
        self.db=None
        self.warning=""
        self.created=False
        self.items={}
        self.calls=[]
        self.idle=5
        self.slow=None

    def exists(self):return self.created
    def create(self,password):
        self.created=True
        self.unlock(password)
    def unlock(self,password):
        if self.slow is not None:
            self.slow.wait(3)
        if password!="Synthetic vault master 048":
            raise WrongPassword("fixture")
        self.db=object()
    def lock(self):self.db=None
    def load_idle(self):return self.idle
    def save_idle(self,value):self.idle=value;return value
    def rows(self,kind,query=""):
        self.calls.append(("rows",kind))
        return [dict(id=i,kind=k,title=v["title"],login=v.get("login",""),keyType=v.get("keyType",""))
                for i,(k,v,trash) in self.items.items()
                if (kind=="trash")==trash and (kind=="trash" or query or k==kind)
                and query.casefold() in v["title"].casefold()]
    def codes(self,now):
        self.calls.append(("codes",now))
        return {i:dict(code="123456",remaining=30-now%30,period=30)
                for i,(k,v,trash) in self.items.items() if k=="totp" and not trash}
    def save_entry(self,kind,fields):
        i=fields.get("id") or str(len(self.items)+1)
        self.items[i]=(kind,dict(fields,id=i,kind=kind),False)
    def detail(self,ident,kind):return dict(self.items[ident][1])
    def card(self,ident,kind):
        v=self.items[ident][1]
        return dict(id=ident,kind=kind,title=v["title"],login=v.get("login",""),url=v.get("url",""),
                    note=v.get("note",""),keyType=v.get("keyType",""),hasSecret=bool(v.get("secret")),
                    strength=1,updated="01.01.2026")
    def empty_trash(self):
        self.items={i:row for i,row in self.items.items() if not row[2]}
    def copy_value(self,kind,ident,field):
        if kind=="totp":return "123456"
        return self.items[ident][1].get(field,"")
    def trash(self,kind,ident):
        k,v,_=self.items[ident];self.items[ident]=(k,v,True)
    def restore(self,ident):
        k,v,_=self.items[ident];self.items[ident]=(k,v,False)
    def delete(self,ident):del self.items[ident]
