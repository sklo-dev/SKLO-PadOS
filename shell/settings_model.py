# SPDX-License-Identifier: GPL-2.0-or-later
"""GUI-facing settings model; one serial worker, no I/O on the GUI thread."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from PySide6.QtCore import QObject,Property,Signal,Slot,QTimer
from rfkill_model import RfkillModel,RadioError
from power_model import PowerModel,PowerError,MODES
from dbus_adapter import GioAdapter,BusError
from bluez_model import BluezModel
from nm_model import NmModel,fallback_network,FALLBACK
from bluez_agent import PairingPrompt

PAGES=("root","wifi","bluetooth","power","battery","shutdown")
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
    changed=Signal()
    def __init__(self,parent=None,*,fixture=False,radio=None,power=None,bluez=None,nm=None):
        super().__init__(parent)
        self.fixture=fixture
        self.radio=radio or RfkillModel()
        self.power=power or PowerModel()
        bus=GioAdapter()
        self.bluez=bluez or BluezModel(bus)
        self.nm=nm or NmModel(bus,lambda:fallback_network(live=True))
        self._data=fixture_state() if fixture else deepcopy(EMPTY)
        self._error=""
        self._page=""
        self._future=None
        self._executor=None
        self._closed=False
        self._dialog={}
        self._pair=None
        self._pending_refresh=False
        self._stop_scan=False
        self._last_prompt={}
        self._timer=QTimer(self)
        self._timer.setInterval(100)
        self._timer.timeout.connect(self._tick)
        self._refresh=QTimer(self)
        self._refresh.setInterval(4000)
        self._refresh.timeout.connect(self.refresh)

    @Property("QVariantMap",notify=changed)
    def data(self):return self._data
    @Property("QVariantList",constant=True)
    def modes(self):return MODE_ROWS
    @Property(str,notify=changed)
    def error(self):return self._error
    @Property(bool,notify=changed)
    def busy(self):return self._future is not None
    @Property("QVariantMap",notify=changed)
    def dialog(self):return self._dialog

    def _notify(self):
        self.changed.emit()

    def _submit(self,fn):
        if self._closed or self.fixture or self._future is not None:return False
        if self._executor is None:
            self._executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix="sklo-settings")
        self._error=""
        self._future=self._executor.submit(fn)
        self._timer.start()
        self._notify()
        return True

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
            elif page in ("power","battery","shutdown"):
                result["power"]=dict(available=True,**self.power.refresh())
        except (BusError,PowerError) as exc:
            key="power" if page in ("power","battery","shutdown") else page
            result[key]=deepcopy(EMPTY[key])
            error=str(exc)
        return result,error

    @Slot(str)
    def openPage(self,page):
        if page not in PAGES:return
        if self._page=="bluetooth" and page!="bluetooth":
            self._stop_scan=True
            if self._pair is not None:self._pair.cancel()
        self._page=page
        self._dialog={}
        self.power.pending=None
        self._error=""
        self._pending_refresh=True
        if not self.fixture:self._refresh.start()
        self._kick()
        self._notify()

    @Slot()
    def closePage(self):
        if self._page=="bluetooth":self._stop_scan=True
        self._page=""
        self._pending_refresh=False
        self._refresh.stop()
        self._dialog={}
        self.power.pending=None
        if self._pair is not None:self._pair.cancel()
        self._kick()
        self._notify()

    def _kick(self):
        if self.fixture or self._closed or self.busy:return
        if self._stop_scan:
            self._stop_scan=False
            self._submit(lambda:(self.bluez.stop_discovery() or {}, ""))
        elif self._pending_refresh and self._page:
            self._pending_refresh=False
            page=self._page
            self._submit(lambda:self._read(page))
        elif not self._page:
            self._timer.stop()
            if self._executor is not None:
                self._executor.shutdown(wait=False,cancel_futures=True)
                self._executor=None

    @Slot()
    def refresh(self):
        if self._page and not self._dialog and not self.busy:
            self._pending_refresh=True
            self._kick()

    def _tick(self):
        if self._pair is not None:
            prompt=self._pair.snapshot()
            if prompt!=self._last_prompt:
                self._last_prompt=prompt
                if prompt and self._page=="bluetooth":
                    self._dialog=dict(prompt,source="pair")
                elif self._dialog.get("source")=="pair":
                    self._dialog={}
                self._notify()
        if self._future is None or not self._future.done():return
        future,self._future=self._future,None
        try:
            values,error=future.result()
            self._data={**self._data,**values}
            self._error=error
        except (RadioError,PowerError,BusError) as exc:
            self._error=str(exc)
        except Exception:
            self._error="Не вдалося виконати дію"
        if self._pair is not None:
            self._pair.cancel()
            self._pair=None
            self._last_prompt={}
            if self._dialog.get("source")=="pair":self._dialog={}
        self._notify()
        self._kick()
        if not self.busy:self._timer.stop()

    @Slot(str,bool)
    def radioToggle(self,name,enabled):
        if self._page not in ("root","wifi","bluetooth") or self.busy or self._dialog:return
        if name not in ("airplane","wifi","bluetooth"):return
        page=self._page
        def run():
            if name=="airplane":self.radio.airplane(enabled)
            else:
                self.radio.set_radio("wlan" if name=="wifi" else "bluetooth",enabled)
                # The rfkill switch remains functional even without Gio.
                # Adapter power is also offered on the Bluetooth page.
            return self._read(page)
        if self.fixture:
            radio=dict(self._data["radio"]);radio[name]=enabled
            self._data={**self._data,"radio":radio};self._notify()
        else:self._submit(run)

    @Slot(str)
    def charge(self,mode):
        if mode not in MODES or self._page not in ("power","battery") or self._dialog:return
        if self.fixture:
            self._data={**self._data,"power":{**self._data["power"],"mode":mode}};self._notify();return
        self._submit(lambda:({"power":dict(available=True,**self.power.charge(mode))},""))

    @Slot(str,str)
    def preparePower(self,action,ident):
        if self._page!="shutdown" or self.busy or self._dialog or not self._data["power"]["available"]:return
        try:
            # Only prepare on GUI; no I/O. Use last completed public status.
            self.power.status=self._data["power"] if self._data["power"]["available"] else None
            self._dialog=dict(source="power",kind="confirm",message=self.power.prepare(action,ident))
            self._notify()
        except PowerError as exc:
            self._error=str(exc);self._notify()

    @Slot(str)
    def wifiConnect(self,ident):
        if self._page!="wifi" or self.busy or self._dialog:return
        row=next((v for v in self._data["wifi"]["networks"] if v["id"]==ident),None)
        if row is None:return
        saved=row.get("saved",False)
        if row["security"]=="unsupported" and not saved:
            self._error="Цей спосіб захисту ще не підтримується";self._notify();return
        if row["secure"] and not saved:
            self._dialog=dict(source="wifi",kind="password",message="Пароль мережі «"+row["label"]+"»",id=ident)
            self._notify()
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
        dialog,self._dialog=self._dialog,{}
        source=dialog.get("source")
        if source=="pair" and self._pair is not None:
            if dialog.get("kind")=="display" and not accepted:self._pair.cancel()
            else:self._pair.respond(dialog["token"],accepted,value)
        elif source=="power":
            args=self.power.take_confirmation(accepted and self._page=="shutdown")
            if args is not None and not self.fixture:
                self._submit(lambda:({}, "Запит прийнято" if self.power.execute_confirmed(args) else ""))
        elif source=="wifi" and accepted and self._page=="wifi":
            self._wifi_connect(dialog["id"],value)
        self._notify()

    @Slot()
    def stop(self):
        self._closed=True
        self._refresh.stop()
        self._timer.stop()
        if self._pair is not None:self._pair.cancel()
        # At app shutdown only: let the bounded operation finish, then stop
        # our discovery session on the same worker. Never wait in page nav.
        if self._executor is not None:
            self._executor.submit(self._cleanup)
            self._executor.shutdown(wait=True,cancel_futures=False)
            self._executor=None
        self.power.pending=None
    def _cleanup(self):
        try:self.bluez.stop_discovery()
        except BusError:pass
