# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent file/event and BlueZ readers. No blocking I/O in QML/GUI."""
import os
from pathlib import Path
from audio_backend import read_state, STATE
from PySide6.QtCore import QObject,QThread,QTimer,QFileSystemWatcher,Signal,Slot,Qt
from desktop_state import volume_level,power_event,IconPreferences,GesturePreferences,bluetooth_state
from dbus_adapter import GioAdapter,BusError,BLUEZ
from status_details import connected_devices, read_wifi_band
from sources import Sources


class FileReader(QObject):
    sample=Signal(dict)
    saved=Signal(dict,str)
    gesturesSaved=Signal(dict,str)
    def __init__(self,root,preferences,gesture_preferences):
        super().__init__()
        self.root=Path(root)
        self.audio_enabled=os.environ.get('SKLO_AUDIO_PIPEWIRE') == '1'
        self.audio_runtime=self.root/'run/sklo-shell'
        self.preferences=preferences
        self.gesture_preferences=gesture_preferences
        self.watcher=self.timer=self.debounce=None
        self.sources=Sources(root)
    @Slot()
    def start(self):
        try:
            self.gesture_preferences.ensure_directory()
        except (OSError, ValueError):
            # The normal read and save paths handle unavailable preferences.
            pass
        self.watcher=QFileSystemWatcher(self)
        self.watcher.directoryChanged.connect(self.schedule)
        self.watcher.fileChanged.connect(self.schedule)
        self.debounce=QTimer(self);self.debounce.setSingleShot(True);self.debounce.setInterval(30)
        self.debounce.timeout.connect(self.read)
        self.timer=QTimer(self);self.timer.setInterval(2000);self.timer.timeout.connect(self.read)
        self.timer.start()
        self.read()
        self.saved.emit(self.preferences.load(),"")
        self.gesturesSaved.emit(self.gesture_preferences.load(),"")
    @Slot()
    def schedule(self):
        if not self.debounce.isActive():
            self.debounce.start()
    @Slot()
    def read(self):
        if QThread.currentThread().isInterruptionRequested():return
        paths=[self.audio_runtime/STATE if self.audio_enabled else self.root/"var/lib/sklo/volume",self.root/"run/sklo-powerkey/power-menu"]
        # Watch the file and its own directory for in-place writes and replacements.
        # The fallback timer discovers missing directories.
        candidates = {str(candidate) for path in paths
                      for candidate in (path, path.parent) if candidate.exists()}
        existing=set(self.watcher.files()+self.watcher.directories())
        if existing-candidates:self.watcher.removePaths(sorted(existing-candidates))
        if candidates-existing:self.watcher.addPaths(sorted(candidates-existing))
        audio=read_state(self.audio_runtime) if self.audio_enabled else None
        sample=dict(volume=audio["volume"] if audio is not None else volume_level(self.root),event=power_event(self.root),rfkill=self.sources.bluetooth())
        if audio is not None:sample["audio"]=audio
        self.sample.emit(sample)
    @Slot(dict)
    def save(self,obj):
        if QThread.currentThread().isInterruptionRequested():return
        error=""
        try:self.preferences.save(obj)
        except (OSError,ValueError):error="Не вдалося зберегти смугу стану"
        self.saved.emit(self.preferences.load(),error)

    @Slot(dict)
    def saveGestures(self,obj):
        if QThread.currentThread().isInterruptionRequested():return
        error=""
        try:self.gesture_preferences.save(obj)
        except (OSError,ValueError):error="Не вдалося зберегти жести"
        self.gesturesSaved.emit(self.gesture_preferences.load(),error)


class BluetoothReader(QObject):
    result=Signal(str)
    details=Signal(dict)
    wifiBand=Signal(str)
    refreshRequested=Signal()
    def __init__(self,root,bus,wifi_bus=None):
        super().__init__()
        self.sources=Sources(root);self.bus=bus;self.wifi_bus=wifi_bus
        self.wifi_timer=None
        self.refreshRequested.connect(self.schedule,Qt.ConnectionType.QueuedConnection)
        self.timer=self.retry=None
    @Slot()
    def start(self):
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(80);self.timer.timeout.connect(self.read)
        self.retry = QTimer(self)
        self.retry.setInterval(30000)
        self.retry.timeout.connect(self.read)
        self.retry.start()
        self.read()
        if self.wifi_bus is not None:
            self.wifi_timer=QTimer(self);self.wifi_timer.setInterval(15000)
            self.wifi_timer.timeout.connect(self.readWifi)
            self.wifi_timer.start()
            self.readWifi()
    @Slot()
    def watch(self):
        if not QThread.currentThread().isInterruptionRequested():
            self.bus.watch(self._changed)
    def _changed(self,service):
        if service == BLUEZ:
            self.refreshRequested.emit()
    @Slot()
    def schedule(self):
        if self.timer is not None and not self.timer.isActive():self.timer.start()
    @Slot()
    def read(self):
        if QThread.currentThread().isInterruptionRequested():return
        self.watch()
        try:
            self.bus.begin(4)
            objects=self.bus.managed(BLUEZ)
            state=bluetooth_state(self.sources.bluetooth(),objects)
        except BusError:
            state,objects="absent",{}
        self.result.emit(state)
        self.details.emit(dict(bluetooth=state, **connected_devices(objects,state)))
    @Slot()
    def readWifi(self):
        if self.wifi_bus is None or QThread.currentThread().isInterruptionRequested():return
        try:
            self.wifi_bus.begin(3)
            value=read_wifi_band(self.wifi_bus)
        except (BusError, OSError, TypeError, ValueError, IndexError, KeyError):
            value=""
        self.wifiBand.emit(value)


class DesktopRuntime(QObject):
    sample=Signal(dict)
    saved=Signal(dict,str)
    bluetooth=Signal(str)
    bluetoothDetails=Signal(dict)
    wifiBand=Signal(str)
    saveRequested=Signal(dict)
    gesturesSaved=Signal(dict,str)
    saveGesturesRequested=Signal(dict)
    def __init__(self,parent=None,*,root=Path("/"),preferences=None,gesture_preferences=None,bus=None,wifi_bus=None):
        super().__init__(parent)
        self.bus=bus or GioAdapter(services=(BLUEZ,))
        # Separate deadline/cancellable; no NM signal storm and no active scans.
        self.wifi_bus=wifi_bus if wifi_bus is not None else (GioAdapter(services=()) if bus is None else None)
        self.files=FileReader(root,preferences or IconPreferences(),gesture_preferences or GesturePreferences())
        self.bt=BluetoothReader(root,self.bus,self.wifi_bus)
        self.fileThread=QThread(self);self.btThread=QThread(self)
        self.files.moveToThread(self.fileThread);self.bt.moveToThread(self.btThread)
        self.fileThread.started.connect(self.files.start)
        self.btThread.started.connect(self.bt.start)
        self.files.sample.connect(self._sample,Qt.ConnectionType.QueuedConnection)
        self._rfkill=None
        self.files.saved.connect(self.saved,Qt.ConnectionType.QueuedConnection)
        self.files.gesturesSaved.connect(self.gesturesSaved,Qt.ConnectionType.QueuedConnection)
        self.saveGesturesRequested.connect(self.files.saveGestures,Qt.ConnectionType.QueuedConnection)
        self.bt.result.connect(self.bluetooth,Qt.ConnectionType.QueuedConnection)
        self.bt.details.connect(self.bluetoothDetails,Qt.ConnectionType.QueuedConnection)
        self.bt.wifiBand.connect(self.wifiBand,Qt.ConnectionType.QueuedConnection)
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
        for thread in (self.fileThread,self.btThread):
            thread.requestInterruption();thread.quit()
        self.bus.stop()
        if self.wifi_bus is not None:self.wifi_bus.stop()
        for thread in (self.fileThread,self.btThread):thread.wait()
