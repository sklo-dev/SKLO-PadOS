# SPDX-License-Identifier: GPL-2.0-or-later
"""One lazy storage worker, explicit confirmation and user-only visibility."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from pathlib import Path
import time
from PySide6.QtCore import QObject, Property, Signal, Slot, Qt
from app_storage import AppStorage, Visibility, catalog, FilesError, BACKUP

class AppManager(QObject):
    changed=Signal()
    hiddenChanged=Signal()
    pinRequested=Signal(str)
    _done=Signal(object)

    def __init__(self,parent=None,*,config,tiles,home=None,programs=None,fixture=False):
        super().__init__(parent)
        self.fixture=fixture
        self.programs=programs
        self.home=Path(home or Path.home())
        self.store=Visibility(self.home,[a["app_id"] for a in config["apps"]+config["dock"]["apps"]])
        self.storage=AppStorage(self.home)
        self._catalog=catalog(config,tiles)
        self._by_id={r["app_id"]:r for r in self._catalog}
        self._hidden=[]
        self._visibility_ok=not fixture
        self._error=""
        if not fixture:
            try:self._hidden=self.store.load()
            except (OSError,ValueError,TypeError,RecursionError):
                self._visibility_ok=False
                self._error="Список прихованих програм пошкоджений; зміни заблоковано"
        self._visible=False
        self._closed=False
        self._selected=""
        self._plan=None
        self._pending_pin=""
        self._sizes={}
        self._pins=[]
        self._pin_targets={}
        self._replacement={}
        self._job=None
        self._cancel=Event()
        self._worker=ThreadPoolExecutor(max_workers=1,thread_name_prefix="app-storage")
        self._done.connect(self._finish,Qt.ConnectionType.QueuedConnection)
        self.syncDock(config)

    def syncDock(self,config):
        pins=[a["app_id"] for a in config["dock"]["apps"]]
        self._pins=pins
        self._pin_targets={i:i for i in pins}
        self._replacement={}
        for external,builtin,flag in (("pcmanfm-qt","sklo-files","files_in_dock"),
                                     ("qterminal","sklo-terminal","terminal_in_dock")):
            if config.get(flag) and external in pins and builtin not in pins:
                self._replacement[external]=builtin
                self._pin_targets.pop(external,None)
                self._pin_targets[builtin]=external
        if self._pending_pin:
            ident,was=self._pending_pin
            if (ident in self._pins)==was:self._error="Не вдалося змінити Dock"
            self._pending_pin=""
        self.changed.emit()

    @Property("QVariantList",notify=hiddenChanged)
    def hidden(self):return self._hidden

    def _row(self,raw):
        ident=raw["app_id"]
        cached=self._sizes.get(ident)
        data,cache=(cached[1],cached[2]) if cached else (None,None)
        return dict(raw,hidden=ident in self._hidden,pinned=ident in self._pin_targets,
                    storedPin=ident in self._pins,pinTarget=self._pin_targets.get(ident,ident),
                    canPin=(ident in self._pin_targets or ident in self._pins or len(self._pins)<5),
                    dataBytes=str(data) if data is not None else "",
                    cacheBytes=str(cache) if cache is not None else "",
                    scanned=bool(cached),visibilityAllowed=self._visibility_ok and not raw["builtin"])

    @Property("QVariantList",notify=changed)
    def rows(self):return [self._row(raw) for raw in self._catalog]

    @Property("QVariantMap",notify=changed)
    def selected(self):
        return self._row(self._by_id[self._selected]) if self._selected in self._by_id else {}

    @Property(bool,notify=changed)
    def busy(self):return self._job is not None or bool(self._pending_pin)

    @Property(bool,notify=changed)
    def destructiveBusy(self):return self._job is not None and self._job[1]=="apply"

    @Property(str,notify=changed)
    def error(self):return self._error

    @Property("QVariantMap",notify=changed)
    def confirmation(self):
        if self._plan is None:return {}
        ident,kind,plan=self._plan
        return dict(kind=kind,count=len(plan),name=self._by_id[ident]["name"])

    @Slot(str,result=bool)
    def contains(self,ident):return ident in self._by_id

    @Slot(bool)
    def visible(self,value):
        self._visible=value
        if not value:
            self._plan=None
            self._selected=""
            if self._job and self._job[1] in ("scan","plan"):self._cancel.set()
            self.changed.emit()
        elif not self.busy:self.refresh(False)

    @Slot(str)
    def select(self,ident):
        if not self._visible or self.destructiveBusy or (ident and ident not in self._by_id):return
        self._selected=ident
        self._plan=None
        if self._visibility_ok:self._error=""
        self.changed.emit()

    def _submit(self,kind,fn):
        if self._closed or self.busy or self.fixture:return False
        self._cancel=Event()
        self._job=(self._worker.submit(fn,self._cancel.is_set),kind)
        self._job[0].add_done_callback(self._done.emit)
        self.changed.emit()
        return True

    @Slot(bool)
    def refresh(self,force=False):
        if not self._visible or self.busy or self.fixture:return
        now=time.monotonic()
        ids=[i for i in self._by_id if force or i not in self._sizes or now-self._sizes[i][0]>60]
        if not ids:return
        def scan(cancel):
            result={}
            end=time.monotonic()+8
            for ident in ids:
                if cancel() or time.monotonic()>=end:break
                data=self.storage.size(ident,"data",min(.6,max(0,end-time.monotonic())),cancel)
                cache=self.storage.size(ident,"cache",min(.6,max(0,end-time.monotonic())),cancel)
                result[ident]=(time.monotonic(),data,cache)
            return result
        self._submit("scan",scan)

    @Slot()
    def togglePin(self):
        if not self._visible or self.busy or self.fixture or self._plan is not None:return
        row=self.selected
        if not row or not row["canPin"]:return
        self.requestPin(row["pinTarget"])

    @Slot(str)
    def requestPin(self,ident):
        if self.fixture or self._closed or self._pending_pin or ident not in self._by_id:return
        if ident not in self._pins and len(self._pins)>=5:return
        self._pending_pin=(ident,ident in self._pins)
        self._error=""
        self.changed.emit()
        self.pinRequested.emit(ident)

    @Slot()
    def pinFailed(self):
        self._pending_pin=""
        self._error="Не вдалося змінити Dock"
        self.changed.emit()

    @Slot()
    def toggleHidden(self):
        if not self._visible or self.busy or self.fixture or self._plan is not None:return
        row=self.selected
        if not row or not row["visibilityAllowed"]:return
        ident=row["app_id"]
        hidden=sorted(set(self._hidden)^{ident})
        def save(cancel):
            self.store.save(hidden)
            return self.store.load()
        self._error=""
        self._submit("hide",save)

    @Slot(str)
    def prepare(self,kind):
        if not self._visible or self.busy or self.fixture:return
        row=self.selected
        if not row or kind not in ("data","cache") or not row["canData" if kind=="data" else "canCache"]:return
        ident=row["app_id"]
        self._error=""
        self._plan=None
        self._submit("plan",lambda cancel:(ident,kind,self.storage.plan(ident,kind,cancel)))

    @Slot()
    def cancel(self):
        self._plan=None
        self.changed.emit()

    @Slot()
    def confirm(self):
        if not self._visible or self.busy or self.fixture or self._plan is None:return
        ident,kind,plan=self._plan
        if ident!=self._selected or not plan:return
        if self.programs is None or not self.programs.begin_storage(ident):
            self._error="Закрийте програму та дочекайтеся завершення запису"
            self._plan=None
            self.changed.emit()
            return
        self._plan=None
        self._error=""
        if not self._submit("apply",lambda cancel:self.storage.apply(ident,kind,plan,cancel)):
            self.programs.end_storage()

    @Slot(object)
    def _finish(self,future):
        if self._closed or self._job is None or self._job[0] is not future:return
        _,kind=self._job
        self._job=None
        try:
            result=future.result()
            if kind=="scan":self._sizes.update(result)
            elif kind=="hide":
                self._hidden=result
                self.hiddenChanged.emit()
            elif kind=="plan":
                if self._visible and result[0]==self._selected:
                    if result[2]:self._plan=result
                    else:self._error="Немає даних для цієї дії"
            elif kind=="apply":
                self._error=f"Виконано: {result} файл(ів)"
                self._sizes.clear()
        except (OSError,ValueError,TypeError,RecursionError) as exc:
            if kind=="apply":
                self._sizes.clear()
                self._error=str(exc) if isinstance(exc,FilesError) else "Операцію зупинено. Частина файлів могла перейти в кошик; оновіть список."
            else:
                self._error="Не вдалося виконати дію; перевірте шлях і права"
                if kind=="hide":
                    # Rename may already have succeeded; never retry blindly.
                    self._visibility_ok=False
        finally:
            if kind=="apply" and self.programs is not None:self.programs.end_storage()
        self.changed.emit()

    @Slot()
    def stop(self):
        if self._closed:return
        self._closed=True
        self._cancel.set()
        self._worker.shutdown(wait=True,cancel_futures=True)
        if self.programs is not None:self.programs.end_storage()
