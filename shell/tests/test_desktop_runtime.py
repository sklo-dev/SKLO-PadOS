# SPDX-License-Identifier: GPL-2.0-or-later
"""Real QFileSystemWatcher and queued signals with synthetic files/BlueZ."""
import os,subprocess,sys,unittest
from pathlib import Path
SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
import json,os,threading,time,tempfile
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from desktop_runtime import DesktopRuntime
from desktop_state import IconPreferences,GesturePreferences,DEFAULT_ICONS,DEFAULT_GESTURES
from dbus_adapter import BLUEZ,NM,BusTimeout
app=QCoreApplication([])
gui=threading.get_ident()
class Bus:
    def __init__(self):
        self.callback=None
        self.objects={"/a":{"org.bluez.Adapter1":{"Powered":True}}}
        self.calls=[]
        self.attempts=0
        self.entered=threading.Event()
        self.release=None
    def watch(self,callback):
        if self.callback is None:
            self.attempts+=1
            if self.attempts > 1:
                self.callback=callback
    def begin(self,seconds):pass
    def managed(self,name):
        assert name==BLUEZ
        self.calls.append(threading.get_ident())
        if self.release is not None:
            self.entered.set()
            assert self.release.wait(3)
        return self.objects
    def stop(self):
        self.callback=None
        if self.release is not None:self.release.set()

class WifiBus:
    def __init__(self):
        self.callback = None
        self.calls = []
        self.entered = threading.Event()
        self.release = threading.Event()
        self.frequency = 2412
        self.active = "/ap"
        self.watched_aps = ()
        self.timeout = False
        self.timed_out = threading.Event()

    def watch(self, callback):
        if self.callback is None:
            self.callback = callback
            callback(NM)

    def begin(self, seconds):
        assert seconds == 3

    def watch_access_points(self, paths):
        self.watched_aps = tuple(paths)

    def call(self, service, path, iface, method):
        assert service == NM
        if method == "GetDevices":
            self.calls.append(threading.get_ident())
            self.entered.set()
            assert self.release.wait(5)
            return (["/dev"],)
        assert method == "GetAllAccessPoints"
        return (["/ap", "/neighbor"],) if self.timeout else (["/ap"],)

    def properties(self, service, path, iface):
        if path == "/dev":
            return {"DeviceType": 2, "ActiveAccessPoint": self.active}
        if path == "/neighbor" and self.timeout:
            self.timed_out.set()
            raise BusTimeout("deadline")
        assert path == "/ap"
        return {"Ssid": [65], "Frequency": self.frequency}

    def stop(self):
        self.callback = None
        self.release.set()

def wait(predicate,seconds=2):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:QTest.qWait(5)
    assert predicate(),"deadline"
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    volume=root/"var/lib/sklo/volume"
    event=root/"run/sklo-powerkey/power-menu"
    rf=root/"sys/class/rfkill/rfkill0"
    screen=root/"sys/class/backlight/lcd-backlight/bl_power"
    for p in (volume.parent,event.parent,rf,screen.parent):p.mkdir(parents=True)
    screen.write_text("0")
    for k,v in (("type","bluetooth"),("soft","0"),("hard","0")):(rf/k).write_text(v)
    volume.write_text("11")
    event.write_text('{"seq":1,"event":"open"}\n')
    bus=Bus()
    wifi=WifiBus()
    runtime=DesktopRuntime(root=root,preferences=IconPreferences(root/"config/status.json"),gesture_preferences=GesturePreferences(root/"config/gestures.json"),bus=bus,wifi_bus=wifi)
    samples=[];states=[];saved=[];gestures=[]
    devices=[];bands=[]
    runtime.sample.connect(lambda obj:samples.append((obj,threading.get_ident())))
    runtime.bluetooth.connect(states.append)
    runtime.bluetoothDetails.connect(devices.append)
    runtime.wifiBand.connect(bands.append)
    runtime.saved.connect(lambda icons,error:saved.append((icons,error)))
    runtime.gesturesSaved.connect(lambda values,error:gestures.append((values,error)))
    def replace(path,data):
        t=path.with_name(".new")
        t.write_text(data)
        os.replace(t,path)
    runtime.start()
    try:
        wait(lambda:samples and states and saved and gestures and bus.callback is not None)
        assert (root/"config").stat().st_mode & 0o777 == 0o700
        assert not (root/"config/gestures.json").exists()
        assert gestures[-1]==(DEFAULT_GESTURES,"")
        assert bus.attempts==2
        assert samples[-1][0]["volume"]==11 and states[-1]=="on"
        assert samples[-1][0]["event"]==dict(seq=1,event="open")
        wait(wifi.entered.is_set)
        # A blocked NM call still allows BT and the GUI event loop to progress.
        bus.objects["/a/device"] = {
            BLUEZ+".Device1": dict(Adapter="/a", Connected=True, Icon="audio-headphones"),
            BLUEZ+".Battery1": dict(Percentage=80),
        }
        bus.callback(BLUEZ)
        wait(lambda: devices[-1]["bluetoothDevices"] == [dict(kind="headphones",percent=80)], .5)
        del bus.objects["/a/device"][BLUEZ+".Battery1"]
        bus.callback(BLUEZ)
        wait(lambda: devices[-1]["bluetoothDevices"] == [dict(kind="headphones",percent=-1)], .5)
        assert bands==[]
        wifi.release.set()
        wait(lambda: bands==["2,4"])
        assert wifi.watched_aps==("/ap",)
        wifi.timeout=True
        wifi.callback(NM)
        wait(wifi.timed_out.is_set)
        QTest.qWait(50)
        assert bands==["2,4"] and wifi.watched_aps==("/ap",)
        wifi.timeout=False
        wifi.frequency=5955
        for _ in range(10):
            wifi.callback(NM)
        wait(lambda: bands==["2,4","6"])
        assert len(wifi.calls)==3
        assert wifi.calls[0] != gui and wifi.calls[0] != bus.calls[0]
        wifi.active="/"
        wifi.callback(NM)
        wait(lambda: bands[-1]=="")
        assert wifi.watched_aps==()
        count=len(samples)
        (volume.parent.parent/"unrelated").touch()
        (event.parent.parent/"unrelated").touch()
        QTest.qWait(250)
        assert len(samples)==count,"grandparent changes triggered a read"
        for value in (0,16,5):
            replace(volume,str(value))
            wait(lambda:samples[-1][0]["volume"]==value,.5)
        for seq,kind in ((2,"up"),(3,"confirm"),(4,"close")):
            replace(event,json.dumps(dict(seq=seq,event=kind))+"\n")
            wait(lambda:samples[-1][0]["event"]==dict(seq=seq,event=kind),.5)
        bus.release=threading.Event()
        bus.callback(BLUEZ)
        wait(bus.entered.is_set,.5)
        replace(volume,"7")
        wait(lambda:samples[-1][0]["volume"]==7,.5)
        assert not bus.release.is_set()
        checks=[]
        runtime.rfkill.result.connect(lambda name,value: checks.append((name,value)))
        bus.objects={"/a":{"org.bluez.Adapter1":{"Powered":False}}}
        bus.release.set()
        wait(lambda:states[-1]=="off" and ("rfkill","on") in checks,.5)
        bus.objects={"/a":{"org.bluez.Adapter1":{"Powered":True}}}
        assert runtime.rfkill_timer.interval()==30000
        screen.write_text("4")
        (rf/"soft").write_text("1")
        count=len(bus.calls)
        runtime.rfkill_timer.start(100)
        wait(lambda: checks.count(("screen_on",False)) >= 2)
        assert not any(name=="rfkill" and value=="off" for name,value in checks)
        assert len(bus.calls)==count
        screen.write_text("0")
        wait(lambda: len(bus.calls)>count and devices[-1]["bluetooth"]=="off")
        (rf/"soft").write_text("0")
        wait(lambda:states[-1]=="on")
        count=len(bus.calls)
        QTest.qWait(250)
        assert len(bus.calls)==count,"unchanged rfkill triggered a BlueZ read"
        bus.objects={}
        bus.callback(BLUEZ)
        wait(lambda:states[-1]=="absent",.5)
        changed=dict(DEFAULT_ICONS,volume=False)
        runtime.saveRequested.emit(changed)
        wait(lambda:saved[-1]==(changed,""))
        assert IconPreferences(root/"config/status.json").load()==changed
        choice=dict(DEFAULT_GESTURES,swipe4_up=True,tap2=False)
        runtime.saveGesturesRequested.emit(choice)
        wait(lambda:gestures[-1]==(choice,""))
        assert GesturePreferences(root/"config/gestures.json").load()==choice
        assert IconPreferences(root/"config/status.json").load()==changed
        assert all(t==gui for _,t in samples)
        assert bus.calls and all(t!=gui for t in bus.calls)
    finally:
        runtime.stop()
        assert not any(thread.isRunning() for thread in (runtime.fileThread,runtime.btThread,runtime.wifiThread))
print("PASS watcher atomic replacement <=0.5s, independent BlueZ/NM signals, saved preferences, worker shutdown")
'''

WIFI_RETRY_SCRIPT = r'''
import time
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from dbus_adapter import NM
from desktop_runtime import WifiBandReader

class Bus:
    attempts = 0
    reads = 0
    callback = None

    def watch(self, callback):
        self.attempts += 1
        if self.attempts > 1:
            self.callback = callback

    def begin(self, seconds):
        self.reads += 1

    def call(self, service, path, iface, method):
        assert service == NM and method == "GetDevices"
        return ([],)

    def watch_access_points(self, paths):
        assert not tuple(paths)

def wait(predicate):
    deadline = time.monotonic() + 2
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(5)
    assert predicate()

app = QCoreApplication([])
bus = Bus()
reader = WifiBandReader(bus)
reader.schedule()
assert reader.debounce is None and reader.retry is None
reader.start()
assert bus.attempts == 1 and bus.callback is None and bus.reads == 0
assert reader.retry.isActive() and reader.retry.interval() == 120000
reader.retry.start(20)
wait(lambda: bus.callback is not None)
assert bus.reads == 0 and not reader.debounce.isActive()
bus.callback(NM)
wait(lambda: bus.reads == 1)
QTest.qWait(600)
reader.retry.stop()
assert bus.attempts > 2 and bus.reads == 1
'''

class RuntimeTests(unittest.TestCase):
    def test_real_watcher_and_signal_delivery(self):
        result=subprocess.run([sys.executable,"-c",SCRIPT],cwd=SHELL,
          env={**os.environ,"QT_QPA_PLATFORM":"offscreen","PYTHONDONTWRITEBYTECODE":"1"},
          capture_output=True,text=True,timeout=15)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
        self.assertNotIn("QObject::",result.stderr)

    def test_wifi_retry_timer_reestablishes_subscription_without_read(self):
        result = subprocess.run([sys.executable, "-B", "-c", WIFI_RETRY_SCRIPT], cwd=SHELL,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        self.assertNotIn("QObject::", result.stderr)
