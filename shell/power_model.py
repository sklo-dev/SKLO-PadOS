# SPDX-License-Identifier: GPL-2.0-or-later
"""Only the documented CLI. OK means acceptance, not shutdown."""
import json,re,subprocess,threading
MODES={"default":"За замовчуванням (до 80 %)","travel":"Перед дорогою (до 100 %)","fast":"Швидка (до 80 %)","perm":"Постійно на зарядці (тримати 60 %)"}
FULL_REBOOT_WARNING="Може зависнути після сну. Тоді утримуйте живлення + гучність− 20 с."
ACTIONS={"poweroff":"Вимкнути?","reboot":"Перезапустити?",
         "reboot-full":"Повний перезапуск?","firmware":"Перезапустити в меню UEFI?"}
ADVANCED_ACTIONS=("reboot-full","firmware","kernel")
def action_allowed(page,action):
    return ((page=="shutdown" and action in ("poweroff","reboot")) or
            (page=="advanced" and action in ADVANCED_ACTIONS))
IDENT=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,31}\Z")
class PowerError(Exception):
    pass
class PowerModel:
    def __init__(self,executable="/usr/local/bin/sklo-power"):
        self.executable=executable
        self.status=None
        self.pending=None
        self._lock=threading.Lock()
        self._stopped=False
        self._processes=set()

    @staticmethod
    def _kill(process):
        try:
            process.kill()
        except OSError:
            pass

    def stop(self):
        with self._lock:
            self._stopped=True
            for process in self._processes:
                self._kill(process)

    def _call(self,*args):
        unavailable="Помічник живлення недоступний або не відповідає"
        try:
            with self._lock:
                if self._stopped:
                    raise PowerError(unavailable)
            with subprocess.Popen([self.executable,*args],stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as process:
                with self._lock:
                    self._processes.add(process)
                    if self._stopped:
                        self._kill(process)
                try:
                    output,_=process.communicate(timeout=16)
                except subprocess.TimeoutExpired:
                    self._kill(process)
                    raise
                finally:
                    with self._lock:
                        self._processes.remove(process)
        except (OSError,subprocess.TimeoutExpired):
            raise PowerError(unavailable) from None
        if process.returncode:
            raise PowerError("Помічник живлення відхилив запит" if process.returncode==1 else "Помічник живлення недоступний")
        if len(output)>16384:
            raise PowerError("Некоректна відповідь помічника")
        return output

    def refresh(self):
        self.status=None
        try:
            obj=json.loads(self._call("status"))
            required={"mode","kernel","kernels"}
            if (type(obj) is not dict or not required<=obj.keys()<=required|{"volume"} or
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
            volume=obj.get("volume")
            if type(volume) is not int or not 0<=volume<=16:
                obj.pop("volume",None)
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
    def set_volume(self,level):
        if type(level) is not int or not 0<=level<=16:
            raise PowerError("Неприпустимий рівень гучності")
        self._ok("volume",str(level))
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
        if action in ADVANCED_ACTIONS:
            title += "\n\n" + FULL_REBOOT_WARNING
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
