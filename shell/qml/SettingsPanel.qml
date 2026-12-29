// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: panel
    objectName: "settingsPanel"
    width: 768; height: availableHeight
    property real availableHeight:1024
    property var keyboardController:null
    property var live:({})
    readonly property var keyboardBridge:keyboardController?keyboardController.bridge:null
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
    signal openVaultRequested()
    signal closeRequested()
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    readonly property string typeface: theme.fontFamily
    property alias secretVisible: prompt.secretVisible
    // Локальне підтвердження дій, для яких модель не має власного запиту.
    property var confirmation: null
    property string query: ""
    property string anchor: ""
    property string notice: ""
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
    readonly property var titles: ({root:"Налаштування",wifi:"Wi-Fi",bluetooth:"Bluetooth",power:"Живлення",battery:"Акумулятор",calibration:"Калібрування батареї",shutdown:"Вимкнення",advanced:"Додатково",volume:controller && controller.audioEnabled ? "Звук" : "Гучність",status:"Смуга стану",gestures:"Жести",programs:"Програми",datetime:"Дата й час",keyboard:"Клавіатура",wifiDetail:"Відомості про мережу",wifiProfiles:"Профілі мережі",display:"Екран і тема"})
    function stackFor(name) {
        if (name==="root") return ["root"]
        if (name==="wifiProfiles") return ["root","wifi",name]
        if (name==="wifiDetail") return ["root","wifi"].concat(wifiGroupId?["wifiProfiles",name]:[name])
        if (name==="battery"||name==="shutdown") return ["root","power",name]
        if (name==="calibration") return ["root","power","battery",name]
        if (name==="advanced") return ["root","power","shutdown",name]
        return ["root",name]
    }
    // Будь-який перехід скасовує незавершене підтвердження чи запит.
    function cancelPrompts() {
        confirmation=null
        if (modal) answer(false)
        searchHold.dismiss()
    }
    function navigate(target) {
        if (target==="vault") {
            // «Паролі й ключі» — окрема програма; рядок лише переходить до неї.
            cancelPrompts()
            if (programController) openVaultRequested()
            return
        }
        if (!titles[target]) return
        cancelPrompts()
        keyboardHideRequested()
        scrollTimer.stop(); anchor=""; notice=""
        search.clear()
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
        if (confirmation) { confirmation=null; panel.restoreFocus(); return }
        if (prompt.menuOpen) { prompt.dismissMenu(); return }
        if (searchHold.opened) { searchHold.dismiss(); return }
        if (page==="programs" && manager) {
            if (manager.destructiveBusy) return
            if (manager.confirmation.kind) {manager.cancel();return}
            if (!modal && manager.selected.app_id) {manager.select("");return}
        }
        if (modal) { answer(false); return }
        if (page==="datetime" && pageLoader.item && pageLoader.item.back()) return
        if (page==="root" && query) { search.clear(); panel.forceActiveFocus(); return }
        if (page==="root") closeRequested()
        else { const stack=stackFor(page); navigate(stack[stack.length-2]) }
    }
    function restoreFocus() {
        if (!panel.enabled) return
        // A dialog opening or restored focus is not a request for a keyboard.
        panel.forceActiveFocus()
    }
    function answer(accepted) {
        const value=accepted ? prompt.takeValue() : ""
        keyboardHideRequested()
        prompt.reset()
        if (controller) controller.respond(accepted,value)
        panel.restoreFocus()
    }
    function accept() {
        const asked=confirmation
        confirmation=null
        if (asked && controller) {
            if (asked.kind==="btForget") controller.bluetoothAction("forget",asked.id)
            else controller.calibrationCommand(asked.kind)
        }
        panel.restoreFocus()
    }
    function calibrationAsk(command) {
        if (command==="start") confirmation={kind:command,title:"Почати калібрування?",
            message:"Процедура триває понад добу: повний заряд, розряд до захисного вимкнення й ще один повний заряд. Режим зарядки на цей час зміниться.",accept:"Почати",destructive:false}
        else if (command==="cancel") confirmation={kind:command,title:"Перервати калібрування?",
            message:"Пройдені кроки доведеться почати спочатку. Попередній режим зарядки буде повернуто.",accept:"Перервати",destructive:true}
        else if (controller) controller.calibrationCommand(command)
    }

    // --- Пошук: лише те, що справді є на сторінках цього сеансу. ---
    function searchIndex() {
        const entries=[]
        function add(key,label,target,anchorName,words,when) {
            if (when===false) return
            entries.push({key:key,label:label,target:target,anchor:anchorName,
                          path:stackFor(target).map(n=>titles[n]).join(" › "),words:words||""})
        }
        const r=snapshot.radio
        const sound=!!controller && controller.audioEnabled
        add("airplane","Авіарежим","root","settingRow-airplane","літак літака airplane")
        add("wifi","Wi-Fi","wifi","settingRow-wifi","вайфай бездротова мережа інтернет")
        add("wifiScan","Оновити список мереж Wi-Fi","wifi","settingRow-scan","доступні мережі пошук пароль підключення",r.wifiAvailable)
        add("wifiSaved","Збережені мережі","wifi","settingRow-scan","забути мережу профілі автопідключення ip dns mac шлюз відомості",r.wifiAvailable)
        add("bluetooth","Bluetooth","bluetooth","settingRow-bluetooth","блютуз")
        add("btScan","Пошук пристроїв Bluetooth","bluetooth","settingRow-scan","спарити навушники динамік клавіатура миша забути мої пристрої",r.bluetoothAvailable)
        add("display","Екран і тема","display","","дисплей")
        add("brightness","Яскравість","display","displayBrightness","підсвітка екран",!!controller && controller.brightness>=0)
        add("tone","Тема: авто, денна, нічна","display","displayTone","ніч день темна світла",!!controller && !!controller.data.toneAvailable)
        add("clockSize","Розмір годинника на Домівці","display","displayClock","великий маленький",!!controller)
        add("idle","Вимкнення екрана без дотиків","display","displayIdle","час гасне сон таймаут",!!controller)
        add("volume",sound?"Гучність і звук":"Гучність","volume","","звук тихіше гучніше")
        add("mute","Без звуку","volume","audioMute","тиша вимкнути звук",sound)
        add("output","Вихід звуку","volume","audioOutputList","динаміки навушники аудіо",sound)
        add("status","Смуга стану","status","","значки іконки панель зверху")
        add("percent","Відсоток батареї в смузі стану","status","settingRow-percent","заряд значок")
        add("statusIcons","Значки гучності, Bluetooth і Wi-Fi","status","settingRow-volume","іконки смуга показувати")
        add("gestures","Жести","gestures","","пальці")
        add("tap2","Дотик двома пальцями","gestures","settingRow-tap2","правий клік жест")
        add("swipe3","Три пальці вліво чи вправо","gestures","settingRow-swipe3_left","наступна попередня програма жест")
        add("swipe4","Чотири пальці вгору","gestures","settingRow-swipe4_up","додому жест")
        add("power","Живлення","power","","")
        add("perm","Постійно на зарядці","power","settingRow-perm","тримати 60 зарядка")
        add("battery","Здоров’я батареї","battery","settingRow-health","акумулятор ємність цикли")
        add("charge","Режим зарядки","battery","settingRow-default","80 100 швидка перед дорогою акумулятор заряд")
        add("calibration","Калібрування батареї","calibration","","акумулятор майстер датчик",!!calibration)
        add("poweroff","Вимкнути","shutdown","settingRow-poweroff","вимкнення планшет живлення")
        add("reboot","Перезапустити","shutdown","settingRow-reboot","перезавантаження рестарт")
        add("rebootFull","Повний перезапуск","advanced","settingRow-reboot-full","перезавантаження")
        add("firmware","UEFI","advanced","settingRow-firmware","прошивка bios")
        add("kernel","Інше ядро (разово)","advanced","settingRow-currentKernel","kernel debian cp1 версія")
        add("programs","Програми","programs","","додатки dock док приховати")
        add("appData","Дані та кеш програм","programs","appsRefresh","розмір очистити видалити сховище",!!manager)
        add("ntp","Автоматичний час","datetime","timeNtp","дата годинник вручну синхронізація")
        add("zone","Часовий пояс","datetime","timeZoneSearch","місто зона київ берлін")
        add("format","24 чи 12 годин","datetime","timeFormat","формат годинника")
        add("oskEngine","Клавіатура для програм","keyboard","settingRow-external-sklo","sklo squeekboard екранна")
        add("languages","Мови клавіатури","keyboard","settingRow-uk","українська english deutsch русский розкладка")
        add("vault","Паролі й ключі","vault","","сховище секрети",!!programController)
        return entries
    }
    function searchResults() {
        const plain=v=>v.toLowerCase().replace(/[’']/g,"ʼ")
        const words=plain(query).split(/\s+/).filter(w=>w)
        return searchIndex().filter(e=>{
            const text=plain(e.label+" "+e.words+" "+(e.target==="vault"?"":titles[e.target]))
            return words.every(w=>text.includes(w))
        })
    }
    function openResult(entry) {
        navigate(entry.target)
        if (entry.target==="vault" || !entry.anchor) return
        anchor=entry.anchor
        scrollTimer.tries=0
        scrollTimer.restart()
    }
    function findItem(item,name) {
        if (!item) return null
        if (item.objectName===name && item.visible) return item
        for (let i=0;i<item.children.length;++i) {
            const found=findItem(item.children[i],name)
            if (found) return found
        }
        return null
    }
    // Дані сторінки можуть прийти пізніше, ніж вона відкрилася.
    Timer {
        id: scrollTimer
        property int tries: 0
        interval: 60; repeat: true
        onTriggered: {
            const view=pageLoader.item, target=panel.findItem(view,panel.anchor)
            if (target && view.contentY!==undefined) {
                const top=target.mapToItem(view.contentItem,0,0).y
                view.contentY=Math.max(0,Math.min(top-48,view.contentHeight-view.height))
            }
            if (target || ++tries>=50) stop()
        }
    }
    function action(entry) {
        if (entry.action==="search") { openResult(entry); return }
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
        if (entry.copy) { clipboard.text=entry.copy; clipboard.selectAll(); clipboard.copy(); clipboard.text=""; notice="Скопійовано: "+entry.copy; return }
        if (controller && entry.extra==="Забути") confirmation={kind:"btForget",id:entry.id,title:"Забути пристрій?",
            message:"«"+entry.label+"» буде видалено зі спарених. Щоб користуватися ним знову, доведеться спарити його ще раз.",accept:"Забути",destructive:true}
    }
    function group(rows,title,note) { return {title:title || "",rows:rows,note:note || ""} }
    function radioRow(id,label,detail,target) {
        const r=snapshot.radio
        return {id:id,label:label,icon:page==="root"?id:"",detail:detail || "",toggle:!!r[id],
                toggleEnabled:!!r[id+"Available"] && !r[id+"Hard"],
                action:target?"page":"",target:target || "",chevron:!!target}
    }
    // Підписи стану в корені — лише з уже прочитаних даних.
    function radioState(id) {
        const r=snapshot.radio
        if (r[id+"Hard"]) return "Апаратно заблоковано"
        if (!r[id+"Available"]) return "Недоступно"
        if (!r[id]) return "Вимкнено"
        if (id==="wifi" && live.wifi && live.wifi.state==="up")
            return "Під’єднано"+(live.wifiBand?" · "+String(live.wifiBand).replace(/\s*ГГц$/,"")+" ГГц":"")
        if (id==="bluetooth") {
            const count=(live.bluetoothDevices||[]).length+(live.bluetoothExtra||0)
            if (count) return "Під’єднано пристроїв: "+count
        }
        return "Увімкнено"
    }
    function batteryText() {
        const b=live.battery
        return b && b.percent>=0 ? b.percent+" %" : ""
    }
    function displayText() {
        if (!controller) return ""
        const mode=({auto:"Авто",day:"Денна",night:"Нічна"})[controller.data.toneMode] || ""
        return [controller.brightness>=0?controller.brightness+" %":"",mode].filter(v=>v).join(" · ")
    }
    function volumeText() {
        if (!controller || controller.volume<0) return ""
        return controller.audioEnabled && controller.muted ? "Без звуку" : Math.round(controller.volume*100/16)+" %"
    }
    function countText(values) {
        const all=Object.keys(values||{})
        return all.length ? all.filter(k=>values[k]).length+" з "+all.length : ""
    }
    function clockText() {
        const prefs=controller?controller.data.timePrefs:null
        return prefs ? (prefs.format24?"24 год":"12 год") : ""
    }
    function languageText() {
        const names={uk:"УК",en:"EN",de:"DE",ru:"РУ"}
        return keyboardBridge ? keyboardBridge.enabledLanguages.map(c=>names[c]||c).join(", ") : ""
    }
    function frequencyLabel(f){
        const band=f>=2400&&f<=2500?"2,4 ГГц":f>=4900&&f<5925?"5 ГГц":f>=5925&&f<=7125?"6 ГГц":""
        return f?(band?band+" · ":"")+String(f)+" МГц":"Невідомо"
    }
    function groupsForPage() {
        const w=snapshot.wifi, b=snapshot.bluetooth, p=snapshot.power
        if (page==="root" && query) {
            const found=searchResults()
            return [group(found.length ? found.map(e=>({id:"search-"+e.key,label:e.label,detail:e.path,
                        action:"search",target:e.target,anchor:e.anchor,chevron:true}))
                    : [{id:"searchEmpty",label:"Нічого не знайдено"}], "Результати пошуку")]
        }
        // Зв’язок; екран і звук; введення; програми й захист; система. Без підписів: усе на одному екрані.
        if (page==="root") return [
            group([radioRow("airplane","Авіарежим"),
                   Object.assign(radioRow("wifi","Wi-Fi","","wifi"),{value:radioState("wifi")}),
                   Object.assign(radioRow("bluetooth","Bluetooth","","bluetooth"),{value:radioState("bluetooth")})]),
            group([{id:"display",icon:"display",label:"Екран і тема",value:displayText(),action:"page",target:"display",chevron:true},
                   {id:"volume",icon:"volume",label:controller && controller.audioEnabled ? "Звук" : "Гучність",value:volumeText(),action:"page",target:"volume",chevron:true},
                   {id:"status",icon:"status",label:"Смуга стану",value:countText(controller?controller.icons:null),action:"page",target:"status",chevron:true}]),
            group([{id:"keyboard",icon:"keyboard",label:"Клавіатура",value:languageText(),action:"page",target:"keyboard",chevron:true},
                   {id:"gestures",icon:"gestures",label:"Жести",value:countText(controller?controller.gestures:null),action:"page",target:"gestures",chevron:true}]),
            group([{id:"programs",icon:"programs",label:"Програми",value:"Dock і дані",action:"page",target:"programs",chevron:true},
                   {id:"vault",label:"Паролі й ключі",icon:"lock",value:"Окрема програма",action:"page",target:"vault",chevron:true,enabled:!!programController}]),
            group([{id:"power",icon:"power",label:"Живлення",value:batteryText(),action:"page",target:"power",chevron:true},
                   {id:"datetime",icon:"datetime",label:"Дата й час",value:clockText(),action:"page",target:"datetime",chevron:true}])]
        if (page==="keyboard") {
            const enabled=keyboardBridge?keyboardBridge.enabledLanguages:[]
            const selected=snapshot.externalKeyboard||"squeekboard"
            const active=snapshot.externalKeyboardActive||"squeekboard"
            const choices=[{id:"external-sklo",label:"SKLO",mode:"sklo"},
                           {id:"external-squeekboard",label:"Squeekboard",mode:"squeekboard"}]
            return [group(choices.map(n=>({id:n.id,label:n.label,mode:n.mode,action:"externalKeyboard",
                       selected:selected===n.mode,enabled:!!snapshot.externalKeyboardAvailable,
                       detail:active===n.mode?"Поточний сеанс":selected===n.mode?"Після перезапуску оболонки":""})),
                       "Клавіатура для програм","Діє після перезапуску оболонки (усього сеансу sway)"),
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
                signal:n.strength,info:!!n.saved||!!n.connected,profileGroup:!!n.profileGroupId,detailId:n.profileGroupId||n.savedId||n.id,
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
            const address=(id,label,v)=>({id:id,label:label,detail:known(v),mono:true,
                extra:v?"Копіювати":"",copy:v?String(v):""})
            return [group([{id:"networkName",label:n.label,detail:n.connected?"Під’єднано":saved||n.saved?"Збережено":"Не під’єднано"},
                {id:"networkSignal",label:"Рівень сигналу",detail:strength===undefined?"Невідомо":strength+" %",signal:strength},
                {id:"networkFrequency",label:"Частота",detail:frequency},
                {id:"networkSecurity",label:"Безпека",detail:known(n.protection)},
                address("networkIP","IP-адреса (IPv4)",n.ip),
                {id:"networkGateway",label:"Шлюз",detail:known(n.gateway),mono:true},
                {id:"networkDNS",label:"DNS",detail:known(n.dns),mono:true},
                address("networkMAC","MAC пристрою",n.mac),
                {id:"networkBSSID",label:"MAC точки доступу",detail:known(n.bssid),mono:true},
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
        if (page==="power") {
            const mode=(controller?controller.modes:[]).find(m=>m.id===p.mode)
            const summary=batteryText()||mode ? [group([{id:"chargeSummary",icon:"battery",
                label:batteryText()?"Заряд "+batteryText():"Заряд невідомий",detail:mode?mode.label:""}])] : []
            return summary.concat([group([
                {id:"battery",label:"Акумулятор",action:"page",target:"battery",chevron:true},
                {id:"shutdown",label:"Вимкнення",action:"page",target:"shutdown",chevron:true},
                {id:"perm",label:"Постійно на зарядці",detail:"Тримати заряд біля 60 %",toggle:p.mode==="perm",toggleEnabled:p.available && !panel.chargeLocked}])])
        }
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
                {id:"reboot",label:"Перезапустити",action:"power",enabled:p.available}]),
            group([{id:"advanced",label:"Додатково",action:"page",target:"advanced",chevron:true}])]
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
        if (controller) controller.openPage(page)
        if (manager && page==="programs") {manager.visible(true);if(initialApp)manager.select(initialApp)}
        search.field.objectName="settingsSearch"
        panel.forceActiveFocus()
    }
    Component.onDestruction: {
        if (manager) manager.visible(false)
        if (controller) controller.closePage()
    }
    Keys.onPressed: function(event) {
        if (event.key===Qt.Key_Back || event.key===Qt.Key_Escape) {
            panel.back();event.accepted=true
        }
    }
    Rectangle { anchors.fill: parent; color: panel.theme.canvas }
    TextInput { id: clipboard; visible: false }
    Column {
        id: header
        x: 24; y: panel.theme.touchTarget; width: 720
        spacing: 4
        UiBreadcrumbs {
            objectName: "settingsCrumbs"
            visible: panel.page!=="root"
            theme: panel.theme
            model: panel.stackFor(panel.page).map(n=>panel.titles[n])
            onActivated: function(index) { panel.navigate(panel.stackFor(panel.page)[index]) }
        }
        Item {
            width: parent.width; height: 44
            TnText {
                objectName: "settingsTitle"
                width: parent.width-140; height: parent.height
                theme: panel.theme; size: 28; weight: Font.Bold; text: panel.titles[panel.page]
            }
            TnText {
                objectName: "settingsBusy"
                visible: panel.busy
                anchors.right: parent.right; height: parent.height
                theme: panel.theme; size: 14; color: panel.theme.inkMuted; text: "Зачекайте…"
            }
        }
        UiSearchField {
            id: search
            objectName: "settingsSearchBox"
            visible: panel.page==="root"
            width: parent.width
            theme: panel.theme
            placeholder: "Пошук налаштувань"
            onTextChanged: { panel.query=text.trim(); if (pageLoader.item && pageLoader.item.contentY!==undefined) pageLoader.item.contentY=0 }
            TextHold {
                id: searchHold
                parent: search.field
                field: search.field; host: panel; theme: panel.theme; typeface: panel.typeface
                onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
            }
        }
        Item {
            width: parent.width; height: errorText.text ? errorText.implicitHeight+8 : 0
            TnText {
                id: errorText
                objectName: "settingsError"
                width: parent.width
                theme: panel.theme; size: 14; color: panel.theme.danger; wrapMode: Text.Wrap; maximumLineCount: 3
                text: {
                    if(panel.page==="keyboard")return [panel.snapshot.externalKeyboardError||"",panel.keyboardBridge?panel.keyboardBridge.error:""].filter(Boolean).join("\n")
                    if (!panel.controller) return ""
                    if (panel.page==="calibration" || panel.page==="display") return ""
                    if ((panel.page==="battery" || panel.page==="power") && panel.calibration)
                        return panel.calibration.data.powerError
                    if (panel.page==="gestures") return panel.controller.gestureError
                    if (panel.page==="volume" && panel.controller.audioEnabled) return panel.controller.audioError
                    if (panel.page==="volume" || panel.page==="status") return panel.controller.desktopError
                    const radioError = ["root","wifi","wifiDetail","bluetooth"].includes(panel.page) ? panel.controller.radioError : ""
                    return [radioError,panel.controller.error].filter(Boolean).join("\n")
                }
            }
        }
        TnText {
            objectName: "settingsNotice"
            width: parent.width; height: text ? 24 : 0
            theme: panel.theme; size: 14; color: panel.theme.accent; text: panel.notice
        }
    }
    Loader {
        id: pageLoader
        objectName: "settingsPageLoader"
        x: 24; y: header.y+header.height+12; width: 720
        height: Math.max(120,panel.height-y-panel.theme.gestureInset)
        sourceComponent: panel.page==="volume" ? volumeComponent : panel.page==="calibration" ? calibrationComponent : panel.page==="programs" ? appsComponent : panel.page==="datetime" ? timeComponent : panel.page==="display" ? displayComponent : listComponent
    }
    Component {
        id: calibrationComponent
        BatteryCalibration {
            theme: panel.theme
            controller: panel.calibration
            settingsBusy: panel.busy || panel.modal
            onCommand: function(action) { panel.calibrationAsk(action) }
        }
    }
    Component {
        id: appsComponent
        AppsSettings {
            theme:panel.theme;manager:panel.manager
            iconSources:panel.iconSources;renderScale:panel.renderScale
            onOpenApp:function(appId){panel.openApp(appId)}
        }
    }
    Component {
        id: timeComponent
        TimeSettings {
            theme:panel.theme;controller:panel.controller;blocked:panel.modal
            onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
            onKeyboardHideRequested:panel.keyboardHideRequested()
            onDisplayRequested:panel.openResult({target:"display",anchor:"displayClock"})
        }
    }
    Component {
        id: displayComponent
        SettingsDisplay {
            theme: panel.theme; controller: panel.controller
            busy: panel.busy || panel.modal
        }
    }
    Component {
        id: volumeComponent
        SettingsSound { theme: panel.theme; controller: panel.controller; busy: panel.busy }
    }
    Component {
        id: listComponent
        SettingsList {
            theme: panel.theme
            groups: panel.groupsForPage()
            highlight: panel.anchor
            busy: panel.busy || panel.modal ||
                  (panel.page === "status" && !!panel.controller && panel.controller.iconsPending) ||
                  (panel.page === "gestures" && !!panel.controller && panel.controller.gesturesPending)
            onActivated: function(entry) { panel.action(entry) }
            onToggled: function(entry,value) { panel.toggle(entry,value) }
            onExtraActivated: function(entry) { panel.extra(entry) }
        }
    }
    SettingsDialog {
        id: prompt
        objectName: "settingsDialog"
        visible: panel.modal
        anchors.fill: parent
        theme: panel.theme; host: panel; request: panel.dialog
        keyboardController: panel.keyboardController
        onAnswered: function(accepted) { panel.answer(accepted) }
        onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { panel.keyboardRequested(field,purpose,enterLabel,terminalTarget) }
    }
    Loader {
        anchors.fill: parent
        active: !!panel.confirmation
        sourceComponent: Component {
            UiConfirmDialog {
                objectName: "settingsLocalConfirm"
                theme: panel.theme
                title: panel.confirmation ? panel.confirmation.title : ""
                message: panel.confirmation ? panel.confirmation.message : ""
                acceptText: panel.confirmation ? panel.confirmation.accept : ""
                destructive: !!panel.confirmation && panel.confirmation.destructive
                onAccepted: panel.accept()
                onRejected: { panel.confirmation=null; panel.restoreFocus() }
            }
        }
    }
    onDialogChanged: {
        keyboardHideRequested()
        prompt.reset()
        if (modal) confirmation=null
        panel.restoreFocus()
    }
}
