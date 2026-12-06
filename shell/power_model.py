# SPDX-License-Identifier: GPL-2.0-or-later
"""Only the documented CLI. OK means acceptance, not shutdown."""
import json,re,subprocess
MODES={"default":"За замовчуванням (до 80 %)","travel":"Перед дорогою (до 100 %)","fast":"Швидка (до 80 %)","perm":"Постійно на зарядці (тримати 60 %)"}
ACTIONS={"poweroff":"Вимкнути?","reboot":"Перезапустити?","firmware":"Перезапустити в меню UEFI?"}
IDENT=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z")
class PowerError(Exception):
    pass
class PowerModel:
    def __init__(self,executable="/usr/local/bin/sklo-power"):
        self.executable=executable
        self.status=None
        self.pending=None
    def _call(self,*args):
        try:
            result=subprocess.run([self.executable,*args],stdin=subprocess.DEVNULL,capture_output=True,timeout=16,check=False)
        except (OSError,subprocess.TimeoutExpired):
            raise PowerError("Помічник живлення недоступний або не відповідає") from None
        if result.returncode:
            raise PowerError("Помічник живлення відхилив запит" if result.returncode==1 else "Помічник живлення недоступний")
        if len(result.stdout)>16384:raise PowerError("Некоректна відповідь помічника")
        return result.stdout
    def refresh(self):
        self.status=None
        try:
            obj=json.loads(self._call("status"))
            if (type(obj) is not dict or obj.keys()!={"mode","kernel","kernels"} or
                obj["mode"] not in MODES or type(obj["kernel"]) is not str or
                not 0<len(obj["kernel"])<=255 or not obj["kernel"].isprintable() or
                type(obj["kernels"]) is not list or len(obj["kernels"])>16):
                raise ValueError
            ids=set()
            for item in obj["kernels"]:
                if (type(item) is not dict or item.keys()!={"id","label"} or
                    type(item["id"]) is not str or not IDENT.fullmatch(item["id"]) or
                    item["id"] in ids or type(item["label"]) is not str or
                    not 0<len(item["label"])<=80 or not item["label"].isprintable()):
                    raise ValueError
                ids.add(item["id"])
        except (ValueError,TypeError,KeyError,RecursionError):
            raise PowerError("Некоректний стан живлення") from None
        self.status=obj
        return obj
    def _ok(self,*args):
        if self._call(*args)!=b"OK\n":raise PowerError("Некоректна відповідь помічника")
    def charge(self,mode):
        if mode not in MODES:raise PowerError("Невідомий режим зарядки")
        self._ok("charge-mode",mode)
        return self.refresh()
    def prepare(self,action,ident=""):
        self.pending=None
        if action in ACTIONS:
            args=("power",action)
            title=ACTIONS[action]
        elif action=="kernel" and self.status is not None:
            match=next((v for v in self.status["kernels"] if v["id"]==ident),None)
            if match is None:raise PowerError("Варіант ядра недоступний")
            args=("reboot-kernel",ident)
            title=f'Перезапустити й разово запустити ядро „{match["label"]}“?'
        else:raise PowerError("Невідома дія живлення")
        self.pending=args
        return title
    def take_confirmation(self,accepted):
        args,self.pending=self.pending,None
        return args if accepted else None
    def execute_confirmed(self,args):
        if args is None:return False
        self._ok(*args)
        return True
    def confirm(self,accepted):
        return self.execute_confirmed(self.take_confirmation(accepted))
