# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-facing settings model; one serial worker, no I/O on the GUI thread."""
from concurrent.futures import ThreadPoolExecutor,wait
from copy import deepcopy
from PySide6.QtCore import QObject,Property,Signal,Slot,QTimer,Qt
from rfkill_model import RfkillModel,RadioError
from power_model import PowerModel,PowerError,MODES
from dbus_adapter import GioAdapter,BusError,BLUEZ,NM
from bluez_model import BluezModel
from nm_model import NmModel,fallback_network,FALLBACK
from bluez_agent import PairingPrompt

RADIO_PAGES=("root","wifi","bluetooth")
POWER_PAGES=("power","battery","shutdown")
PAGES=RADIO_PAGES+POWER_PAGES
EMPTY={
    "radio":{"airplane":False,"airplaneAvailable":False,"wifi":False,"wifiAvailable":False,
             "wifiHard":False,"bluetooth":False,"bluetoothAvailable":False,"bluetoothHard":False},
    "wifi":{"available":False,"message":FALLBACK,"networks":[],"saved":[],"current":"Невідомо","ip":""},
    "bluetooth":{"available":False,"powered":False,"discovering":False,"devices":[]},
    "power":{"available":False,"mode":"","kernel":"","kernels":[]},
}
MODE_ROWS=[{"id":k,"label":v} for k,v in MODES.items()]

def fixture_state():
    result=deepcopy(EMPTY)
    result["radio"].update(airplaneAvailable=True,wifi=True,wifiAvailable=True,
                           bluetooth=True,bluetoothAvailable=True)
    result["wifi"]=dict(available=True,message="",current="Домашня мережа (приклад)",ip="192.0.2.10",
        networks=[dict(id="/fixture/ap1",label="Домашня мережа (приклад)",strength=86,secure=True,security="psk",connected=True,saved=True),
                  dict(id="/fixture/ap2",label="Гостьова мережа",strength=56,secure=True,security="psk",connected=False,saved=False),
                  dict(id="/fixture/ap3",label="Відкрита мережа",strength=28,secure=False,security="open",connected=False,saved=False)],
        saved=[dict(id="/fixture/saved1",label="Домашня мережа (приклад)")])
    result["bluetooth"]=dict(available=True,powered=True,discovering=False,devices=[
        dict(id="/fixture/device1",label="Навушники",paired=True,connected=True),
        dict(id="/fixture/device2",label="Клавіатура",paired=True,connected=False),
        dict(id="/fixture/device3",label="Динамік",paired=False,connected=False)])
    result["power"]=dict(available=True,mode="default",kernel="6.12.118-sklocp1",
                         kernels=[dict(id="cp1",label="SKLO CP1"),dict(id="debian",label="Debian")])
    return result

class SettingsModel(QObject):
    dataChanged=Signal()
    busyChanged=Signal()
    errorChanged=Signal()
    dialogChanged=Signal()
    _busChanged=Signal(str)

    def __init__(self,parent=None,*,fixture=False,radio=None,power=None,bluez=None,nm=None,bus=None):
        super().__init__(parent)
        self.fixture=fixture
        self.radio=radio or RfkillModel()
        self.power=power or PowerModel()
        self.bus=bus or GioAdapter()
        self.bluez=bluez or BluezModel(self.bus)
        self.nm=nm or NmModel(self.bus,lambda:fallback_network(live=True))
        self._data=fixture_state() if fixture else deepcopy(EMPTY)
        self._error=""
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
        self._debounce=QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(200)
        self._debounce.timeout.connect(self.refresh)
        self._busChanged.connect(self._on_bus_changed,Qt.ConnectionType.QueuedConnection)

    @Property("QVariantMap",notify=dataChanged)
    def data(self):return self._data
    @Property("QVariantList",constant=True)
    def modes(self):return MODE_ROWS
    @Property(str,notify=errorChanged)
    def error(self):return self._error
    @Property(bool,notify=busyChanged)
    def busy(self):return self._busy
    @Property("QVariantMap",notify=dialogChanged)
    def dialog(self):return self._dialog

    def _update_data(self,values):
        if any(self._data.get(key)!=value for key,value in values.items()):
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
            result["radio"]=deepcopy(EMPTY["radio"])
            error="Стан радіомодулів недоступний"
        try:
            if page=="wifi":
                result["wifi"]=self.nm.refresh()
            elif page=="bluetooth":
                result["bluetooth"]=self.bluez.refresh()
            elif page in POWER_PAGES:
                result["power"]=dict(available=True,**self.power.refresh())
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
        self._queued_action=None
        self._cancel_pair()
        self._page=page
        self._generation+=1
        self._set_dialog({})
        self.power.pending=None
        self._set_error("")
        self._pending_refresh="open"
        self._debounce.stop()
        self._fallback.stop()
        if not self.fixture:
            if page in RADIO_PAGES:
                self.bus.watch(self._busChanged.emit)
                self._fallback.start()
            elif was_radio:
                self.bus.unwatch()
        self._kick()

    @Slot()
    def closePage(self):
        if self._closed:
            return
        was_radio=self._page in RADIO_PAGES
        if self._page=="bluetooth":
            self._stop_scan=True
        self._page=""
        self._generation+=1
        self._queued_action=None
        self._pending_refresh=None
        self._fallback.stop()
        self._debounce.stop()
        self._set_dialog({})
        self.power.pending=None
        self._cancel_pair()
        if was_radio and not self.fixture:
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
                page=self._page
                self._start(lambda:self._read(page),kind,self._generation)
            else:
                self._timer.stop()
                if not self._page and self._executor is not None:
                    self._executor.shutdown(wait=False)
                    self._executor=None
        self._update_busy()

    @Slot(str)
    def _on_bus_changed(self,service):
        if self._closed:
            return
        if self._page=="root" or (self._page,service) in (("wifi",NM),("bluetooth",BLUEZ)):
            if not self._debounce.isActive():
                self._debounce.start()

    @Slot()
    def refresh(self):
        if not self._closed and self._page in RADIO_PAGES and self._pending_refresh is None:
            if not self.fixture:
                self.bus.watch(self._busChanged.emit)
            self._pending_refresh="background"
            self._kick()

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
            self._update_data(values)
        except (RadioError,PowerError,BusError) as exc:
            error=str(exc)
        except Exception:
            error="Не вдалося виконати дію"
        if kind!="background" and generation==self._generation:
            self._set_error(error)
        if kind=="action" and self._pair is not None:
            self._cancel_pair()
            if self._dialog.get("source")=="pair":
                self._set_dialog({})
        self._kick()

    @Slot(str,bool)
    def radioToggle(self,name,enabled):
        if self._page not in RADIO_PAGES or self.busy or self._dialog:return
        if name not in ("airplane","wifi","bluetooth"):return
        page=self._page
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
        if mode not in MODES or self._page not in ("power","battery") or self._dialog:return
        if self.fixture:
            self._update_data({"power":{**self._data["power"],"mode":mode}})
            return
        self._submit(lambda:({"power":dict(available=True,**self.power.charge(mode))},""))

    @Slot(str,str)
    def preparePower(self,action,ident):
        if self._page!="shutdown" or self.busy or self._dialog or not self._data["power"]["available"]:return
        try:
            # Only prepare on GUI; no I/O. Use last completed public status.
            self.power.status=self._data["power"] if self._data["power"]["available"] else None
            self._set_dialog(dict(source="power",kind="confirm",message=self.power.prepare(action,ident)))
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

    def _wifi_connect(self,ident,password):
        self._submit(lambda:({"wifi":self.nm.connect(ident,password)},""))

    @Slot(str)
    def wifiForget(self,ident):
        if self._page=="wifi" and not self._dialog:
            self._submit(lambda:({"wifi":self.nm.forget(ident)},""))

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
            args=self.power.take_confirmation(accepted and self._page=="shutdown")
            if args is not None and not self.fixture:
                self._submit(lambda:self._execute_power(args))
        elif source=="wifi" and accepted and value and self._page=="wifi":
            self._wifi_connect(dialog["id"],value)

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
        self._fallback.stop()
        self._debounce.stop()
        self._timer.stop()
        self._pending_refresh=None
        self._queued_action=None
        self.bus.stop()
        self._cancel_pair()
        self.power.stop()
        if self._executor is not None:
            self._executor.shutdown(wait=False,cancel_futures=True)
            self._executor=None
        if self._future is not None:
            wait((self._future,),timeout=1.5)
            self._future=self._job=None
        self.power.pending=None
        self._update_busy()

    def _cleanup(self):
        try:
            self.bluez.stop_discovery()
        except BusError:
            pass
        return {},""
