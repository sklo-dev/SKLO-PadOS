# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent file/event and BlueZ readers. No blocking I/O in QML/GUI."""
from pathlib import Path
from PySide6.QtCore import QObject,QThread,QTimer,QFileSystemWatcher,Signal,Slot,Qt
from desktop_state import volume_level,power_event,IconPreferences,bluetooth_state
from dbus_adapter import GioAdapter,BusError,BLUEZ
from sources import Sources


class FileReader(QObject):
    sample=Signal(dict)
    saved=Signal(dict,str)
    def __init__(self,root,preferences):
        super().__init__()
        self.root=Path(root)
        self.preferences=preferences
        self.watcher=self.timer=self.debounce=None
        self.stopped=False
        self.sources=Sources(root)
    @Slot()
    def start(self):
        self.watcher=QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.schedule)
        self.watcher.fileChanged.connect(self.schedule)
        self.debounce=QTimer(self);self.debounce.setSingleShot(True);self.debounce.setInterval(30)
        self.debounce.timeout.connect(self.read)
        self.timer=QTimer(self);self.timer.setInterval(2000);self.timer.timeout.connect(self.read)
        self.timer.start()
        self.read()
        self.saved.emit(self.preferences.load(),"")
    @Slot()
    def schedule(self):
        if not self.stopped and not self.debounce.isActive():self.debounce.start()
    @Slot()
    def read(self):
        if self.stopped:return
        paths=[self.root/"var/lib/sklo/volume",self.root/"run/sklo-powerkey/power-menu"]
        # Watch existing parents too, so newly created/replaced files reattach.
        candidates=set()
        for p in paths:
            for candidate in (p,p.parent,p.parent.parent):
                if candidate.exists():candidates.add(str(candidate))
        existing=set(self.watcher.files()+self.watcher.directories())
        if existing-candidates:self.watcher.removePaths(sorted(existing-candidates))
        if candidates-existing:self.watcher.addPaths(sorted(candidates-existing))
        self.sample.emit(dict(volume=volume_level(self.root),event=power_event(self.root),rfkill=self.sources.bluetooth()))
    @Slot(dict)
    def save(self,obj):
        error=""
        try:self.preferences.save(obj)
        except (OSError,ValueError):error="Не вдалося зберегти смугу стану"
        self.saved.emit(self.preferences.load(),error)
    @Slot()
    def stop(self):
        self.stopped=True
        if self.timer:self.timer.stop()
        if self.debounce:self.debounce.stop()


class BluetoothReader(QObject):
    result=Signal(str)
    refreshRequested=Signal()
    def __init__(self,root,bus):
        super().__init__()
        self.sources=Sources(root);self.bus=bus
        self.refreshRequested.connect(self.schedule,Qt.ConnectionType.QueuedConnection)
        self.timer=None
    @Slot()
    def start(self):
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(80);self.timer.timeout.connect(self.read)
        self.bus.watch(lambda service:self.refreshRequested.emit() if service==BLUEZ else None)
        self.read()
    @Slot()
    def schedule(self):
        if self.timer is not None and not self.timer.isActive():self.timer.start()
    @Slot()
    def read(self):
        if QThread.currentThread().isInterruptionRequested():return
        try:
            self.bus.begin(4)
            self.result.emit(bluetooth_state(self.sources.bluetooth(),self.bus.managed(BLUEZ)))
        except BusError:
            self.result.emit("absent")


class DesktopRuntime(QObject):
    sample=Signal(dict)
    saved=Signal(dict,str)
    bluetooth=Signal(str)
    saveRequested=Signal(dict)
    def __init__(self,parent=None,*,root=Path("/"),preferences=None,bus=None):
        super().__init__(parent)
        self.bus=bus or GioAdapter()
        self.files=FileReader(root,preferences or IconPreferences())
        self.bt=BluetoothReader(root,self.bus)
        self.fileThread=QThread(self);self.btThread=QThread(self)
        self.files.moveToThread(self.fileThread);self.bt.moveToThread(self.btThread)
        self.fileThread.started.connect(self.files.start)
        self.btThread.started.connect(self.bt.start)
        self.files.sample.connect(self._sample,Qt.ConnectionType.QueuedConnection)
        self._rfkill=None
        self.files.saved.connect(self.saved,Qt.ConnectionType.QueuedConnection)
        self.bt.result.connect(self.bluetooth,Qt.ConnectionType.QueuedConnection)
        self.saveRequested.connect(self.files.save,Qt.ConnectionType.QueuedConnection)
        self.fileThread.finished.connect(self.files.deleteLater)
        self.btThread.finished.connect(self.bt.deleteLater)
        self.stopped=False
    @Slot(dict)
    def _sample(self,values):
        if self.stopped:return
        if values["rfkill"]!=self._rfkill:
            self._rfkill=values["rfkill"];self.refreshBluetooth()
        self.sample.emit(values)
    def start(self):
        self.fileThread.start();self.btThread.start()
    def refreshBluetooth(self):
        if not self.stopped:self.bt.refreshRequested.emit()
    @Slot()
    def stop(self):
        if self.stopped:return
        self.stopped=True
        self.bus.stop()
        for thread in (self.fileThread,self.btThread):
            thread.requestInterruption();thread.quit()
        for thread in (self.fileThread,self.btThread):thread.wait()
