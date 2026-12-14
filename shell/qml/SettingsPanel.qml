// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: panel
    objectName: "settingsPanel"
    width: 768; height: availableHeight
    property real availableHeight:1024
    property var keyboardController:null
    readonly property var keyboardBridge:keyboardController?keyboardController.bridge:null
    property bool secretVisible:false
    required property var settings
    required property var theme
    property var controller: null
    property var programController: null
    property string initialPage: "root"
    property string page: initialPage
    property string wifiDetailId:""
    property string wifiGroupId:""
    readonly property var wifiGroup: (snapshot.wifi.savedGroups||[]).find(g=>g.id===wifiGroupId)||null
    readonly property var wifiDetail: snapshot.wifi.saved.concat(snapshot.wifi.networks).find(n=>n.id===wifiDetailId)||null
    property var manager: null
    property string initialApp: ""
    property var iconSources: ({})
    property real renderScale: 1
    signal openApp(string appId)
    signal closeRequested()
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    readonly property string typeface: settings.font
    readonly property var emptyData: ({
        radio:{airplane:false,airplaneAvailable:false,wifi:false,wifiAvailable:false,wifiHard:false,bluetooth:false,bluetoothAvailable:false,bluetoothHard:false},
        wifi:{available:false,message:"NetworkManager не запущено; мережами керує система",networks:[],saved:[],current:"Невідомо",ip:""},
        bluetooth:{available:false,powered:false,discovering:false,devices:[]},
        power:{available:false,mode:"",kernel:"",kernels:[]}
    })
    readonly property var snapshot: controller ? controller.data : emptyData
    readonly property bool busy: controller ? controller.busy : false
    readonly property var dialog: controller ? controller.dialog : ({})
    readonly property bool modal: !!dialog.source
    readonly property var calibration: controller ? controller.calibration : null
    readonly property bool chargeLocked: !!calibration && calibration.locked
    readonly property var titles: ({root:"Налаштування",wifi:"Wi-Fi",bluetooth:"Bluetooth",power:"Живлення",battery:"Акумулятор",calibration:"Калібрування батареї",shutdown:"Вимкнення",advanced:"Додатково",volume:controller && controller.audioEnabled ? "Звук" : "Гучність",status:"Смуга стану",gestures:"Жести",programs:"Програми",datetime:"Дата й час",keyboard:"Клавіатура",vault:"Паролі й ключі",wifiDetail:"Відомості про мережу",wifiProfiles:"Профілі мережі"})
    function navigate(target) {
        if (!titles[target] || modal || (target==="vault" && page==="vault")) return
        if (target==="vault" && (!programController || !programController.openVaultSection())) return
        if (page==="vault") {
            keyboardHideRequested()
            if (programController) programController.closeVaultSection()
        }
        if (page==="datetime") { keyboardHideRequested() }
        // Explicit deactivation destroys the old page, including delegates.
        pageLoader.active=false
        page=target
        if (controller) controller.openPage(target==="wifiDetail"||target==="wifiProfiles"?"wifi":target)
        if(target!=="wifiDetail")wifiDetailId=""
        if(target!=="wifiDetail"&&target!=="wifiProfiles")wifiGroupId=""
        if (manager) manager.visible(target==="programs")
        pageLoader.active=true
        panel.forceActiveFocus()
    }
    function manage(appId) {
        if (page!=="programs") navigate("programs")
        if (manager) manager.select(appId)
    }
    function back() {
        if (keyboardController && keyboardController.opened) {keyboardController.hide();return}
        if (page==="programs" && manager) {
            if (manager.destructiveBusy) return
            if (manager.confirmation.kind) {manager.cancel();return}
            if (manager.selected.app_id) {manager.select("");return}
        }
        if (secretHold.opened) { secretHold.dismiss(); return }
        if (modal) { answer(false); return }
        if (page==="vault" && pageLoader.item && pageLoader.item.back()) return
        if (page==="root") closeRequested()
        else navigate(page==="wifiDetail" ? (wifiGroupId?"wifiProfiles":"wifi") : page==="wifiProfiles" ? "wifi" : page==="calibration" ? "battery" : page==="advanced" ? "shutdown" : page==="battery" || page==="shutdown" ? "power" : "root")
    }
    function restoreFocus() {
        if (!panel.enabled) return
        // A dialog opening or restored focus is not a request for a keyboard.
        panel.forceActiveFocus()
    }
    function answer(accepted) {
        const value=accepted ? secret.text : ""
        keyboardHideRequested()
        secretVisible=false
        secret.text=""
        if (controller) controller.respond(accepted,value)
        panel.restoreFocus()
    }
    function action(entry) {
        if (entry.action==="page") { navigate(entry.target); return }
        if(entry.action==="wifiProfiles"){wifiGroupId=entry.detailId||entry.id;navigate("wifiProfiles");return}
        if (!controller) return
        switch (entry.action) {
        case "externalKeyboard": controller.setExternalKeyboard(entry.mode); break
        case "charge": controller.charge(entry.id); break
        case "power": controller.preparePower(entry.id,""); break
        case "kernel": controller.preparePower("kernel",entry.id); break
        case "wifiConnect": controller.wifiConnect(entry.id); break
        case "wifiConnectSaved": controller.wifiConnectSaved(entry.id,entry.uuid||""); break
        case "wifiForget": controller.wifiForget(entry.id,entry.uuid||""); break
        case "wifiScan": controller.wifiScan(); break
        case "btScan": controller.bluetoothScan(!snapshot.bluetooth.discovering); break
        case "btAction": controller.bluetoothAction(entry.operation,entry.id); break
        }
    }
    function toggle(entry,value) {
        if (panel.page==="keyboard") {if(keyboardBridge)keyboardBridge.setLanguage(entry.id,value);return}
        if (!controller) return
        if (panel.page==="status") controller.setIcon(entry.id,value)
        else if (panel.page==="gestures") controller.setGesture(entry.id,value)
        else if (entry.id==="perm") controller.charge(value?"perm":"default")
        else if (entry.id==="networkAuto") controller.wifiAuto(entry.profileId,entry.profileUuid,value)
        else if (entry.id==="adapter") controller.bluetoothPower(value)
        else controller.radioToggle(entry.id,value)
    }
    function extra(entry) {
        if(entry.profileGroup){wifiGroupId=entry.detailId||entry.id;navigate("wifiProfiles");return}
        if(entry.info){wifiDetailId=entry.detailId||entry.id;navigate("wifiDetail");return}
        if (controller && entry.extra==="Забути") controller.bluetoothAction("forget",entry.id)
    }
    function group(rows,title) { return {title:title || "",rows:rows} }
    function radioRow(id,label,detail,target) {
        const r=snapshot.radio
        return {id:id,label:label,icon:page==="root"?id:"",detail:detail || "",toggle:!!r[id],
                toggleEnabled:!!r[id+"Available"] && !r[id+"Hard"],
                action:target?"page":"",target:target || "",chevron:!!target}
    }
    function frequencyLabel(f){
        const band=f>=2400&&f<=2500?"2,4 ГГц":f>=4900&&f<5925?"5 ГГц":f>=5925&&f<=7125?"6 ГГц":""
        return f?(band?band+" · ":"")+String(f)+" МГц":"Невідомо"
    }
    function groupsForPage() {
        const w=snapshot.wifi, b=snapshot.bluetooth, p=snapshot.power
        if (page==="root") return [
            group([radioRow("airplane","Авіарежим"),
                   radioRow("wifi","Wi-Fi",snapshot.radio.wifiHard?"Апаратно заблоковано":"","wifi"),
                   radioRow("bluetooth","Bluetooth",snapshot.radio.bluetoothHard?"Апаратно заблоковано":"","bluetooth")]),
            group([{id:"power",icon:"power",label:"Живлення",action:"page",target:"power",chevron:true},
                   {id:"programs",icon:"programs",label:"Програми",action:"page",target:"programs",chevron:true},
                   {id:"datetime",icon:"datetime",label:"Дата й час",action:"page",target:"datetime",chevron:true},
                    {id:"keyboard",icon:"keyboard",label:"Клавіатура",action:"page",target:"keyboard",chevron:true}]),
            group([{id:"vault",label:"Паролі й ключі",icon:"lock",action:"page",target:"vault",chevron:true,enabled:!!programController}]),
            group([{id:"volume",icon:"volume",label:controller && controller.audioEnabled ? "Звук" : "Гучність",action:"page",target:"volume",chevron:true},
                   {id:"status",icon:"status",label:"Смуга стану",action:"page",target:"status",chevron:true},
                   {id:"gestures",icon:"gestures",label:"Жести",action:"page",target:"gestures",chevron:true}])]
        if (page==="keyboard") {
            const enabled=keyboardBridge?keyboardBridge.enabledLanguages:[]
            const selected=snapshot.externalKeyboard||"squeekboard"
            const active=snapshot.externalKeyboardActive||"squeekboard"
            const choices=[{id:"external-sklo",label:"SKLO",mode:"sklo"},
                           {id:"external-squeekboard",label:"Squeekboard",mode:"squeekboard"}]
            return [group(choices.map(n=>({id:n.id,label:n.label,mode:n.mode,action:"externalKeyboard",
                       selected:selected===n.mode,enabled:!!snapshot.externalKeyboardAvailable,
                       detail:active===n.mode?"Поточний сеанс":selected===n.mode?"Після перезапуску оболонки":""})).concat([
                       {id:"external-keyboard-restart",label:"Діє після перезапуску оболонки (усього сеансу sway)"}]),
                       "Клавіатура для програм"),
                group([{id:"uk",label:"Українська"},{id:"en",label:"English"},{id:"de",label:"Deutsch"},{id:"ru",label:"Русский"}].map(
                n=>({id:n.id,label:n.label,toggle:enabled.includes(n.id),toggleEnabled:!!keyboardBridge&&(!enabled.includes(n.id)||enabled.length>1)})),
                "Мови клавіатури · щонайменше одна")]
        }
        if (page==="wifi") {
            const active=w.networks.find(n=>n.connected)
            let groups=[group([radioRow("wifi","Wi-Fi",snapshot.radio.wifiHard?"Апаратно заблоковано":""),
                       {id:"current",label:"Поточна мережа",detail:w.current+(w.currentFrequency?" · "+w.currentFrequency:active?(" · "+frequencyLabel(active.frequency)):"")+(w.ip?" · IP "+w.ip:""),info:!!active,detailId:active?(active.savedId||active.id):""}])]
            if (!w.available) return groups.concat([group([{id:"unavailable",label:w.message}])])
            groups.push(group([{id:"scan",label:"Оновити список",action:"wifiScan",enabled:snapshot.radio.wifi}]))
            const available = w.networks.filter(n=>!n.connected)
            const saved = w.saved.filter(n=>!n.connected)
            groups.push(group(available.length ? available.map(n=>({id:n.id,label:n.label,
                detail:(n.connected?"Під’єднано · ":"")+n.strength+" % · "+(n.secure?"Захищена":"Відкрита"),
                info:!!n.saved||!!n.connected,profileGroup:!!n.profileGroupId,detailId:n.profileGroupId||n.savedId||n.id,
                action:n.profileGroupId?"wifiProfiles":"wifiConnect",chevron:!n.connected,enabled:!n.connected && n.connectable!==false && snapshot.radio.wifi})) :
                [{id:"none",label:"Мереж не знайдено"}],"Доступні мережі"))
            const groupsSaved=w.savedGroups
            const rows=groupsSaved?groupsSaved.filter(g=>g.profileIds.length>1||!g.connected).map(g=>{
                if(g.profileIds.length>1)return {id:g.id,label:g.label,detail:g.detail,info:true,profileGroup:true,
                                               action:"wifiProfiles",chevron:true}
                const n=w.saved.find(p=>p.id===g.profileIds[0])
                return {id:n.id,uuid:n.uuid||"",label:n.label,detail:g.detail,info:true,apId:n.apId||"",
                        action:n.apId?"wifiConnectSaved":"",enabled:!!n.uuid&&!!n.apId&&!n.connected&&snapshot.radio.wifi}
            }):saved.map(n=>({id:n.id,uuid:n.uuid||"",label:n.label,detail:"Збережено",info:true,apId:n.apId||"",
                              action:n.apId?"wifiConnectSaved":"",enabled:!!n.uuid&&!!n.apId&&snapshot.radio.wifi}))
            groups.push(group(rows.length?rows:[{id:"noneSaved",label:"Немає збережених мереж"}],"Збережені мережі"))
            return groups
        }
        if(page==="wifiProfiles"){
            const g=wifiGroup
            if(!g)return [group([{id:"missingNetwork",label:"Мережа більше не доступна"}])]
            const profiles=g.profileIds.map(id=>w.saved.find(p=>p.id===id)).filter(p=>!!p)
            return [group(profiles.map(p=>({id:p.id,uuid:p.uuid||"",label:p.profileName||p.label,
                detail:(p.connected?"Під’єднано · ":"")+p.bandLabel+" · пріоритет "+p.priority,
                info:true,action:p.apId&&!p.connected?"wifiConnectSaved":"",
                enabled:!!p.uuid&&!!p.apId&&!p.connected&&snapshot.radio.wifi})),g.label)]
        }
        if(page==="wifiDetail"){
            const n=wifiDetail
            if(!n)return [group([{id:"missingNetwork",label:"Мережа більше не доступна"}])]
            const saved=w.saved.find(p=>p.id===n.id||p.id===n.savedId)
            const frequency=frequencyLabel(n.frequency)
            const known=v=>v===undefined||v===null||v===""?"Невідомо":String(v)
            const strength=n.activeStrength===undefined?n.strength:n.activeStrength
            return [group([{id:"networkName",label:n.label,detail:n.connected?"Під’єднано":saved||n.saved?"Збережено":"Не під’єднано"},
                {id:"networkSignal",label:"Рівень сигналу",detail:strength===undefined?"Невідомо":strength+" %"},
                {id:"networkFrequency",label:"Частота",detail:frequency},
                {id:"networkSecurity",label:"Безпека",detail:known(n.protection)},
                {id:"networkIP",label:"IP-адреса (IPv4)",detail:known(n.ip)},
                {id:"networkGateway",label:"Шлюз",detail:known(n.gateway)},
                {id:"networkDNS",label:"DNS",detail:known(n.dns)},
                {id:"networkMAC",label:"MAC пристрою",detail:known(n.mac)},
                {id:"networkBSSID",label:"MAC точки доступу",detail:known(n.bssid)},
                {id:"networkAuto",label:"Підключатися автоматично",profileId:saved?saved.id:"",profileUuid:saved&&saved.uuid?saved.uuid:"",
                 detail:saved&&saved.canAuto?"":n.autoconnect===undefined?"Невідомо":"Лише перегляд",
                 toggle:saved&&saved.autoconnect!==undefined?saved.autoconnect:undefined,
                 toggleEnabled:!!saved&&!!saved.canAuto}]),
                ...(saved?[group([{id:saved.id,uuid:saved.uuid||"",label:"Забути цю мережу",action:"wifiForget",danger:true,enabled:!!saved.uuid}])]:[])]
        }
        if (page==="bluetooth") {
            let groups=[group([radioRow("bluetooth","Bluetooth",snapshot.radio.bluetoothHard?"Апаратно заблоковано":"")])]
            if (!b.available) return groups.concat([group([{id:"unavailable",label:"Служба Bluetooth недоступна"}])])
            groups.push(group([{id:"adapter",label:"Адаптер Bluetooth",toggle:b.powered,toggleEnabled:snapshot.radio.bluetooth},
                {id:"scan",label:b.discovering?"Зупинити пошук":"Пошук пристроїв",action:"btScan",enabled:b.powered}]))
            const paired=b.devices.filter(d=>d.paired)
            const other=b.devices.filter(d=>!d.paired)
            groups.push(group(paired.length?paired.map(d=>({id:d.id,label:d.label,
                detail:d.connected?"Під’єднано · Від’єднати":"Спарено · Під’єднати",
                action:"btAction",operation:d.connected?"disconnect":"connect",extra:"Забути",enabled:b.powered})):
                [{id:"none",label:"Немає спарених пристроїв"}],"Мої пристрої"))
            groups.push(group(other.length?other.map(d=>({id:d.id,label:d.label,detail:"Спарити",
                action:"btAction",operation:"pair",chevron:true,enabled:b.powered})):
                [{id:"other",label:"Немає знайдених пристроїв"}],"Інші пристрої"))
            return groups
        }
        if (page==="status") {
            const icons=controller ? controller.icons : ({volume:true,bluetooth:true,wifi:true,percent:true})
            return [group([{id:"volume",label:"Гучність"},{id:"bluetooth",label:"Bluetooth"},
                           {id:"wifi",label:"Wi-Fi"},{id:"percent",label:"Відсоток батареї"}].map(
                n=>({id:n.id,label:n.label,toggle:icons[n.id],toggleEnabled:!!controller})))]
        }
        if (page==="gestures") {
            const values=controller ? controller.gestures : ({tap2:true,swipe3_left:false,swipe3_right:false,swipe4_up:false})
            return [group([
                {id:"tap2",label:"Дотик двома пальцями",detail:"Правий клік"},
                {id:"swipe3_left",label:"Три пальці вліво",detail:"Наступна програма"},
                {id:"swipe3_right",label:"Три пальці вправо",detail:"Попередня програма"},
                {id:"swipe4_up",label:"Чотири пальці вгору",detail:"Додому"}
            ].map(n=>({id:n.id,label:n.label,detail:n.detail,toggle:values[n.id],toggleEnabled:!!controller})))]
        }
        if (page==="power") return [group([
            {id:"battery",label:"Акумулятор",action:"page",target:"battery",chevron:true},
            {id:"shutdown",label:"Вимкнення",action:"page",target:"shutdown",chevron:true},
            {id:"perm",label:"Постійно на зарядці",toggle:p.mode==="perm",toggleEnabled:p.available && !panel.chargeLocked}])]
        if (page==="battery") {
            let modes=controller?controller.modes:[]
            const d=panel.calibration ? panel.calibration.data : null
            const known=d && d.available
            const last=d && d.last ? new Date(d.last) : null
            return [group([
                {id:"health",label:known ? "Здоров’я батареї: "+d.health+" %" : "Здоров’я батареї: невідомо",
                 detail:known ? d.full+" із "+d.design+" мА·год" : "Дані датчика недоступні"},
                {id:"cycles",label:"Циклів заряджання",detail:known ? String(d.cycles) : "Невідомо"},
                {id:"capacityExplanation",label:known ? "Як склянка: зараз вміщує приблизно "+d.health+" % від нової." : "Ємність оцінює датчик, не сама оболонка."},
                {id:"lastCalibration",label:"Останнє калібрування",detail:last && !isNaN(last.getTime()) ? last.toLocaleDateString(Qt.locale("uk_UA")) : "Немає запису"},
                {id:"calibration",label:"Калібрування батареї",detail:panel.chargeLocked ? "Є незавершена процедура або перевірка" : "Покроковий майстер",action:"page",target:"calibration",chevron:true}
            ],"Здоров’я батареї"),
            group(modes.length?modes.map(m=>({id:m.id,label:m.label,selected:p.mode===m.id,
                action:"charge",enabled:p.available && !panel.chargeLocked})):
                [{id:"unavailable",label:"Помічник живлення недоступний"}],"Режим зарядки")]
        }
        if (page==="shutdown") return [
            group([{id:"poweroff",label:"Вимкнути",action:"power",danger:true,enabled:p.available},
                {id:"reboot",label:"Перезапустити",action:"power",enabled:p.available},
                {id:"advanced",label:"Додатково",action:"page",target:"advanced",chevron:true}])]
        if (page==="advanced") return [
            group([{id:"reboot-full",label:"Повний перезапуск",action:"power",danger:true,enabled:p.available},
                {id:"firmware",label:"UEFI",action:"power",enabled:p.available}],
                "Лише планово. Може зависнути після сну. Тоді утримуйте живлення + гучність− 20 с."),
            group(p.kernels.length?p.kernels.map(k=>({id:k.id,label:k.label,action:"kernel",chevron:true,enabled:p.available})):
                [{id:"none",label:"Варіанти ядер недоступні"}],"Інше ядро (разово)"),
            group([{id:"currentKernel",label:"Зараз: "+(p.kernel||"Невідомо")}])]
        return []
    }
    Component.onCompleted: {
        if (page==="vault" && (!programController || !programController.openVaultSection())) page="root"
        if (controller) controller.openPage(page)
        if (manager && page==="programs") {manager.visible(true);if(initialApp)manager.select(initialApp)}
        panel.forceActiveFocus()
    }
    Component.onDestruction: {
        if (page==="vault" && programController) programController.closeVaultSection()
        if (manager) manager.visible(false)
        if (controller) controller.closePage()
    }
    Keys.onPressed: function(event) {
        if (event.key===Qt.Key_Back || event.key===Qt.Key_Escape) {
            panel.back();event.accepted=true
        }
    }
    Rectangle { anchors.fill: parent; color: panel.theme.colorFor("backdrop") }
    SettingButton {
        objectName: "settingsBack"
        x: 24; y: panel.theme.touchTarget
        theme: panel.theme; typeface: panel.typeface
        label: "‹ Назад"; visible: panel.page!=="root"
        onClicked: panel.back()
    }
    SettingButton {
        objectName: "settingsClose"
        anchors.right: parent.right; anchors.rightMargin: 24; y: panel.theme.touchTarget
        theme: panel.theme; typeface: panel.typeface; label: "Закрити"
        onClicked: { if (panel.modal) panel.answer(false); panel.closeRequested() }
    }
    SettingText {
        x: 24; y: 96; width: 720; height: 44
        theme: panel.theme; typeface: panel.typeface
        metric: theme.typeScale.largeTitle; text: panel.titles[panel.page]
    }
    SettingText {
        objectName: "settingsError"
        visible: panel.page!=="vault"
        x: 24; y: 142; width: 680; height: 44
        theme: panel.theme; typeface: panel.typeface
        metric: theme.typeScale.footnote; role: "muted"
        text: {
            if(panel.page==="keyboard")return [panel.snapshot.externalKeyboardError||"",panel.keyboardBridge?panel.keyboardBridge.error:""].filter(Boolean).join("\n")
            if (!panel.controller) return ""
            if (panel.page==="calibration") return ""
            if ((panel.page==="battery" || panel.page==="power") && panel.calibration)
                return panel.calibration.data.powerError
            if (panel.page==="gestures") return panel.controller.gestureError
            if (panel.page==="volume" && panel.controller.audioEnabled) return panel.controller.audioError
            if (panel.page==="volume" || panel.page==="status") return panel.controller.desktopError
            const radioError = ["root","wifi","wifiDetail","bluetooth"].includes(panel.page) ? panel.controller.radioError : ""
            return [radioError,panel.controller.error].filter(Boolean).join("\n")
        }
    }
    Loader {
        x: 712; y: 150; width: 24; height: 24
        active: panel.busy && panel.page!=="vault"
        sourceComponent: Component { WaitIndicator { theme: panel.theme } }
    }
    Loader {
        id: pageLoader
        objectName: "settingsPageLoader"
        x: 24; y: panel.page==="vault" ? 145 : 190; width: 720; height: Math.max(120,panel.height-y-20)
        sourceComponent: panel.page==="vault" ? (panel.programController && panel.programController.vaultSectionActive ? vaultComponent : null) : panel.page==="volume" ? volumeComponent : panel.page==="calibration" ? calibrationComponent : panel.page==="programs" ? appsComponent : panel.page==="datetime" ? timeComponent : listComponent
    }
    Component {
        id: vaultComponent
        VaultProgram {
            theme:panel.theme;typeface:panel.typeface;controller:panel.programController.vault
            onKeyboardRequested:function(f,p,e,t){panel.keyboardRequested(f,p,e,t)}
            onKeyboardHideRequested:panel.keyboardHideRequested()
        }
    }
    Component {
        id: calibrationComponent
        BatteryCalibration {
            theme: panel.theme; typeface: panel.typeface
            controller: panel.calibration
            settingsBusy: panel.busy || panel.modal
            onCommand: function(action) { if (panel.controller) panel.controller.calibrationCommand(action) }
        }
    }
    Component {
        id: appsComponent
        AppsSettings {
            theme:panel.theme;typeface:panel.typeface;manager:panel.manager
            iconSources:panel.iconSources;renderScale:panel.renderScale
            onOpenApp:function(appId){panel.openApp(appId)}
        }
    }
    Component {
        id: timeComponent
        TimeSettings {
            theme:panel.theme;typeface:panel.typeface;controller:panel.controller;blocked:panel.modal
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested:panel.keyboardHideRequested()
        }
    }
    Component {
        id: volumeComponent
        Item {
            VolumeSlider {
                x: 16; y: 16; width: parent.width-32
                theme: panel.theme; typeface: panel.typeface; level: panel.controller ? panel.controller.volume : -1
                muted: !!panel.controller && panel.controller.audioEnabled && panel.controller.muted
                enabled: !!panel.controller && !panel.busy
                onCommitted: function(value) { panel.controller.setVolume(value) }
            }
            Loader {
                active: !!panel.controller && panel.controller.audioEnabled
                x: 16; y: 120; width: parent.width-32; height: parent.height-132
                sourceComponent: Item {
                    SettingButton {
                        objectName: "audioMute"
                        x: 0; y: 0; width: parent.width; height: 56
                        theme: panel.theme; typeface: panel.typeface
                        label: panel.controller.muted ? "Без звуку · увімкнено" : "Без звуку · вимкнено"
                        enabled: panel.controller.volume >= 0
                        Accessible.role: Accessible.CheckBox
                        Accessible.checked: panel.controller.muted
                        onClicked: panel.controller.setMute(!panel.controller.muted)
                    }
                    SettingText {
                        x: 0; y: 76; width: parent.width; height: 42
                        theme: panel.theme; typeface: panel.typeface
                        metric: theme.typeScale.title2; text: "Вихід звуку"
                    }
                    ListView {
                        objectName: "audioOutputList"
                        x: 0; y: 126; width: parent.width; height: parent.height-126
                        clip: true; spacing: 8
                        model: panel.controller.audioOutputs
                        delegate: SettingButton {
                            required property var modelData
                            width: ListView.view ? ListView.view.width : 0; height: 60
                            theme: panel.theme; typeface: panel.typeface
                            label: (panel.controller.audioActive === modelData.name ? "✓  " : "") + modelData.label
                            elide: Text.ElideRight
                            onClicked: panel.controller.setOutput(modelData.name)
                            Accessible.role: Accessible.RadioButton
                            Accessible.checked: panel.controller.audioActive === modelData.name
                        }
                    }
                }
            }
        }
    }
    Component {
        id: listComponent
            SettingsList {
                theme: panel.theme; typeface: panel.typeface
                groups: panel.groupsForPage()
                busy: panel.busy || panel.modal ||
                      (panel.page === "status" && !!panel.controller && panel.controller.iconsPending) ||
                      (panel.page === "gestures" && !!panel.controller && panel.controller.gesturesPending)
                onActivated: function(entry) { panel.action(entry) }
                onToggled: function(entry,value) { panel.toggle(entry,value) }
                onExtraActivated: function(entry) { panel.extra(entry) }
            }
    }
    Rectangle {
        objectName: "settingsDialog"
        visible: panel.modal
        anchors.fill: parent
        color: "#99000000"
        MouseArea { anchors.fill: parent }
        Rectangle {
            x:124; y: Math.max(8,Math.min(290,(panel.height-height)/2)); width:520; height:content.height+48
            radius: panel.theme.cardRadius
            color: panel.theme.colorFor("card")
            border.width: 1; border.color: panel.theme.colorFor("line")
            Column {
                id: content
                x: 24; y: 24; width: parent.width-48; spacing: 16
                SettingText {
                    width: parent.width
                    theme: panel.theme; typeface: panel.typeface; metric: theme.typeScale.headline
                    text: panel.dialog.message || ""
                }
                Rectangle {
                    width: parent.width; height: 48; radius: 12
                    visible: ["password","pin","passkey"].includes(panel.dialog.kind)
                    color: panel.theme.colorFor("accentSoft")
                    border.color: panel.theme.colorFor("line")
                    TextInput {
                        id: secret; property string keyboardPurpose: panel.dialog.kind==="passkey"?"passkey":panel.dialog.kind==="pin"?"pin":"password"; property string keyboardEnter:"Готово"
                        property var keyboardCompanion:eyeButton
                        objectName: "settingsSecret"
                        anchors.fill: parent; anchors.rightMargin:56; padding:12
                        color: panel.theme.colorFor("primary")
                        font.family: panel.typeface; font.pixelSize: 17
                        echoMode: panel.secretVisible ? TextInput.Normal : TextInput.Password
                        // Expose the actual enum comparison inside QML, not just the requested eye state.
                        readonly property bool passwordRevealed: echoMode === TextInput.Normal
                        onEchoModeChanged:if(typeof shellKeyboardBridge!=="undefined"&&shellKeyboardBridge)shellKeyboardBridge.disableIme(secret)
                        Keys.priority:Keys.BeforeItem
                        Keys.onPressed:function(event){
                            const ctrl=!!(event.modifiers&Qt.ControlModifier),shift=!!(event.modifiers&Qt.ShiftModifier)
                            if(ctrl&&[Qt.Key_C,Qt.Key_X,Qt.Key_Insert].includes(event.key)||shift&&event.key===Qt.Key_Delete)event.accepted=true
                        }
                        inputMethodHints: Qt.ImhHiddenText | Qt.ImhSensitiveData | Qt.ImhNoPredictiveText
                        maximumLength: panel.dialog.kind==="passkey" ? 6 : panel.dialog.kind==="pin" ? 16 : 256
                        selectByMouse: true
                        onAccepted: if (secret.text.length > 0) panel.answer(true)
                    }
                    TextHold { id: secretHold; field: secret; host: panel; theme: panel.theme; typeface: panel.typeface; sensitive: true; onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) } }
                    Rectangle {
                        id:eyeButton;objectName:"settingsSecretEye"
                        anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter
                        width:54;height:48;radius:10;color:eyeTap.pressed?panel.theme.colorFor("accentSoft"):"transparent"
                        Canvas {
                            id:eyeCanvas
                            anchors.centerIn:parent;width:30;height:24
                            onPaint:{
                                const ctx=getContext("2d");ctx.clearRect(0,0,width,height)
                                ctx.strokeStyle=panel.theme.colorFor("primary");ctx.lineWidth=2
                                ctx.beginPath();ctx.moveTo(2,12);ctx.quadraticCurveTo(15,-3,28,12)
                                ctx.quadraticCurveTo(15,27,2,12);ctx.stroke()
                                ctx.beginPath();ctx.arc(15,12,4,0,Math.PI*2);ctx.stroke()
                                if(!panel.secretVisible){ctx.beginPath();ctx.moveTo(4,22);ctx.lineTo(26,2);ctx.stroke()}
                            }
                            Connections {target:panel;function onSecretVisibleChanged(){eyeCanvas.requestPaint()}}
                            Connections {target:panel.theme;function onBlendChanged(){eyeCanvas.requestPaint()}}
                        }
                        TapHandler{id:eyeTap;onTapped:panel.secretVisible=!panel.secretVisible}
                        Accessible.role:Accessible.Button
                        Accessible.name:panel.secretVisible?"Приховати пароль":"Показати пароль"
                    }
                }
                Row {
                    width: parent.width; spacing: 16
                    SettingButton {
                        objectName: "settingsCancel"
                        width: (parent.width-16)/2
                        theme: panel.theme; typeface: panel.typeface; label: "Скасувати"
                        onClicked: panel.answer(false)
                    }
                    SettingButton {
                        objectName: "settingsConfirm"
                        width: (parent.width-16)/2
                        theme: panel.theme; typeface: panel.typeface
                        label: panel.dialog.source==="wifi-forget"?"Забути":panel.dialog.kind==="display"?"Готово":"Підтвердити"
                        role:panel.dialog.source==="wifi-forget"?"criticalFill":"accent"
                        filled: true
                        enabled: !["password","pin","passkey"].includes(panel.dialog.kind) || secret.text.length>0
                        onClicked: panel.answer(true)
                    }
                }
            }
        }
    }
    Connections {
        target:panel.keyboardController
        function onOpenedChanged(){if(panel.keyboardController&&!panel.keyboardController.opened)panel.secretVisible=false}
    }
    onDialogChanged: {
        keyboardHideRequested()
        secretVisible=false
        secretHold.dismiss()
        secret.text=""
        panel.restoreFocus()
    }
}
