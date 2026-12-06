#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Single-use location setup application. Qt UI never performs blocking I/O."""
import argparse
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
import os
import sys

sys.dont_write_bytecode=True
os.environ["QML_DISABLE_DISK_CACHE"]="1"
os.environ["QT_QUICK_BACKEND"]="software"

from PySide6.QtCore import QObject, Property, Signal, Slot, QTimer, QUrl, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from backend import Cache, cli, locate
from mercator import world, geographic, tiles, accuracy, LIMIT
from queueing import RequestQueue
from tilemodel import TileImages, TileModel

HERE=Path(__file__).resolve().parent


class Controller(QObject):
    changed=Signal()

    def __init__(self, cache=None, offline=False, service=cli, locator=locate,
                 fetcher=None):
        super().__init__()
        self.cache=cache if cache is not None else Cache()
        self.offline=offline
        self.service=service
        self.locator=locator
        self.fetcher=fetcher
        self.lat,self.lon,self.z=48.0,20.0,5
        self.width,self.height=768,1024
        # Only this setup application requests map tiles, never other
        # consumers of stored location. --offline disables all requests.
        self.tile_error=False
        self.saved=False
        self.selected=False
        self.busy=False
        self.loading=False
        self.confirm=False
        self.status="Натисніть «Визначити»"
        self.model=TileModel()
        self.images=TileImages()
        self.sources={}
        self.queue=RequestQueue()
        self.local=ThreadPoolExecutor(max_workers=1)
        self.operation=None
        self.future=None
        self.closed=False
        self.timer=QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.collect)
        self.debounce=QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(180)
        self.debounce.timeout.connect(self.reload)
        self.local_call("show")

    @Property("QVariantMap",notify=changed)
    def state(self):
        return dict(lat=f"{self.lat:.5f}",lon=f"{self.lon:.5f}",zoom=self.z,
                    busy=self.busy,loading=self.loading,confirm=self.confirm,
                    saved=self.saved,selected=self.selected,status=self.status,
                    tileError=self.tile_error)

    def notify_changed(self):
        self.changed.emit()

    @Slot(float,float)
    def resizeMap(self,w,h):
        if not (0<w<=4096 and 0<h<=4096):
            return
        self.width,self.height=w,h
        self.refresh()

    @Property(QObject,constant=True)
    def tileModel(self):
        return self.model

    def layout(self):
        self.model.update([dict(x=t["x"],y=t["y"],key=t["key"],
                               source=self.sources.get(t["key"],""))
                           for t in tiles(self.lat,self.lon,self.z,self.width,self.height)])

    def wake(self):
        if not self.closed and not self.timer.isActive() and (self.future is not None or self.queue.pending or self.queue.active):
            self.timer.start()

    def refresh(self):
        keys={t["key"] for t in tiles(self.lat,self.lon,self.z,self.width,self.height)}
        previous={row["key"] for row in self.model.rows}
        self.sources={k:v for k,v in self.sources.items() if k in keys}
        self.images.retain(keys)
        self.cache.keep=keys
        if keys!=previous:
            self.queue.replace([])
        self.layout()
        self.loading=bool(self.queue.pending or self.queue.active)
        if keys!=previous:
            self.tile_error=False
            self.debounce.start()
        self.wake()
        self.notify_changed()

    def reload(self):
        if self.busy or self.closed:
            return
        jobs=[]
        for tile in tiles(self.lat,self.lon,self.z,self.width,self.height):
            key=tile["key"]
            def load(key=key):
                if self.closed:
                    return None
                if self.fetcher is None:
                    path=self.cache.tile(key,not self.offline)
                else:
                    path=self.cache.tile(key,not self.offline,self.fetcher)
                if path is None or self.closed:
                    return None
                # Filesystem and encoded bytes stay in a worker. Qt stays in GUI.
                return path.read_bytes()
            jobs.append((key,load))
        self.queue.replace(jobs)
        self.loading=bool(jobs)
        self.wake()
        self.notify_changed()

    @Slot(float,float)
    def pan(self,dx,dy):
        if self.busy or self.confirm or not self.selected:
            return
        x,y=world(self.lat,self.lon,self.z)
        self.lat,self.lon=geographic(x-dx,y-dy,self.z)
        self.refresh()

    @Slot(int)
    def zoomBy(self,delta):
        if self.busy or self.confirm or not self.selected:
            return
        z=max(10,min(18,self.z+delta))
        if z!=self.z:
            self.z=z
            self.refresh()

    @Slot()
    def determine(self):
        if self.busy or self.confirm:
            return
        if self.offline:
            self.status="Мережу вимкнено"
            self.notify_changed()
            return
        self.debounce.stop()
        self.queue.replace([])
        self.loading=False
        self.busy=True
        self.status="Визначення району за IP…"
        self.queue.priority("geo",self.locator)
        self.wake()
        self.notify_changed()

    def local_call(self,op,values=()):
        if self.future is not None:
            return
        self.operation=op
        self.busy=True
        def operation():
            if op=="show":
                self.cache.prune()
            if self.closed:
                return False,"ERR location"
            return self.service(op,values)
        self.future=self.local.submit(operation)
        self.wake()
        self.notify_changed()

    @Slot()
    def save(self):
        if self.busy or self.confirm or not self.selected:
            return
        self.status="Збереження місця…"
        self.local_call("set",(self.lat,self.lon,accuracy(self.lat,self.z)))

    @Slot()
    def askClear(self):
        if not self.busy and self.saved:
            self.confirm=True
            self.notify_changed()

    @Slot(bool)
    def clearChoice(self,yes):
        if not self.confirm:
            return
        self.confirm=False
        if yes:
            self.status="Видалення місця…"
            self.local_call("clear")
        self.notify_changed()

    def collect(self):
        if self.closed:
            return
        dirty=False
        if self.future is not None and self.future.done():
            try:
                ok,value=self.future.result()
            except Exception:
                ok,value=False,"Помилка служби місця"
            op=self.operation
            self.future=None
            self.busy=False
            if op=="show":
                if ok:
                    self.lat,self.lon=value
                    self.lat=max(-LIMIT,min(LIMIT,self.lat))
                    self.z=13
                    self.saved=self.selected=True
                    self.status="Збережене приблизне місце. Уточніть мітку за потреби."
                else:
                    self.status="Натисніть «Визначити»" if value=="ERR location" else str(value)
                self.refresh()
                self.debounce.start()
            elif op=="set":
                self.saved=self.saved or ok
                self.status="Місце збережено (для програм — приблизно, ~1 км)" if ok else str(value)
            elif op=="clear":
                if ok:
                    self.saved=self.selected=False
                    self.lat,self.lon,self.z=48.0,20.0,5
                    self.sources={}
                    self.refresh()
                self.status="Місце забуто" if ok else str(value)
            dirty=True
        for key,value,error in self.queue.collect():
            if key=="geo":
                self.busy=False
                if error:
                    self.status="Не вдалося визначити район: помилка мережі або відповіді"
                else:
                    lat,lon,acc=value
                    self.lat=max(-LIMIT,min(LIMIT,lat))
                    self.lon=lon
                    self.z=13
                    self.selected=True
                    self.status="Перемістіть мапу під міткою та натисніть «Зберегти»"
                    if acc is not None:
                        self.status=f"Район за IP (≈ {acc:g} км). Уточніть мітку."
                    self.refresh()
                dirty=True
            elif key in {t["key"] for t in tiles(self.lat,self.lon,self.z,self.width,self.height)}:
                if value is not None and not error:
                    source=self.images.publish(key,value)
                    if source:
                        self.sources[key]=source
                    else:
                        self.tile_error=True
                else:
                    self.tile_error=True
                dirty=True
        pending=bool(self.queue.pending or self.queue.active)
        if self.loading and not pending:
            self.loading=False
            dirty=True
        if not pending and self.future is None:
            self.timer.stop()
        if dirty:
            self.layout()
            self.notify_changed()

    @Slot()
    def close(self):
        if self.closed:
            return
        self.closed=True
        self.timer.stop()
        self.debounce.stop()
        self.cache.close()
        self.queue.close()
        self.local.shutdown(wait=False,cancel_futures=True)
        futures=list(self.queue.active)
        if self.future is not None:
            futures.append(self.future)
        # Built-in HTTP and CLI calls have 10 s deadlines. Keep QApplication
        # alive until they finish, with a bound even for injected/stuck services.
        wait(futures,timeout=11)
        if all(f.done() for f in futures):
            self.queue.executor.shutdown(wait=True,cancel_futures=True)
            self.local.shutdown(wait=True,cancel_futures=True)


def main():
    parser=argparse.ArgumentParser(description="SKLO Pad OS — Місцезнаходження")
    parser.add_argument("--offline",action="store_true",help="не виконувати мережеві запити")
    args=parser.parse_args()
    app=QGuiApplication(sys.argv[:1])
    app.setDesktopFileName("sklo-location")
    controller=Controller(offline=args.offline)
    view=QQuickView()
    view.setResizeMode(QQuickView.SizeRootObjectToView)
    view.setFlags(Qt.FramelessWindowHint)
    view.setTitle("Місцезнаходження")
    view.engine().addImageProvider("tiles",controller.images)
    view.engine().quit.connect(app.quit)
    view.setInitialProperties({"controller":controller})
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    if view.status()!=QQuickView.Ready:
        controller.close()
        return 1
    app.aboutToQuit.connect(controller.close)
    view.showFullScreen()
    return app.exec()


if __name__=="__main__":
    sys.exit(main())
