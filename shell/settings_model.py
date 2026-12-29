# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-facing settings and power menu. No blocking I/O on the GUI thread."""
import os
import time
from time_client import TimeError
from time_preferences import TimePrefs, DEFAULT as TIME_DEFAULT, search_zones, manual_utc, zone_names
from builtin_programs import ProgramError
from audio_backend import AudioError, SPEAKER, send as send_audio, unavailable
from concurrent.futures import ThreadPoolExecutor,wait
from copy import deepcopy
from datetime import datetime
from zoneinfo import ZoneInfo
from PySide6.QtCore import QObject,Property,Signal,Slot,QTimer,Qt
from rfkill_model import RfkillModel,RadioError
from backlight import Backlight,BacklightError,MINIMUM_PERCENT
from power_model import PowerModel,PowerError,MODES,action_allowed
from dbus_adapter import GioAdapter,BusError,BLUEZ,NM
from bluez_model import BluezModel
from nm_model import NmModel,fallback_network,FALLBACK
from bluez_agent import PairingPrompt
from desktop_state import DEFAULT_ICONS, DEFAULT_GESTURES, PowerMenuState, volume_level

RADIO_PAGES=("root","wifi","bluetooth")
CHARGE_PAGES=("power","battery")
POWER_PAGES=CHARGE_PAGES+("shutdown","advanced")
PAGES=RADIO_PAGES+POWER_PAGES+("calibration","volume","status","gestures","programs","datetime","keyboard","vault","display")
BRIGHTNESS_PAGES=("root","display")
TONE_MODES=("auto","day","night")
RADIO_READ_ERROR="Стан радіомодулів недоступний"
EMPTY={
    "radio":{"airplane":False,"airplaneAvailable":False,"wifi":False,"wifiAvailable":False,
             "wifiHard":False,"bluetooth":False,"bluetoothAvailable":False,"bluetoothHard":False},
    "wifi":{"available":False,"message":FALLBACK,"networks":[],"saved":[],"current":"Невідомо","ip":""},
    "bluetooth":{"available":False,"powered":False,"discovering":False,"devices":[]},
    "power":{"available":False,"mode":"","kernel":"","kernels":[],"volume":-1},
    "time":{"available":False,"ntp":False,"synchronized":False,"timezone":"","timezone_mode":"manual","location_current":False,"utc":0},
    "timePrefs":dict(TIME_DEFAULT),
    "externalKeyboard":"squeekboard", "externalKeyboardActive":"squeekboard",
    "externalKeyboardAvailable":False, "externalKeyboardError":"",
    "toneMode":"auto", "toneAvailable":False, "toneError":"",
    "idle":{}, "sun":{},
}
MODE_ROWS=[{"id":k,"label":v} for k,v in MODES.items()]

def fixture_state():
    result=deepcopy(EMPTY)
    result["radio"].update(airplaneAvailable=True,wifi=True,wifiAvailable=True,
                           bluetooth=True,bluetoothAvailable=True)
    result["wifi"]=dict(available=True,message="",current="Домашня мережа (приклад)",ip="192.0.2.10",
        networks=[dict(id="/fixture/ap1",label="Домашня мережа (приклад)",strength=86,secure=True,security="psk",connected=True,saved=True,savedId="/fixture/saved1",frequency=5180,protection="WPA2",ip="192.0.2.10",gateway="192.0.2.1",dns="192.0.2.53",mac="02:00:00:00:00:01",autoconnect=True),
                  dict(id="/fixture/ap2",label="Гостьова мережа",strength=56,secure=True,security="psk",connected=False,saved=False),
                  dict(id="/fixture/ap3",label="Відкрита мережа",strength=28,secure=False,security="open",connected=False,saved=False)],
        saved=[dict(id="/fixture/saved1",uuid="11111111-1111-4111-8111-111111111111",label="Домашня мережа (приклад)",apId="/fixture/ap1",connected=True,strength=86,frequency=5180,protection="WPA2",ip="192.0.2.10",gateway="192.0.2.1",dns="192.0.2.53",mac="02:00:00:00:00:01",autoconnect=True)])
    result["bluetooth"]=dict(available=True,powered=True,discovering=False,devices=[
        dict(id="/fixture/device1",label="Навушники",paired=True,connected=True),
        dict(id="/fixture/device2",label="Клавіатура",paired=True,connected=False),
        dict(id="/fixture/device3",label="Динамік",paired=False,connected=False)])
    result["power"]=dict(available=True,mode="default",kernel="6.12.118-sklocp1",volume=11,
                         kernels=[dict(id="cp1",label="SKLO CP1"),dict(id="debian",label="Debian")])
    result["idle"]={"off":120,"sleep":300}
    result["sun"]={"rise":"07:48","set":"16:04","source":"zone"}
    result["time"].update(available=True,ntp=True,synchronized=True,timezone="Europe/Berlin",utc=1796820000)
    return result

class SettingsModel(QObject):
    dataChanged=Signal()
    busyChanged=Signal()
    errorChanged=Signal()
    radioErrorChanged=Signal()
    dialogChanged=Signal()
    _busChanged=Signal(str)
    _menu_done=Signal(object)
    desktopChanged=Signal()
    audioOutputsChanged=Signal()
    menuWorkspaceRequested=Signal(bool)
    saveIconsRequested=Signal(dict)
    saveGesturesRequested=Signal(dict)
    radioChanged=Signal()
    brightnessChanged=Signal()
    toneModeChanged=Signal(str)
    _brightness_done=Signal(object)

    def __init__(self,parent=None,*,fixture=False,radio=None,power=None,bluez=None,nm=None,bus=None,read_volume=volume_level,audio_enabled=None,audio_send=send_audio,time_client=None,time_home=None,
                 external_keyboard_mode="squeekboard",external_keyboard_save=None,external_keyboard_error="",backlight=None,
                 tone_mode="auto",tone_save=None,tone_error="",sun=None):
        super().__init__(parent)
        self.fixture=fixture
        self.backlight=backlight or Backlight()
        self._brightness=80 if fixture else -1
        self._brightness_auto=False
        self._brightness_error=""
        self._brightness_wanted=None
        self._brightness_future=None
        self._brightness_executor=None
        self._brightness_timer=QTimer(self)
        self._brightness_timer.setInterval(1000)
        self._brightness_timer.timeout.connect(self._read_brightness)
        self._brightness_done.connect(self._brightness_finished,Qt.ConnectionType.QueuedConnection)
        self.read_volume=read_volume
        self._audio_enabled = os.environ.get('SKLO_AUDIO_PIPEWIRE') == '1' if audio_enabled is None else audio_enabled
        self._audio_send = audio_send
        self._audio = unavailable()
        self._audio_request_error = ''
        if fixture and self._audio_enabled:
            self._audio = dict(volume=11, muted=False, outputs=[dict(name=SPEAKER,label='Динаміки',kind='speaker')], active=SPEAKER, error='')
        self._volume=11 if fixture else -1
        self._icons=dict(DEFAULT_ICONS)
        self._gestures=dict(DEFAULT_GESTURES)
        self._gestures_pending=not fixture
        self._gesture_error=""
        self._popup=False
        self._popup_start_volume=-1
        self._quick=False
        self._icons_pending=not fixture
        self._menu=PowerMenuState()
        self._menu_running=False
        self._menu_error=""
        self._menu_timeout_error=""
        self._menu_executor=None
        self._menu_future=None
        self._menu_done.connect(self._menu_finished,Qt.ConnectionType.QueuedConnection)
        self._volume_job=False
        self._desktop_error=""
        self._popup_timer=QTimer(self)
        self._popup_timer.setSingleShot(True)
        self._popup_timer.setInterval(1500)
        self._popup_timer.timeout.connect(self._hide_popup)
        self._audio_error_timer = QTimer(self)
        self._audio_error_timer.setSingleShot(True)
        self._audio_error_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._audio_error_timer.setInterval(3000)
        self._audio_error_timer.timeout.connect(self._clear_audio_request_error)
        self._menu_timer=QTimer(self)
        self._menu_timer.setSingleShot(True)
        self._menu_timer.setInterval(20000)
        self._menu_timer.timeout.connect(self.closeMenu)
        self._menu_watchdog=QTimer(self)
        self._menu_watchdog.setSingleShot(True)
        self._menu_watchdog.setTimerType(Qt.TimerType.PreciseTimer)
        self._menu_watchdog.setInterval(30000)
        self._menu_watchdog.timeout.connect(self._menu_timed_out)
        self.radio=radio or RfkillModel()
        self.power=power or PowerModel()
        self._calibration=None
        self.bus=bus or GioAdapter()
        self.bluez=bluez or BluezModel(self.bus)
        self.nm=nm or NmModel(self.bus,lambda:fallback_network(live=True))
        self._data=fixture_state() if fixture else deepcopy(EMPTY)
        self._data.update(externalKeyboard=external_keyboard_mode,
                          externalKeyboardActive=external_keyboard_mode,
                          externalKeyboardAvailable=fixture or external_keyboard_save is not None,
                          externalKeyboardError=external_keyboard_error)
        self._external_keyboard_save=external_keyboard_save
        self._external_keyboard_job=False
        self._data.update(toneMode=tone_mode,toneAvailable=fixture or tone_save is not None,
                          toneError=tone_error)
        self._tone_save=tone_save
        self._sun=sun
        self._tone_job=False
        self.time_client=time_client
        self._applied_timezone=None
        self.time_prefs=TimePrefs(time_home) if time_home is not None else None
        self._time_prefs_error=""
        if self.time_prefs is not None and not fixture:
            try:self._data["timePrefs"]=self.time_prefs.load()
            except (OSError,ValueError,TypeError,RecursionError):self._time_prefs_error="Не вдалося прочитати вигляд годинника"
        self._error=""
        self._radio_error=""
        self._radio_read_failures=0
        self._page=""
        self._generation=0
        self._future=None
        self._job=None
        self._queued_action=None
        self._busy=False
        self._executor=None
        self._closed=False
        self._dialog={}
        self._pair=None
        self._pending_refresh=None
        self._stop_scan=False
        self._last_prompt={}
        self._timer=QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._fallback=QTimer(self)
        self._fallback.setInterval(30000)
        self._fallback.timeout.connect(self.refresh)
        self._radio_retry=QTimer(self)
        self._radio_retry.setSingleShot(True)
        self._radio_retry.setTimerType(Qt.TimerType.PreciseTimer)
        self._radio_retry.setInterval(400)
        self._radio_retry.timeout.connect(self.refresh)
        self._debounce=QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self.refresh)
        self._busChanged.connect(self._on_bus_changed,Qt.ConnectionType.QueuedConnection)
        self._time_timer=QTimer(self)
        self._time_timer.setInterval(30000)
        self._time_timer.timeout.connect(self.refreshTime)

    @Property(QObject, constant=True)
    def calibration(self):return self._calibration

    def attach_calibration(self, model):
        # Called before QML construction; fixtures never touch real sysfs.
        self._calibration = model
        model.changed.connect(self._calibration_changed)

    def _calibration_changed(self):
        if self._page in CHARGE_PAGES:
            status = self._calibration.data["power"]
            self._update_data({"power": {**EMPTY["power"], **status, "available": bool(status)}})

    @Slot(str)
    def calibrationCommand(self, action):
        if self._page == "calibration" and not self.busy and not self._dialog and self._calibration is not None:
            self._calibration.command(action)

    @Property("QVariantMap",notify=dataChanged)
    def data(self):return self._data

    @Slot(str,result="QVariantList")
    def timeZones(self,query):
        return search_zones(query)

    @Slot(result=str)
    def manualTimeText(self):
        state = self._data["time"]
        if state["available"]:
            try:
                return datetime.fromtimestamp(time.time(), ZoneInfo(state["timezone"])).strftime("%Y-%m-%d %H:%M")
            except (ValueError, KeyError, OSError, OverflowError):
                pass
        return ""

    @Slot()
    def refreshTime(self):
        if self._page=="datetime" and not self._closed and not self.busy and self._pending_refresh is None:
            self._pending_refresh="background"
            self._kick()

    def _time_change(self,request):
        if self.time_client is None:
            return {"time":dict(EMPTY["time"])},"Помічник часу недоступний"
        try:
            state,error=self.time_client.change(request)
            return {"time":dict(available=True,**state) if state else dict(EMPTY["time"])},error
        except TimeError as exc:
            return {"time":dict(EMPTY["time"])},str(exc)

    @Slot(bool)
    def setNtp(self,enabled):
        if self._page!="datetime" or self.busy or self._dialog or not self._data["time"]["available"]:return
        if self.fixture:
            self._update_data({"time":dict(self._data["time"],ntp=enabled,synchronized=False)})
        else:self._submit(lambda:self._time_change({"op":"ntp","enabled":enabled}))

    @Slot(str)
    def setTimezone(self,zone):
        if self._page!="datetime" or self.busy or self._dialog or not self._data["time"]["available"]:return
        if len(zone)>128 or zone not in zone_names():return
        if self.fixture:
            self._update_data({"time":dict(self._data["time"],timezone=zone,timezone_mode="manual")})
        else:self._submit(lambda:self._time_change({"op":"set-timezone","zone":zone}))

    @Slot(str)
    def prepareTime(self,value):
        if self._page!="datetime" or self.busy or self._dialog or not self._data["time"]["available"] or self._data["time"]["ntp"]:return
        try: stamp=manual_utc(value,self._data["time"]["timezone"])
        except ProgramError as exc:
            self._set_error(str(exc));return
        except (ValueError,KeyError,OSError,OverflowError):
            self._set_error("Некоректний або неоднозначний місцевий час");return
        self._set_dialog(dict(source="time",kind="confirm",message="Змінити системний час на "+value.replace("T"," ")+"? Будильники буде перераховано.",utc=stamp))

    @Slot(bool,str)
    def setTimeDisplay(self,format24,style):
        if self._page not in ("datetime","display") or self.busy or self._dialog or style not in ("large","compact"):return
        if self._time_prefs_error:
            self._set_error(self._time_prefs_error);return
        value=dict(format24=format24,style=style)
        if self.fixture:
            self._update_data({"timePrefs":value})
        elif self.time_prefs is not None:
            def save():
                try:self.time_prefs.save(value)
                except (OSError,ValueError):return {},"Не вдалося зберегти вигляд годинника"
                return {"timePrefs":value},""
            self._submit(save)

    @Slot(str)
    def setExternalKeyboard(self, mode):
        if (self._closed or self._page != "keyboard" or self.busy or self._dialog
                or mode not in ("sklo", "squeekboard")
                or not self._data["externalKeyboardAvailable"]
                or self._data["externalKeyboard"] == mode):
            return
        if self.fixture:
            self._update_data({"externalKeyboard":mode, "externalKeyboardError":""})
            return
        def save():
            try:
                self._external_keyboard_save(mode)
            except (OSError,ValueError,TypeError,RecursionError):
                return {"externalKeyboardError":"Не вдалося підтвердити запис shell.json. Перевірте права та файл"},""
            return {"externalKeyboard":mode, "externalKeyboardError":""},""
        self._external_keyboard_job=True
        if not self._submit(save):
            self._external_keyboard_job=False

    @Slot(str)
    def setToneMode(self,mode):
        if (self._closed or self._page!="display" or self.busy or self._dialog
                or mode not in TONE_MODES or not self._data["toneAvailable"]
                or self._data["toneMode"]==mode):
            return
        if self.fixture:
            self._apply_tone(mode)
            return
        def save():
            try:
                self._tone_save(mode)
            except (OSError,ValueError,TypeError,RecursionError,ProgramError):
                return {"toneError":"Не вдалося зберегти тему"},""
            return {"toneMode":mode,"toneError":""},""
        self._tone_job=True
        if not self._submit(save):
            self._tone_job=False

    def _apply_tone(self,mode):
        self._update_data({"toneMode":mode,"toneError":""})
        self.toneModeChanged.emit(mode)

    @Property(int,notify=brightnessChanged)
    def brightness(self):return self._brightness
    @Property(bool,notify=brightnessChanged)
    def brightnessAuto(self):return self._brightness_auto
    @Property(str,notify=brightnessChanged)
    def brightnessError(self):return self._brightness_error

    def _set_brightness_state(self,value,auto,error):
        if (value,auto,error)!=(self._brightness,self._brightness_auto,self._brightness_error):
            self._brightness,self._brightness_auto,self._brightness_error=value,auto,error
            self.brightnessChanged.emit()

    def _read_brightness(self):
        if self._closed or self.fixture or self._brightness_future is not None:return
        self._set_brightness_state(self.backlight.read(),self.backlight.auto(),self._brightness_error)

    @Slot(int)
    def setBrightness(self,percent):
        if self._closed or self._brightness<0 or not MINIMUM_PERCENT<=percent<=100:return
        self._set_brightness_state(percent,self._brightness_auto,"")
        if self.fixture:return
        # Під час протягування важить лише останнє значення.
        self._brightness_wanted=percent
        self._write_brightness()

    def _write_brightness(self):
        if self._brightness_future is not None or self._brightness_wanted is None:return
        percent,self._brightness_wanted=self._brightness_wanted,None
        if self._brightness_executor is None:
            self._brightness_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="sklo-brightness")
        self._brightness_future=self._brightness_executor.submit(self.backlight.write,percent)
        self._brightness_future.add_done_callback(self._brightness_done.emit)

    @Slot(object)
    def _brightness_finished(self,future):
        if self._closed:return
        self._brightness_future=None
        try:future.result()
        except BacklightError as exc:
            self._brightness_wanted=None
            self._set_brightness_state(self.backlight.read(),self._brightness_auto,str(exc))
        else:self._write_brightness()

    @Property("QVariantList",constant=True)
    def modes(self):return MODE_ROWS
    @Property(str,notify=errorChanged)
    def error(self):return self._error
    @Property(str,notify=radioErrorChanged)
    def radioError(self):return self._radio_error
    @Property(bool,notify=busyChanged)
    def busy(self):return self._busy
    @Property("QVariantMap",notify=dialogChanged)
    def dialog(self):return self._dialog

    @Property(int,notify=desktopChanged)
    def volume(self):return self._volume
    @Property(bool,constant=True)
    def audioEnabled(self):return self._audio_enabled
    @Property(bool,notify=desktopChanged)
    def muted(self):return self._audio['muted'] if self._audio_enabled else self._volume==0
    @Property('QVariantList',notify=audioOutputsChanged)
    def audioOutputs(self):return self._audio['outputs']
    @Property(str,notify=desktopChanged)
    def audioActive(self):return self._audio['active']
    @Property(str,notify=desktopChanged)
    def audioError(self):return (self._audio_request_error or self._audio['error']) if self._audio_enabled else ''

    def _audio_sample(self,state,external=True):
        external = external and not state.get('ui')
        state = {key: state[key] for key in self._audio}
        old = self._audio
        if old == state:return
        self._audio = state
        self._volume = state['volume']
        if (external and old['volume'] >= 0 and self._volume >= 0 and
                (old['volume'] != self._volume or old['muted'] != state['muted'])):
            self._show_popup(old['volume'])
        if old['outputs'] != state['outputs']:
            self.audioOutputsChanged.emit()
        self.desktopChanged.emit()

    def _audio_request(self,kind,value):
        try:
            self._audio_send(kind,value)
        except AudioError as error:
            self._audio_request_error = str(error)
            self._audio_error_timer.start()
            self.desktopChanged.emit()
        else:
            if self._audio_error_timer.isActive():
                self._audio_error_timer.stop()
                self._clear_audio_request_error()

    def _clear_audio_request_error(self):
        self._audio_request_error = ''
        self.desktopChanged.emit()

    @Slot(bool)
    def setMute(self,enabled):
        if self._closed or not self._audio_enabled or self._volume < 0:return
        if self.fixture:self._audio_sample({**self._audio,'muted':enabled},False)
        else:self._audio_request('mute',enabled)

    @Slot(str)
    def setOutput(self,name):
        if self._closed or not self._audio_enabled or name not in {row['name'] for row in self._audio['outputs']}:return
        if self.fixture:self._audio_sample({**self._audio,'active':name},False)
        else:self._audio_request('output',name)
    @Property("QVariantMap",notify=desktopChanged)
    def icons(self):return self._icons
    @Property("QVariantMap",notify=desktopChanged)
    def gestures(self):return self._gestures
    @Property(bool,notify=desktopChanged)
    def gesturesPending(self):return self._gestures_pending
    @Property(str,notify=desktopChanged)
    def gestureError(self):return self._gesture_error
    @Property(bool,notify=desktopChanged)
    def popup(self):return self._popup
    @Property(int,notify=desktopChanged)
    def popupStartVolume(self):return self._popup_start_volume
    @Property(bool,notify=desktopChanged)
    def iconsPending(self):return self._icons_pending
    @Property(str,notify=desktopChanged)
    def desktopError(self):return self._desktop_error
    @Property(bool,notify=desktopChanged)
    def menuOpen(self):return self._menu.opened
    @Property(int,notify=desktopChanged)
    def menuSelected(self):return self._menu.selected
    @Property(bool,notify=desktopChanged)
    def menuRunning(self):return self._menu_running
    @Property(str,notify=desktopChanged)
    def menuError(self):return self._menu_error

    def _hide_popup(self):
        self._popup=False
        self.desktopChanged.emit()

    def _show_popup(self,old):
        if not self._popup:
            self._popup_start_volume=old
        self._popup=True
        self._popup_timer.start()

    def _volume_sample(self,value,external=True):
        if value==self._volume:return
        old,self._volume=self._volume,value
        if external and not self._volume_job and old>=0 and value>=0:
            self._show_popup(old)
        self.desktopChanged.emit()

    @Slot(dict)
    def desktopSample(self,sample):
        if self._closed:return
        if self._audio_enabled:
            self._audio_sample(sample.get('audio',unavailable()))
        else:
            self._volume_sample(sample['volume'])
        event=sample["event"]
        previous=self._menu.seq
        if self._menu_running:
            if event is not None and event["seq"] > previous:
                self._menu.seq=event["seq"]
                if event["event"] == "open" and self.menuOpen:
                    self.menuWorkspaceRequested.emit(True)
        else:
            was_open = self.menuOpen
            action=self._menu.accept(event)
            if action in ("poweroff","reboot"):
                self.menuAction(action)
                return
            if self._menu.seq!=previous:
                if self._menu.opened:self._menu_timer.start()
                else:self._menu_timer.stop()
                self._menu_error=""
                self._menu_changed(was_open, reopen=event["event"] == "open")

    def _menu_changed(self,was_open,reopen=False):
        if self.menuOpen != was_open or (reopen and self.menuOpen):
            self.menuWorkspaceRequested.emit(self.menuOpen)
        self.desktopChanged.emit()

    @Slot(dict,str)
    def iconsSaved(self,icons,error):
        if self._closed:return
        self._icons=dict(icons);self._icons_pending=False
        self._desktop_error=error
        self.desktopChanged.emit()

    @Slot(str,bool)
    def setIcon(self,key,enabled):
        if self._closed or key not in DEFAULT_ICONS or self._icons_pending:return
        obj={**self._icons,key:enabled}
        if self.fixture:self.iconsSaved(obj,"")
        else:
            self._icons_pending=True
            self.desktopChanged.emit()
            self.saveIconsRequested.emit(obj)

    @Slot(dict,str)
    def gesturesSaved(self,values,error):
        if self._closed:return
        self._gestures=dict(values)
        self._gestures_pending=False
        self._gesture_error=error
        self.desktopChanged.emit()

    @Slot(str,bool)
    def setGesture(self,key,enabled):
        if self._closed or key not in DEFAULT_GESTURES or self._gestures_pending:return
        values={**self._gestures,key:enabled}
        if self.fixture:self.gesturesSaved(values,"")
        else:
            self._gestures_pending=True
            self.desktopChanged.emit()
            self.saveGesturesRequested.emit(values)

    @Slot(int)
    def setVolume(self,level):
        if self._closed or self.busy or type(level) is not int or not 0<=level<=16:return
        if self._audio_enabled:
            if self._volume < 0:return
            if self.fixture:
                self._audio_sample({**self._audio, 'volume': level,
                                    'muted': self.muted if level == 0 else False}, False)
            else:self._audio_request('volume',level)
            return
        if self.fixture:
            self._volume_sample(level,False)
            return
        self._desktop_error=""
        self._volume_job=True
        def run():
            error=""
            try:self.power.set_volume(level)
            except PowerError as exc:error=str(exc)
            return {"desktopVolume":self.read_volume()} ,error
        if not self._submit(run):self._volume_job=False
        self.desktopChanged.emit()

    @Slot()
    def closeMenu(self):
        if not self._menu_running:
            self.closeMenuForHome()

    @Slot()
    def closeMenuForHome(self):
        if not self.menuOpen:return
        self._menu.opened=False
        self._menu_timer.stop()
        self._menu_changed(True)

    @Slot(str)
    def menuAction(self,action):
        if not self.menuOpen or self._menu_running or self._closed:return
        if action=="cancel":
            self.closeMenu();return
        if action not in ("poweroff","reboot"):return
        if self.fixture:
            self.closeMenu()
            return
        self._menu_running=True
        self._menu_error=""
        self._menu_timeout_error=("Вимкнення не відбулося" if action=="poweroff"
                                  else "Перезапуск не відбувся")
        self._menu_timer.stop()
        self.desktopChanged.emit()
        if self._menu_executor is None:
            self._menu_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="sklo-power-menu")
        self._menu_future=self._menu_executor.submit(self.power.execute_confirmed,("power",action))
        self._menu_future.add_done_callback(self._menu_done.emit)

    @Slot(object)
    def _menu_finished(self,future):
        if self._closed:
            return
        self._menu_future=None
        try:
            future.result()
        except PowerError as exc:
            self._menu_failed(str(exc))
        except Exception:
            self._menu_failed("Не вдалося виконати дію")
        else:
            # OK acknowledges the request. Keep the overlay up during shutdown.
            self._menu_watchdog.start()

    @Slot()
    def _menu_timed_out(self):
        self._menu_failed(self._menu_timeout_error)

    def _menu_failed(self,message):
        self._menu_error=message
        self._menu_running=False
        if self.menuOpen:self._menu_timer.start()
        self.desktopChanged.emit()

    @Slot(bool)
    def quickOpen(self,opened):
        if self._closed or self._quick==opened:return
        self._quick=opened
        if not self.fixture:
            if opened:
                self._brightness_error=""
                self._read_brightness()
                self._brightness_timer.start()
            elif self._page!="display":self._brightness_timer.stop()
        if not self.fixture:
            if opened:
                self.bus.watch(self._busChanged.emit)
                self._fallback.start()
                if self._pending_refresh is None:
                    self._pending_refresh="background"
            elif self._page not in RADIO_PAGES:
                self.bus.unwatch()
                self._fallback.stop()
                self._debounce.stop()
                self._pending_refresh=None
            self._kick()

    def _update_data(self,values):
        if any(self._data.get(key)!=value for key,value in values.items()):
            state = values.get("time")
            if (not self.fixture and state and state["available"]
                    and state["timezone"] != self._applied_timezone):
                # Remember the last successful zone across unavailable status reads.
                time.tzset()
                self._applied_timezone=state["timezone"]
            self._data={**self._data,**deepcopy(values)}
            self.dataChanged.emit()

    def _set_error(self,error):
        if self._error!=error:
            self._error=error
            self.errorChanged.emit()

    def _set_dialog(self,dialog):
        if self._dialog!=dialog:
            self._dialog=dialog
            self.dialogChanged.emit()

    def _update_busy(self):
        busy=(self._queued_action is not None or self._pending_refresh=="open"
              or (self._job is not None and self._job[0] in ("open","action")))
        if self._busy!=busy:
            self._busy=busy
            self.busyChanged.emit()

    def _submit(self,fn):
        if self._closed or self.fixture or self.busy:
            return False
        self._queued_action=(fn,self._generation)
        self._set_error("")
        self._kick()
        return True

    def _start(self,fn,kind,generation):
        if self._executor is None:
            self._executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="sklo-settings")
        self._future=self._executor.submit(fn)
        self._job=(kind,generation)
        self._timer.start()

    def _read(self,page):
        result={}
        error=""
        try:result["radio"]=self.radio.snapshot()
        except (OSError,RadioError):
            result["radio"]=None
        try:
            if page=="wifi":
                result["wifi"]=self.nm.refresh()
            elif page=="bluetooth":
                result["bluetooth"]=self.bluez.refresh()
            elif page in POWER_PAGES:
                result["power"]=dict(available=True,**self.power.refresh())
            elif page=="display":
                result["idle"]=self.backlight.timeouts()
                result["sun"]=self._sun.info() if self._sun is not None else {}
            elif page=="datetime":
                result["time"]=dict(available=True,**self.time_client.status()) if self.time_client is not None else dict(EMPTY["time"])
        except TimeError as exc:
            result["time"]=dict(EMPTY["time"])
            error=str(exc)
        except (BusError,PowerError) as exc:
            key="power" if page in POWER_PAGES else page
            result[key]=deepcopy(EMPTY[key])
            error=str(exc)
        return result,error

    @Slot(str)
    def openPage(self,page):
        if page not in PAGES or self._closed:
            return
        was_radio=self._page in RADIO_PAGES
        if self._page=="bluetooth" and page!="bluetooth":
            self._stop_scan=True
        if not (self._volume_job or self._external_keyboard_job or self._tone_job):self._queued_action=None
        self._cancel_pair()
        self._page=page
        calibration_page = self._calibration is not None and page in (*CHARGE_PAGES, "calibration")
        if self._calibration is not None:
            self._calibration_changed()
            self._calibration.visible(calibration_page)
        if page=="datetime" and not self.fixture:self._time_timer.start()
        else:self._time_timer.stop()
        if not self.fixture:
            if page in BRIGHTNESS_PAGES:
                self._brightness_error=""
                self._read_brightness()
            if page=="display":self._brightness_timer.start()
            elif not self._quick:self._brightness_timer.stop()
        self._generation+=1
        self._set_dialog({})
        self.power.pending=None
        self._set_error("")
        if self._desktop_error or self._gesture_error:
            self._desktop_error = self._gesture_error = ""
            self.desktopChanged.emit()
        self._pending_refresh=None if calibration_page or page=="vault" else "open"
        self._debounce.stop()
        if not self.fixture:
            if self._quick or page in RADIO_PAGES:
                self.bus.watch(self._busChanged.emit)
                self._fallback.start()
            elif was_radio:
                self.bus.unwatch()
                self._fallback.stop()
        self._kick()

    @Slot()
    def closePage(self):
        if self._closed:
            return
        was_radio=self._page in RADIO_PAGES
        if self._page=="bluetooth":
            self._stop_scan=True
        self._page=""
        if self._calibration is not None:
            self._calibration.visible(False)
        self._time_timer.stop()
        if not self._quick:self._brightness_timer.stop()
        self._generation+=1
        if not (self._volume_job or self._external_keyboard_job or self._tone_job):self._queued_action=None
        self._pending_refresh="background" if self._quick else None
        if not self._quick:self._fallback.stop()
        self._debounce.stop()
        self._set_dialog({})
        self.power.pending=None
        self._cancel_pair()
        if was_radio and not (self.fixture or self._quick):
            self.bus.unwatch()
        self._kick()

    def _cancel_pair(self):
        if self._pair is not None:
            self._pair.cancel()
            self._pair=None
        self._last_prompt={}

    def _kick(self):
        if self.fixture or self._closed:
            return
        if not (self._quick or self._page in RADIO_PAGES):
            self._radio_retry.stop()
        if self._future is None:
            if self._queued_action is not None:
                fn,generation=self._queued_action
                self._queued_action=None
                self._start(fn,"action",generation)
            elif self._stop_scan:
                self._stop_scan=False
                self._start(self._cleanup,"background",self._generation)
            elif self._pending_refresh is not None:
                kind,self._pending_refresh=self._pending_refresh,None
                page="root" if self._quick and self._page not in RADIO_PAGES and self._page!="datetime" and kind=="background" else self._page
                self._start(lambda:self._read(page),kind,self._generation)
            else:
                self._timer.stop()
                if not (self._page or self._quick) and self._executor is not None:
                    self._executor.shutdown(wait=False)
                    self._executor=None
        self._update_busy()

    @Slot(str)
    def _on_bus_changed(self,service):
        if self._closed:
            return
        if self._quick or self._page=="root" or (self._page,service) in (("wifi",NM),("bluetooth",BLUEZ)):
            if not self._debounce.isActive():
                self._debounce.start()

    @Slot()
    def refresh(self):
        if not self._closed and (self._quick or self._page in RADIO_PAGES) and self._pending_refresh is None:
            if not self.fixture:
                self.bus.watch(self._busChanged.emit)
            self._pending_refresh="background"
            self._kick()

    def _apply_readings(self,values):
        if "radio" not in values:
            self._update_data(values)
            return
        self._radio_retry.stop()
        error=""
        if values["radio"] is None:
            self._radio_read_failures=min(self._radio_read_failures+1,2)
            if self._radio_read_failures==1:
                # Preserve the last snapshot for one failed read only.
                values.pop("radio")
                if self._quick or self._page in RADIO_PAGES:
                    self._radio_retry.start()
            else:
                values["radio"]=EMPTY["radio"]
                error=RADIO_READ_ERROR
        else:
            self._radio_read_failures=0
        self._update_data(values)
        if error!=self._radio_error:
            self._radio_error=error
            self.radioErrorChanged.emit()

    def _tick(self):
        if self._pair is not None:
            prompt=self._pair.snapshot()
            if prompt!=self._last_prompt:
                self._last_prompt=prompt
                if prompt and self._page=="bluetooth":
                    self._set_dialog(dict(prompt,source="pair"))
                elif self._dialog.get("source")=="pair":
                    self._set_dialog({})
        if self._future is None or not self._future.done():
            return
        future,self._future=self._future,None
        (kind,generation),self._job=self._job,None
        try:
            values,error=future.result()
            if self._calibration is not None and self._page in CHARGE_PAGES:
                values.pop("power", None)
            if "desktopVolume" in values:
                self._volume_sample(values.pop("desktopVolume"),False)
            radio_read="radio" in values
            tone=values.get("toneMode")
            self._apply_readings(values)
            if tone is not None:self.toneModeChanged.emit(tone)
            if radio_read and kind=="action":self.radioChanged.emit()
        except (RadioError,PowerError,BusError) as exc:
            error=str(exc)
        except Exception:
            error="Не вдалося виконати дію"
        if kind=="action" and self._external_keyboard_job:
            self._external_keyboard_job=False
        if kind=="action" and self._tone_job:
            self._tone_job=False
        if kind=="action" and self._volume_job:
            self._volume_job=False
            if generation==self._generation:
                self._desktop_error=error
            self.desktopChanged.emit()
        if kind!="background" and generation==self._generation:
            self._set_error(error)
        if kind=="action" and self._pair is not None:
            self._cancel_pair()
            if self._dialog.get("source")=="pair":
                self._set_dialog({})
        self._kick()

    @Slot(str,bool)
    def radioToggle(self,name,enabled):
        if (self._page not in RADIO_PAGES and not self._quick) or self.busy or self._dialog:return
        if name not in ("airplane","wifi","bluetooth"):return
        page=self._page if self._page in RADIO_PAGES else "root"
        def run():
            try:
                if name=="airplane":
                    self.radio.airplane(enabled)
                else:
                    self.radio.set_radio("wlan" if name=="wifi" else "bluetooth",enabled)
            except RadioError as exc:
                values,_=self._read(page)
                return values,str(exc)
            return self._read(page)
        if self.fixture:
            self._update_data({"radio":{**self._data["radio"],name:enabled}})
        else:self._submit(run)

    @Slot(str)
    def charge(self,mode):
        if mode not in MODES or self._page not in CHARGE_PAGES or self._dialog:return
        if self._calibration is not None:
            self._calibration.set_charge_mode(mode)
            return
        if self.fixture:
            self._update_data({"power":{**self._data["power"],"mode":mode}})
            return
        self._submit(lambda:({"power":dict(available=True,**self.power.charge(mode))},""))

    @Slot(str,str)
    def preparePower(self,action,ident):
        if not action_allowed(self._page,action) or self.busy or self._dialog or not self._data["power"]["available"]:return
        try:
            # Only prepare on GUI; no I/O. Use last completed public status.
            self.power.status=self._data["power"] if self._data["power"]["available"] else None
            self._set_dialog(dict(source="power",kind="confirm",page=self._page,action=action,message=self.power.prepare(action,ident)))
        except PowerError as exc:
            self._set_error(str(exc))

    @Slot(str)
    def wifiConnect(self,ident):
        if self._page!="wifi" or self.busy or self._dialog:return
        row=next((v for v in self._data["wifi"]["networks"] if v["id"]==ident),None)
        if row is None or not row.get("connectable",True):return
        saved=row.get("saved",False)
        if row["security"]=="unsupported" and not saved:
            self._set_error("Цей спосіб захисту ще не підтримується")
            return
        if row["secure"] and not saved:
            self._set_dialog(dict(source="wifi",kind="password",message="Пароль мережі «"+row["label"]+"»",id=ident))
        else:self._wifi_connect(ident,"")

    @Slot(str,str)
    def wifiConnectSaved(self,ident,uuid):
        if self._page!="wifi" or self.busy or self._dialog:return
        row=next((v for v in self._data["wifi"]["saved"] if v["id"]==ident),None)
        if row and uuid and row.get("uuid")==uuid and row.get("apId") and not row.get("connected"):
            ap=row["apId"]
            self._submit(lambda:({"wifi":self.nm.connect_saved(ident,uuid,ap)},""))
        else:self._set_error("Збережений профіль Wi-Fi більше не підтверджено")

    def _wifi_connect(self,ident,password):
        self._submit(lambda:({"wifi":self.nm.connect(ident,password)},""))

    @Slot(str,str,bool)
    def wifiAuto(self,ident,uuid,enabled):
        if self._page!="wifi" or self.busy or self._dialog:return
        row=next((v for v in self._data["wifi"]["saved"] if v["id"]==ident),None)
        if row and row.get("canAuto") and row.get("uuid")==uuid and type(row.get("autoconnect")) is bool:
            def change():
                try:return {"wifi":self.nm.set_autoconnect(ident,uuid,enabled)},""
                except BusError as error:return {"wifi":self.nm.refresh()},str(error)
            self._submit(change)
        else:
            self._submit(lambda:({"wifi":self.nm.refresh()},"Збережений профіль Wi-Fi більше не підтверджено"))

    @Slot(str,str)
    def wifiForget(self,ident,uuid):
        if self._page!="wifi" or self.busy or self._dialog:return
        row=next((v for v in self._data["wifi"]["saved"] if v["id"]==ident),None)
        if row is None or not uuid or row.get("uuid")!=uuid:
            self._set_error("Збережений профіль Wi-Fi більше не підтверджено")
            return
        self._set_dialog(dict(source="wifi-forget",kind="confirm",id=ident,uuid=uuid,
            message="Забути мережу «"+row["label"]+"»? З’єднання може перерватися. Для повторного підключення може знадобитися пароль. Переконайтеся, що він вам відомий."))

    @Slot()
    def wifiScan(self):
        if self._page=="wifi" and not self._dialog:
            self._submit(lambda:({"wifi":self.nm.scan()},""))

    @Slot(bool)
    def bluetoothPower(self,enabled):
        if self._page=="bluetooth" and not self._dialog:
            self._submit(lambda:({"bluetooth":self.bluez.power(enabled)},""))

    @Slot(bool)
    def bluetoothScan(self,enabled):
        if self._page=="bluetooth" and not self._dialog:
            self._submit(lambda:({"bluetooth":self.bluez.scan(enabled)},""))

    @Slot(str,str)
    def bluetoothAction(self,action,ident):
        if self._page!="bluetooth" or self.busy or self._dialog or self.fixture:return
        prompt=PairingPrompt()
        if action=="pair":self._pair=prompt
        self._submit(lambda:({"bluetooth":self.bluez.action(action,ident,prompt)},""))

    @Slot(bool,str)
    def respond(self,accepted,value):
        dialog=self._dialog
        self._set_dialog({})
        source=dialog.get("source")
        if source=="pair" and self._pair is not None:
            if dialog.get("kind")=="display" and not accepted:self._pair.cancel()
            else:self._pair.respond(dialog["token"],accepted,value if accepted else "")
        elif source=="power":
            args=self.power.take_confirmation(accepted and dialog.get("page")==self._page
                                              and action_allowed(self._page,dialog.get("action")))
            if args is not None and not self.fixture:
                self._submit(lambda:self._execute_power(args))
        elif source=="time" and accepted and self._page=="datetime" and not self._data["time"]["ntp"]:
            if self.fixture:self._update_data({"time":dict(self._data["time"],utc=dialog["utc"])})
            else:self._submit(lambda:self._time_change({"op":"set-time","utc":dialog["utc"]}))
        elif source=="wifi" and accepted and value and self._page=="wifi":
            self._wifi_connect(dialog["id"],value)
        elif source=="wifi-forget" and accepted and self._page=="wifi" and not self.busy:
            ident,uuid=dialog["id"],dialog["uuid"]
            if any(row["id"]==ident and row.get("uuid")==uuid for row in self._data["wifi"]["saved"]):
                self._submit(lambda:({"wifi":self.nm.forget(ident,uuid)},""))
            else:self._set_error("Збережений профіль Wi-Fi більше не підтверджено")

    def _execute_power(self,args):
        if not self.power.execute_confirmed(args):
            return {},""
        values,_=self._read("shutdown")
        return values,"Запит прийнято"

    @Slot()
    def stop(self):
        if self._closed:
            return
        self._closed=True
        self._time_timer.stop()
        self._fallback.stop()
        self._radio_retry.stop()
        self._debounce.stop()
        self._timer.stop()
        self._popup_timer.stop()
        self._audio_error_timer.stop()
        self._menu_timer.stop()
        self._menu_watchdog.stop()
        self._brightness_timer.stop()
        self._brightness_wanted=None
        if self._brightness_executor is not None:
            self._brightness_executor.shutdown(wait=False,cancel_futures=True)
            self._brightness_executor=None
        self._pending_refresh=None
        self._queued_action=None
        self.bus.stop()
        self._cancel_pair()
        if self._calibration is not None:
            self._calibration.stop()
        self.power.stop()
        if self._menu_executor is not None:
            self._menu_executor.shutdown(wait=False,cancel_futures=True)
            self._menu_executor=None
        if self._executor is not None:
            self._executor.shutdown(wait=False,cancel_futures=True)
            self._executor=None
        wait([f for f in (self._future,self._menu_future) if f is not None],timeout=1.5)
        self._future=self._job=self._menu_future=None
        self.power.pending=None
        self._update_busy()

    def _cleanup(self):
        try:
            self.bluez.stop_discovery()
        except BusError:
            pass
        return {},""
