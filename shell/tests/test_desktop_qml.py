# SPDX-License-Identifier: GPL-2.0-or-later
"""Actual QML pointer interactions and real subprocess to a harmless fixture CLI."""
import os,subprocess,sys,unittest
from pathlib import Path
SHELL=Path(__file__).resolve().parents[1]
SCRIPT=r'''
from back_button import SHELL_BACK
import json,os,sys,tempfile,threading,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from PySide6.QtCore import QObject,QPointF,QPoint,QUrl,Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtQuick import QQuickView
from PySide6.QtTest import QTest
from main import HERE,load_config
from desktop_state import DEFAULT_ICONS
from settings_model import SettingsModel,fixture_state
from power_model import PowerModel
from launcher import Launcher
from sway_ipc import GET_TREE,RUN_COMMAND,HOME_TICK,OSK_TICK
from window_observer import WindowObserver
power_action=sys.argv[1]
app=QGuiApplication([])
class Bus:
    callback=None
    unwatched=0
    def watch(self,callback):self.callback=callback
    def unwatch(self):self.callback=None;self.unwatched+=1
    def stop(self):self.callback=None
class Radio:
    def __init__(self):
        self.state=fixture_state()["radio"];self.calls=[]
        self.entered=threading.Event()
        self.release=None
    def snapshot(self):return dict(self.state)
    def airplane(self,value):self.state["airplane"]=value;self.calls.append(("airplane",value))
    def set_radio(self,kind,value):
        if self.release is not None:
            self.entered.set()
            assert self.release.wait(8),"settings job still blocked"
        self.state["wifi" if kind=="wlan" else kind]=value
        self.calls.append((kind,value))
class Sway:
    def __init__(self):
        self.workspace="дім"
        self.focus=1
        self.terminal_windows=(42,43)
        self.commands=[]
    def request(self,kind,payload):
        if kind==GET_TREE:
            return {"type":"root","nodes":[
                {"type":"workspace","name":"дім","nodes":[
                    {"type":"con","id":1,"focused":self.focus==1}]},
                {"type":"workspace","name":"Термінал","floating_nodes":[
                    {"type":"con","id":i,"app_id":"qterminal","focused":self.focus==i}
                    for i in self.terminal_windows]}]}
        assert kind==RUN_COMMAND
        if payload=='workspace --no-auto-back-and-forth "дім"':
            self.workspace,self.focus="дім",1
        elif payload=='workspace --no-auto-back-and-forth "Термінал"':
            self.workspace,self.focus="Термінал",43
        elif payload=="[con_id=42] focus":
            assert self.workspace=="Термінал"
            self.focus=42
        else:
            raise AssertionError(payload)
        self.commands.append(payload)
        return [{"success":True}]
def wait(predicate,seconds=4):
    end=time.monotonic()+seconds
    while not predicate() and time.monotonic()<end:QTest.qWait(10)
    assert predicate(),"deadline"
with tempfile.TemporaryDirectory() as tmp:
    path=Path(tmp)
    volume=path/"volume";volume.write_text("11")
    calls=path/"calls"
    fail=path/"fail"
    helper=path/"fixture-power"
    helper.write_text("#!"+sys.executable+"\n"
        "import json,sys\nfrom pathlib import Path\n"
        "root=Path(__file__).parent\n"
        "args=sys.argv[1:]\n"
        "with (root/'calls').open('a') as f:f.write(json.dumps(args)+'\\n')\n"
        "if (root/'fail').exists():sys.exit(1)\n"
        "if args[0]=='volume':(root/'volume').write_text(args[1])\n"
        "print('OK')\n")
    helper.chmod(0o700)
    def commands():
        return [json.loads(v) for v in calls.read_text().splitlines()] if calls.exists() else []
    view=QQuickView();view.resize(768,1024)
    radio=Radio()
    bus=Bus()
    controller=SettingsModel(view,radio=radio,bus=bus,power=PowerModel(str(helper)),
                             read_volume=lambda:int(volume.read_text()))
    sway=Sway()
    osk_calls=[]
    def fake_run(argv,**kwargs):
        osk_calls.append((argv,sway.workspace,threading.get_ident()))
        return SimpleNamespace(returncode=0,stdout="   variant boolean false\n" if argv[-1]=="string:Visible" else "")
    launch_worker=ThreadPoolExecutor(max_workers=1)
    observer=WindowObserver(Launcher(run=fake_run,ipc_request=sway.request),launch_worker,None,None,view)
    controller.menuWorkspaceRequested.connect(observer.show_power_menu)
    controller.iconsSaved(DEFAULT_ICONS,"")
    def sample(level,seq=None,kind=None):
        controller.desktopSample(dict(volume=level,event=None if seq is None else dict(seq=seq,event=kind)))
    sample(11,5,"open")
    assert not controller.menuOpen
    saves=[]
    def saved(icons):saves.append(dict(icons));controller.iconsSaved(icons,"")
    controller.saveIconsRequested.connect(saved)
    live={"clock":"12:34","date":"Понеділок, 7 грудня","tone":"night","battery":{"state":"battery","percent":84,"severity":"normal"},
          "wifi":{"state":"up","arcs":3},"bluetooth":"on"}
    view.setInitialProperties({"settings":load_config(HERE/"tests/legacy-shell.json"),"live":live,
        "screenName":"home","settingsModel":controller,"asyncAssets":False})
    warnings=[]
    view.engine().warnings.connect(lambda errors:warnings.extend(e.toString() for e in errors))
    view.setSource(QUrl.fromLocalFile(str(HERE/"qml/Main.qml")))
    assert view.status()==QQuickView.Status.Ready,view.errors()
    root=view.rootObject()
    root.hideKeyboardRequested.connect(observer.hide_keyboard)
    observer.home_arrived.connect(root.homeArrived,Qt.ConnectionType.QueuedConnection)
    observer.long_back_requested.connect(root.longBack)
    root.backHomeRequested.connect(observer.return_home_from_overlay)
    view.show();QTest.qWait(80)
    def items(parent):
        yield parent
        for child in parent.childItems():yield from items(child)
    def named(name):
        return [v for v in items(root) if v.objectName()==name and v.isVisible()]
    def one(name):
        found=named(name);assert len(found)==1,(name,len(found));return found[0]
    def tap_point(x,y):
        QTest.mouseClick(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(round(x),round(y)))
        QTest.qWait(60)
    def tap(name,localx=None,localy=None):
        target=one(name)
        p=target.mapToItem(root,QPointF(target.width()/2 if localx is None else localx,
                                      target.height()/2 if localy is None else localy))
        tap_point(p.x(),p.y())
    def swipe(x,y,x2,y2):
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(x,y))
        QTest.mouseMove(view,QPoint(x2,y2),40)
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,QPoint(x2,y2))
        QTest.qWait(60)
    def back():
        QTest.keyClick(view,Qt.Key.Key_Back);QTest.qWait(60)
    def escape():
        QTest.keyClick(view,Qt.Key.Key_Escape);QTest.qWait(60)
    def art(name):
        return any(v.property("artwork")==name and v.isVisible() for v in items(root))
    try:
        assert not named("weatherCard") and one("homeDate").property("text")==live["date"]
        assert not named("statusBellTarget") and not named("statusMailTarget")
        assert art("status-sound") and not art("status-muted")
        assert art("status-bt")
        root.setProperty("live",{**live,"bluetooth":"absent"})
        assert not named("statusBluetoothTarget")
        root.setProperty("live",live)
        sample(0)
        assert art("status-muted") and not art("status-sound")
        wait(lambda:bool(named("volumePopup")))
        popup=one("volumePopup")
        status=one("statusGestureTarget")
        assert popup.x()>=one("statusSoundTarget").mapToItem(root,QPointF(0,0)).x() and popup.x()+popup.width()<root.width()
        assert status.height()<popup.y()<status.height()+24
        assert popup.height()>2*popup.width()
        assert not popup.isEnabled()
        gauge=one("volumeGauge")
        fill=one("volumeFill")
        assert gauge.width()<56 and gauge.height()>156
        assert gauge.parentItem().property("color").isValid()
        def check_percent(text):
            percent=one("volumePercent")
            center=percent.mapToItem(popup,QPointF(percent.width()/2,percent.height()/2))
            # 1б: відсоток під шкалою, як у прототипі, а не поверх неї.
            assert center.x()==popup.width()/2 and center.y()>gauge.y()+gauge.height()
            assert percent.parentItem() is gauge.parentItem()
            assert percent.property("text")==text
            assert abs(percent.property("color").lightness()-gauge.parentItem().property("color").lightness())>120
        def fill_top():
            return fill.mapToItem(gauge,QPointF(fill.width()/2,0)).y()
        assert 0<fill_top()<gauge.height(),"the first decrease should animate downward"
        check_percent("0 %")
        wait(lambda:bool(named("volumeMuted")))
        wait(lambda:fill.height()==0)
        assert named("volumeGauge") and not fill.isVisible()
        muted=one("volumeMuted")
        assert muted.parentItem() is gauge.parentItem() and muted.z()==gauge.z()
        assert muted.width()==gauge.width()
        mute_art=next(item for item in items(muted) if item.property("artwork")=="status-muted")
        for tone in ("night","day"):
            root.setProperty("live",{**live,"tone":tone})
            filename=f"status-muted{'-day' if tone=='day' else ''}.svg"
            wait(lambda:mute_art.property("ready") and any(
                item.isVisible() and item.property("source").path().endswith(filename)
                for item in items(mute_art) if item.objectName() in ("dayRaster","nightRaster")))
            check_percent("0 %")
        root.setProperty("live",live)
        for level,text,artwork in ((1,"6 %","status-sound-low"),(8,"50 %","status-sound-medium"),
                                   (16,"100 %","status-sound")):
            sample(level)
            wait(lambda:abs(fill.height()-gauge.height()*level/16)<.01)
            assert one("volumeGauge") is gauge and not named("volumeMuted")
            glyph=one("volumeSoundGlyph")
            assert glyph.property("currentArtwork")==artwork
            assert glyph.mapToItem(gauge,QPointF(0,glyph.height())).y() <= 0
            check_percent(text)
        sample(0)
        wait(lambda:bool(named("volumeMuted")))
        QTest.qWait(1000)
        sample(11)
        up_y=(1-11/16)*gauge.height()
        assert fill_top()>up_y,"an increase should animate upward"
        wait(lambda:fill_top()==up_y)
        assert fill.mapToItem(gauge,QPointF(fill.width()/2,fill.height())).y()==gauge.height()
        check_percent("69 %")
        image=view.grabWindow()
        def gauge_pixel(x,y):
            p=gauge.mapToItem(root,QPointF(x,y))
            return image.pixelColor(round(p.x()),round(p.y()))
        assert gauge_pixel(gauge.width()/2,20)!=gauge_pixel(gauge.width()/2,145)
        assert gauge_pixel(gauge.width()/2,145)!=gauge_pixel(-6,145)
        QTest.qWait(650)
        assert named("volumePopup"),"last change did not extend popup"
        sample(-1)
        assert not named("volumePercent") and not named("volumeMuted")
        sample(11)
        wait(lambda:not named("volumePopup"),1.0)
        # Both opening gestures and all three closing routes.
        tap_point(700,20)
        assert named("quickShade")
        wait(lambda:len(osk_calls)==1)
        argv,workspace,worker_id=osk_calls[0]
        assert argv[-2:]==["sm.puri.OSK0.SetVisible","boolean:false"]
        assert workspace=="дім" and worker_id!=threading.get_ident()
        wait(lambda:controller.data["radio"]["wifi"])
        shade_executor=controller._executor
        shade=one("quickShade")
        assert not any(item.objectName().startswith("settingToggle-") or
                       item.objectName()=="volumeSlider" for item in items(shade))
        assert one("shadeNotifications").property("text")=="Немає сповіщень"
        for name in ("wifi","bluetooth"):
            item=one("shadeTile-"+name)
            assert item.width()>=44 and item.height()>=44
            assert item.property("radioOn")
        wifi_tile=one("shadeTile-wifi")
        wifi_on_color=wifi_tile.property("color")
        wifi_center=wifi_tile.mapToItem(root,QPointF(wifi_tile.width()/2,wifi_tile.height()/2))
        p=QPoint(round(wifi_center.x()),round(wifi_center.y()))
        QTest.mousePress(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        wait(lambda:wifi_tile.property("pressed"))
        assert wifi_tile.property("color")!=wifi_on_color
        QTest.mouseRelease(view,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,p)
        wait(lambda:("wlan",False) in radio.calls and not controller.busy)
        assert not controller.data["radio"]["wifi"]
        assert not wifi_tile.property("radioOn") and wifi_tile.property("color")!=wifi_on_color
        volume.write_text("8")
        sample(8)
        popup=one("volumePopup")
        bt_tile=one("shadeTile-bluetooth")
        center=bt_tile.mapToItem(root,QPointF(bt_tile.width()-18,bt_tile.height()/2))
        local=popup.mapFromItem(root,center)
        assert 0<local.x()<popup.width() and 0<local.y()<popup.height()
        touch=QTest.createTouchDevice()
        point=QPoint(round(center.x()),round(center.y()))
        QTest.touchEvent(view,touch).press(0,point,view).commit()
        QTest.qWait(20)
        QTest.touchEvent(view,touch).release(0,point,view).commit()
        wait(lambda:("bluetooth",False) in radio.calls and not controller.busy)
        assert not bt_tile.property("radioOn") and commands()==[]
        assert controller._executor is shade_executor
        for page in ("root","volume","root"):
            controller.openPage(page)
            assert bus.callback is not None and controller._fallback.isActive()
        controller.closePage()
        wait(lambda:not controller.busy)
        assert controller._executor is shade_executor and bus.unwatched==0
        assert bus.callback is not None and controller._fallback.isActive()
        tap("shadeClose")
        assert not named("quickShade")
        wait(lambda:controller._executor is None)
        assert bus.callback is None and not controller._fallback.isActive()
        assert named("volumePopup")
        root.setProperty("settingsModel",None)
        assert not named("volumePopup")
        root.setProperty("settingsModel",controller)
        assert named("volumePopup")
        wait(lambda:not named("volumePopup"))
        tap_point(700,20)
        wait(lambda:bool(named("quickShade")))
        handle=one("shadeSwipeTarget")
        start=handle.mapToItem(root,QPointF(handle.width()/2,handle.height()/2)).toPoint()
        swipe(start.x(),start.y(),start.x(),start.y()-140)
        assert not named("quickShade")
        swipe(700,20,700,160)
        assert named("quickShade")
        tap("shadeSwipeTarget")
        assert not named("quickShade")
        tap_point(700,20);assert named("quickShade")
        back();assert not named("quickShade")
        # A local Home key during opening is distinct from Back navigation.
        root.setProperty("screenName","apps")
        QTest.keyClick(view,Qt.Key.Key_Super_L)
        assert root.property("screenName")=="home"
        root.setProperty("screenName","settings")
        wait(lambda:bool(named("settingsPanel")))
        tap_point(700,20)
        assert named("quickShade")
        QTest.keyClick(view,Qt.Key.Key_Super_L)
        assert root.property("screenName")=="home" and not named("quickShade") and not named("settingsPanel")
        # The workspace event handles Home. A paired tick must not close a
        # new surface opened before it arrives, even when dispatch is delayed.
        for index,(screen,shade) in enumerate((("apps",False),("home",True),("settings",False))):
            root.setProperty("screenName","apps")
            received=10.0+index
            observer.workspace_changed("дім",received)
            wait(lambda:root.property("screenName")=="home")
            root.setProperty("screenName",screen)
            root.setProperty("shadeOpen",shade)
            observer.shortcut_requested(HOME_TICK,received+0.3)
            launch_worker.submit(lambda:None).result(2)
            QTest.qWait(20)
            assert root.property("screenName")==screen and root.property("shadeOpen")==shade
        # A fresh compositor tick is delivered even when sway stays on «дім».
        root.setProperty("screenName","apps")
        observer.shortcut_requested(HOME_TICK,20.0)
        wait(lambda:root.property("screenName")=="home")
        sway.workspace,sway.focus="Термінал",42
        observer.shortcut_requested(OSK_TICK)
        wait(lambda:osk_calls[-1][0][-1]=="boolean:true")
        assert osk_calls[-1][1]=="Термінал"
        sway.workspace,sway.focus="дім",1
        # Use the actual Settings navigation.
        root.setProperty("screenName","settings")
        wait(lambda:named("settingRow-volume") and not controller.busy)
        tap("settingRow-volume",80)
        wait(lambda:named("volumeSlider") and not controller.busy)
        assert not controller.desktopError
        slider=one("volumeSlider")
        assert slider.height()>=44
        tap("volumeSlider",slider.width()-5)
        wait(lambda:controller.volume==16 and not controller.busy)
        assert commands()==[["volume","16"]]
        fail.touch()
        tap("volumeSlider",3)
        wait(lambda:not controller.busy and bool(controller.desktopError))
        assert controller.volume==16 and volume.read_text()=="16"
        assert commands()[-1]==["volume","0"]
        fail.unlink()
        gesture=one("statusGestureTarget")
        # Кнопок «‹ Назад» і «Закрити» немає; крихти не перетинаються з жестом шторки.
        assert not named("settingsBack") and not named("settingsClose")
        crumbs=one("settingsCrumbs")
        assert gesture.y()+gesture.height() <= crumbs.mapToScene(QPointF()).y()
        tap_point(700,20)
        assert one("quickShade").hasActiveFocus()
        assert not one("settingsPanel").isEnabled()
        sample(16,6,"open")
        assert one("powerMenu").hasActiveFocus()
        escape()
        assert not named("powerMenu") and one("quickShade").hasActiveFocus()
        escape()
        assert not named("quickShade") and one("settingsPanel").hasActiveFocus()
        sample(16,7,"open")
        tap("powerMenu-cancel")
        assert one("settingsPanel").hasActiveFocus()
        escape()
        wait(lambda:named("settingRow-volume") and not controller.busy)
        tap("settingRow-volume",80)
        wait(lambda:named("volumeSlider") and not controller.busy)
        tap("volumeSlider",5)
        wait(lambda:controller.volume==0 and not controller.busy)
        assert commands()[-1]==["volume","0"]
        back()
        wait(lambda:named("settingRow-status") and not controller.busy)
        tap("settingRow-status",80)
        wait(lambda:named("settingToggle-volume") and not controller.busy)
        for key in ("volume","bluetooth","wifi","percent"):
            tap("settingToggle-"+key)
        assert len(saves)==4 and saves[-1]==dict.fromkeys(DEFAULT_ICONS,False)
        for name in ("statusSoundTarget","statusBluetoothTarget","statusWifiTarget","batteryLabel"):
            assert not named(name),name
        wait(lambda:named("batteryFrame") and named("statusClock"))
        back();wait(lambda:named("settingRow-status") and not controller.busy)
        back()
        wait(lambda:root.property("screenName")=="home")
        launch_worker.submit(lambda:None).result(2)
        assert osk_calls[-1][0][-1]=="boolean:false"
        # Power protocol: default cancel, wrap, duplicate, close, stale.
        before=commands()
        sample(0,7,"open");assert not named("powerMenu")
        sample(0,11,"confirm");assert not named("powerMenu")
        sway.workspace,sway.focus="Термінал",42
        launch_worker.submit(lambda:None).result(2)
        osk_calls.clear()
        sample(0,12,"open");wait(lambda:bool(named("powerMenu")))
        wait(lambda:len(osk_calls)==1)
        argv,workspace,worker_id=osk_calls[0]
        assert argv[-2:]==["sm.puri.OSK0.SetVisible","boolean:false"]
        assert workspace==sway.workspace=="дім" and worker_id!=threading.get_ident()
        dock=one("shellDock")
        def check_power_backdrop():
            QTest.qWait(20)
            backdrop=one("powerBackdrop")
            assert (backdrop.width(),backdrop.height())==(768,1024)
            assert backdrop.property("color").alphaF()>=.5
        check_power_backdrop()
        assert not dock.isEnabled()
        assert one("powerMenu").parentItem().z()>dock.z()
        assert one("powerTitle").property("font").pixelSize()==22
        theme=next(o for o in root.findChildren(QObject) if o.metaObject().indexOfProperty("dangerSoft")>=0)
        power_colors={"poweroff":"danger","reboot":"ink","cancel":"inkMuted"}
        for tone in ("night","day"):
            root.setProperty("live",{**live,"tone":tone})
            QTest.qWait(250)
            for action,token in power_colors.items():
                button=one("powerMenu-"+action)
                assert button.property("textColor")==theme.property(token)
                assert button.width()>=44 and button.height()>=44
                assert any(item.property("text")==button.property("label") and
                           item.property("font").pixelSize()==16 for item in items(button))
            assert one("powerMenu-poweroff").property("color")==theme.property("dangerSoft")
            check_power_backdrop()
        root.setProperty("live",live)
        assert controller.menuSelected==2
        QTest.keyClick(view,Qt.Key.Key_Super_L)
        assert controller.menuOpen and controller.menuSelected==2
        selection=one("powerSelection-cancel")
        assert selection.property("color").alpha()==0
        sample(0,13,"up");assert controller.menuSelected==1
        selection=one("powerSelection-reboot")
        assert selection.property("color").alpha()==0
        assert not named("powerSelection-cancel")
        sample(0,13,"up");assert controller.menuSelected==1
        sample(0,14,"down");assert controller.menuSelected==2
        sample(0,15,"close");assert not controller.menuOpen
        wait(lambda:sway.workspace=="Термінал" and sway.focus==42)
        assert commands()==before
        assert len(osk_calls)==1 and dock.isEnabled() and dock.opacity()==1
        sample(0,16,"open");wait(lambda:bool(named("powerMenu")))
        wait(lambda:sway.workspace=="дім")
        tap("powerMenu-cancel")
        assert not controller.menuOpen and commands()==before
        wait(lambda:sway.workspace=="Термінал" and sway.focus==42)
        assert sway.commands==['workspace --no-auto-back-and-forth "дім"','workspace --no-auto-back-and-forth "Термінал"',
            '[con_id=42] focus']*2

        root.setProperty("screenName","apps")
        wait(lambda:bool(named("appTile")))
        apps_tiles=named("appTile")
        assert apps_tiles and all(tile.isEnabled() for tile in apps_tiles)
        tap_point(700,20)
        assert named("quickShade") and all(not tile.isEnabled() for tile in apps_tiles)
        escape()
        assert not named("quickShade") and all(tile.isEnabled() for tile in apps_tiles)
        sample(0,17,"open")
        wait(lambda:sway.workspace=="дім")
        assert not one("dockMenuTile").isEnabled()
        check_power_backdrop()
        tap("dockToggle")
        # The tap lands outside the card: it closes the menu and never reaches the Dock.
        assert root.property("screenName")=="apps" and not controller.menuOpen
        wait(lambda:sway.workspace=="Термінал" and sway.focus==42)
        sample(0,18,"open")
        wait(lambda:sway.workspace=="дім")
        assert controller.menuOpen and all(not tile.isEnabled() for tile in apps_tiles)
        # Another workspace takes focus while the overlay is open.
        sway.workspace,sway.focus="Термінал",43
        sample(0,19,"open")
        wait(lambda:sway.workspace=="дім")
        assert controller._menu_timer.isActive() and controller._menu_timer.interval()==20000
        controller._menu_timer.start(30)
        wait(lambda:not controller.menuOpen and sway.workspace=="Термінал" and sway.focus==42)
        assert one("dockMenuTile").isEnabled()
        assert all(tile.isEnabled() for tile in apps_tiles)
        controller._menu_timer.setInterval(20000)

        sample(0,20,"open")
        wait(lambda:sway.workspace=="дім")
        sway.terminal_windows=()
        tap("powerMenu-cancel")
        launch_worker.submit(lambda:None).result(2)
        assert not controller.menuOpen and sway.workspace=="дім"
        sway.terminal_windows=(42,43)

        # A physical reboot confirm keeps the same overlay, including on failure.
        sway.workspace,sway.focus="Термінал",42
        sample(0,21,"open");fail.touch()
        original=one("powerMenu")
        sample(0,22,"up")
        visibility=[]
        controller.desktopChanged.connect(lambda:visibility.append(controller.menuOpen))
        sample(0,23,"confirm")
        wait(lambda:not controller.busy and bool(controller.menuError) and sway.workspace=="дім")
        assert commands()==before+[["power","reboot"]]
        assert controller.menuOpen and not controller.menuRunning
        assert one("powerMenu") is original and visibility and all(visibility)
        fail.unlink()
        sample(0,24,"close")
        wait(lambda:sway.focus==42)
        tap_point(700,20)
        radio.release=threading.Event()
        tap("shadeTile-wifi")
        wait(lambda:radio.entered.is_set() and controller.busy)
        sample(0,25,"open")
        original=one("powerMenu")
        visibility.clear()
        sample(0,26,"down" if power_action=="poweroff" else "up")
        assert controller.menuSelected==(0 if power_action=="poweroff" else 1)
        sample(0,27,"confirm")
        expected=before+[["power","reboot"],["power",power_action]]
        wait(lambda:controller._menu_future is None and commands()==expected and sway.workspace=="дім")
        watchdog=controller._menu_watchdog
        assert watchdog.isActive() and watchdog.isSingleShot() and watchdog.interval()==30000
        assert not controller._menu_timer.isActive()
        assert one("powerMenu") is original and visibility and all(visibility)
        assert any(item.property("text")=="Виконую…" for item in items(original))
        assert not one("powerMenu-"+power_action).isEnabled()
        sample(0,27,"confirm")
        sample(0,28,"confirm")
        sway.workspace,sway.focus="Термінал",43
        sample(0,29,"open")
        wait(lambda:sway.workspace=="дім")
        assert one("powerMenu") is original and commands()==expected
        assert observer.launcher.power_menu_active

        # The fixture accepts the request and leaves the shell running.
        watchdog.start(30)
        wait(lambda:not controller.menuRunning)
        error="Вимкнення не відбулося" if power_action=="poweroff" else "Перезапуск не відбувся"
        assert controller.menuError==error
        assert any(item.property("text")==error for item in items(original))
        assert not watchdog.isActive()
        assert controller._menu_timer.isActive() and controller._menu_timer.interval()==20000
        assert one("powerMenu") is original and all(visibility)
        assert not one("dockMenuTile").isEnabled() and observer.launcher.power_menu_active
        assert one("powerMenu-cancel").isEnabled()
        tap("powerMenu-cancel")
        wait(lambda:not observer.launcher.power_menu_active and sway.focus==42)
        assert not controller.menuOpen and one("dockMenuTile").isEnabled()
        assert named("quickShade") and all(not tile.isEnabled() for tile in apps_tiles)
        escape()
        assert not named("quickShade")
        assert all(tile.isEnabled() for tile in apps_tiles) and commands()==expected

        radio.release.set()
        root.setProperty("homeWorkspace",False)
        root.setProperty("shadeOpen",True)
        observer.shortcut_requested(SHELL_BACK)
        wait(lambda:sway.workspace=="дім" and root.property("screenName")=="home")
        assert not named("quickShade") and commands()==expected
        root.setProperty("homeWorkspace",True)
        launch_worker.submit(lambda:None).result(2)
        before_back=list(sway.commands),len(osk_calls)
        observer.shortcut_requested(SHELL_BACK)
        launch_worker.submit(lambda:None).result(2)
        assert (sway.commands,len(osk_calls))==before_back

        sway.workspace,sway.focus="Термінал",42
        sample(0,30,"open")
        wait(lambda:sway.workspace=="дім")
        observer.shortcut_requested(SHELL_BACK)
        launch_worker.submit(lambda:None).result(2)
        assert sway.workspace=="дім" and not observer.launcher.power_menu_active
        assert not controller.menuOpen and commands()==expected

        watchdog.setInterval(30000)
        sample(0,31,"open")
        controller.menuAction(power_action)
        wait(watchdog.isActive)
        observer.shortcut_requested(SHELL_BACK)
        assert not controller.menuOpen and controller.menuRunning and watchdog.isActive()
        assert commands()==expected+[["power",power_action]]
        controller.stop()
        assert not watchdog.isActive()
        assert not warnings,warnings
        print("PASS real QML: shade tap/swipe/outside/back, shared radios, volume CLI and failure rollback, status prefs, power event/touch gates")
    finally:
        if radio.release is not None:radio.release.set()
        observer.stop()
        launch_worker.shutdown(wait=True,cancel_futures=True)
        controller.stop();view.close()
'''

BT_RETRY_SCRIPT=r'''
import time
from PySide6.QtCore import QCoreApplication
from PySide6.QtTest import QTest
from desktop_runtime import BluetoothReader

class Bus:
    def __init__(self):
        self.attempts = 0
        self.callback = None
        self.reads = 0

    def watch(self, callback):
        self.attempts += 1
        if self.attempts > 1:
            self.callback = callback

    def begin(self, timeout):
        pass

    def managed(self, service):
        self.reads += 1
        return {}

app = QCoreApplication([])
bus = Bus()
reader = BluetoothReader(bus)
reader.start()
assert bus.attempts == 1 and bus.callback is None
assert reader.retry.isActive() and reader.retry.interval() == 30000
reader.retry.start(20)
deadline = time.monotonic() + 2
while bus.callback is None and time.monotonic() < deadline:
    QTest.qWait(10)
reader.retry.stop()
assert bus.callback is not None and bus.reads == 1
'''

class DesktopQmlTests(unittest.TestCase):
    def test_actual_desktop_interactions(self):
        for action in ("poweroff","reboot"):
            with self.subTest(action=action):
                result=subprocess.run([sys.executable,"-c",SCRIPT,action],cwd=SHELL,
                  env={**os.environ,"QT_QPA_PLATFORM":"offscreen","QT_QUICK_BACKEND":"software",
                       "QT_SCALE_FACTOR":"1","QML_DISABLE_DISK_CACHE":"1","PYTHONDONTWRITEBYTECODE":"1"},
                  capture_output=True,text=True,timeout=60)
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                self.assertNotIn(".qml:",result.stderr)

    def test_bluetooth_retry_timer_reestablishes_subscription_without_read(self):
        result=subprocess.run([sys.executable,"-c",BT_RETRY_SCRIPT],cwd=SHELL,
          env={**os.environ,"PYTHONDONTWRITEBYTECODE":"1"},capture_output=True,text=True,timeout=10)
        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
