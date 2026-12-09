# SPDX-License-Identifier: GPL-2.0-or-later
"""Independent file, BlueZ and NetworkManager readers. No blocking I/O in GUI."""
import os
from pathlib import Path
from audio_backend import read_state, STATE
from PySide6.QtCore import QObject,QThread,QTimer,QFileSystemWatcher,Signal,Slot,Qt
from desktop_state import volume_level,power_event,IconPreferences,GesturePreferences,bluetooth_state
from dbus_adapter import GioAdapter,BusError,BusTimeout,BLUEZ,NM
from polling import SourcePoller
from status_details import connected_devices, read_wifi_band, WifiBandEvidence, WIFI_BAND_PROPERTIES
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
        sample=dict(volume=audio["volume"] if audio is not None else volume_level(self.root),event=power_event(self.root))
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
    result=Signal(dict)
    refreshRequested=Signal()
    def __init__(self,bus):
        super().__init__()
        self.bus=bus
        self.refreshRequested.connect(self.schedule,Qt.ConnectionType.QueuedConnection)
        self.timer=self.retry=None
    @Slot()
    def start(self):
        self.timer=QTimer(self);self.timer.setSingleShot(True);self.timer.setInterval(80);self.timer.timeout.connect(self.read)
        self.retry = QTimer(self)
        self.retry.setInterval(30000)
        self.retry.timeout.connect(self.watch)
        self.retry.start()
        self.read()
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
            self.result.emit(self.bus.managed(BLUEZ))
        except BusError:
            self.result.emit({})


class WifiBandReader(QObject):
    result = Signal(str)
    refreshRequested = Signal()

    def __init__(self, bus):
        super().__init__()
        self.bus = bus
        self.evidence = WifiBandEvidence()
        self.debounce = self.retry = None
        self.refreshRequested.connect(self.schedule, Qt.ConnectionType.QueuedConnection)

    @Slot()
    def start(self):
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(500)
        self.debounce.timeout.connect(self.read)
        self.retry = QTimer(self)
        self.retry.setInterval(120000)
        self.retry.timeout.connect(self.watch)
        self.retry.start()
        # A successfully installed subscription delivers the initial snapshot request.
        self.watch()

    @Slot()
    def watch(self):
        if not QThread.currentThread().isInterruptionRequested():
            self.bus.watch(self._changed)

    def _changed(self, service):
        if service == NM:
            self.refreshRequested.emit()

    @Slot()
    def schedule(self):
        if self.debounce is not None and not self.debounce.isActive():
            self.debounce.start()

    @Slot()
    def read(self):
        if QThread.currentThread().isInterruptionRequested():
            return
        try:
            self.bus.begin(3)
            value = read_wifi_band(self.bus, evidence=self.evidence)
        except BusTimeout:
            return
        except (BusError, OSError, TypeError, ValueError, IndexError, KeyError):
            value = ""
            self.evidence = WifiBandEvidence()
        paths = (path for path in (self.evidence.active_ap, self.evidence.matching_ap) if path is not None)
        self.bus.watch_access_points(paths)
        self.result.emit(value)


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
        self.wifi_bus = wifi_bus if wifi_bus is not None else (
            GioAdapter(services=(NM,), watched_properties=WIFI_BAND_PROPERTIES,
                       watch_nm_settings=False, access_point_paths=()) if bus is None else None)
        self.files=FileReader(root,preferences or IconPreferences(),gesture_preferences or GesturePreferences())
        self.bt=BluetoothReader(self.bus)
        self.fileThread=QThread(self);self.btThread=QThread(self)
        self.files.moveToThread(self.fileThread);self.bt.moveToThread(self.btThread)
        self.fileThread.started.connect(self.files.start)
        self.btThread.started.connect(self.bt.start)
        self.files.sample.connect(self._sample,Qt.ConnectionType.QueuedConnection)
        self._rfkill=None
        sources = Sources(root)
        self.rfkill=SourcePoller({"rfkill": sources.bluetooth, "screen_on": sources.screen_on}, self)
        self.rfkill.result.connect(self._rfkill_read)
        self.rfkill_timer=QTimer(self)
        self.rfkill_timer.setInterval(30000)
        self.rfkill_timer.timeout.connect(self._check_screen)
        self.files.saved.connect(self.saved,Qt.ConnectionType.QueuedConnection)
        self.files.gesturesSaved.connect(self.gesturesSaved,Qt.ConnectionType.QueuedConnection)
        self.saveGesturesRequested.connect(self.files.saveGestures,Qt.ConnectionType.QueuedConnection)
        self.bt.result.connect(self._bluetooth_read,Qt.ConnectionType.QueuedConnection)
        self.saveRequested.connect(self.files.save,Qt.ConnectionType.QueuedConnection)
        self.fileThread.finished.connect(self.files.deleteLater)
        self.btThread.finished.connect(self.bt.deleteLater)
        self.wifiThread = None
        if self.wifi_bus is not None:
            self.wifiThread = QThread(self)
            self.wifi = WifiBandReader(self.wifi_bus)
            self.wifi.moveToThread(self.wifiThread)
            self.wifiThread.started.connect(self.wifi.start)
            self.wifiThread.finished.connect(self.wifi.deleteLater)
            self.wifi.result.connect(self.wifiBand, Qt.ConnectionType.QueuedConnection)
        self.stopped=False
    @Slot(dict)
    def _sample(self,values):
        if not self.stopped:self.sample.emit(values)

    @Slot()
    def _check_screen(self):
        self.rfkill.request(("screen_on",))

    @Slot(str, object)
    def _rfkill_read(self, name, value):
        if name == "screen_on":
            if value:
                self.rfkill.request(("rfkill",))
        elif value != self._rfkill:
            self._rfkill = value
            self.bt.refreshRequested.emit()

    @Slot(dict)
    def _bluetooth_read(self, objects):
        if self.stopped:
            return
        # A BlueZ change may also reflect a hardware radio toggle.
        self.rfkill.request(("rfkill",))
        if self._rfkill is not None or not objects:
            state = bluetooth_state(self._rfkill or "unknown", objects)
            self.bluetooth.emit(state)
            self.bluetoothDetails.emit(dict(bluetooth=state, **connected_devices(objects, state)))

    def start(self):
        self.fileThread.start();self.btThread.start()
        self.rfkill_timer.start()
        self.rfkill.request(("rfkill",))
        if self.wifiThread is not None:
            self.wifiThread.start()

    def refreshBluetooth(self):
        if not self.stopped:
            self.rfkill.request(("rfkill",))
            self.bt.refreshRequested.emit()

    @Slot()
    def stop(self):
        if self.stopped:return
        self.stopped=True
        self.rfkill_timer.stop()
        self.rfkill.stop()
        threads = [self.fileThread, self.btThread]
        if self.wifiThread is not None:
            threads.append(self.wifiThread)
        for thread in threads:
            thread.requestInterruption();thread.quit()
        self.bus.stop()
        if self.wifi_bus is not None:self.wifi_bus.stop()
        for thread in threads:
            thread.wait()
