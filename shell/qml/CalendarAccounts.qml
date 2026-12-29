// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Column {
    id: accountsPage
    required property var theme
    required property string typeface
    required property var controller
    required property Item host
    signal guideRequested()
    signal importRequested()
    signal keyboardRequested(var field,string purpose,string enterLabel,var terminalTarget)
    signal keyboardHideRequested()
    spacing:12
    property string provider:"icloud"
    property bool adding:false
    property string pendingRemove:""
    property string picking:""
    readonly property var colors:["#426275","#2E7D59","#9E5B45","#8A672C","#785E98","#A44D79"]
    readonly property var colorNames:["Синій","Зелений","Теракотовий","Бурштиновий","Фіолетовий","Малиновий"]
    function clear() {
        master.clear();server.clear();login.clear();password.clear()
        pendingRemove="";adding=false;picking=""
        keyboardHideRequested()
    }
    // Вкладені стани закриваються по одному.
    function back() {
        if(picking){picking="";return true}
        if(pendingRemove){pendingRemove="";return true}
        if(adding){clear();return true}
        return false
    }
    function unlock() {
        if(!controller || !controller.canUnlock || !master.value || master.tooLong)return
        const value=master.value
        master.clear()
        keyboardHideRequested()
        controller.unlock(value)
    }
    function startAdding(kind) {
        pendingRemove="";provider=kind;server.clear();adding=true;controller.touch()
    }
    function add() {
        if(!controller || controller.busy || !login.value || !password.value ||
                login.tooLong || password.tooLong || server.tooLong ||
                (provider==="caldav"&&!server.value))return
        const u=server.value, l=login.value, p=password.value
        server.clear();login.clear();password.clear()
        adding=false
        keyboardHideRequested()
        controller.addAccount(provider,u,l,p)
    }
    Connections {
        target:accountsPage.controller
        function onResetRequested(){accountsPage.clear()}
    }
    TnText {
        width:parent.width;height:44;theme:accountsPage.theme;size:24;weight:Font.Bold;text:"Облікові записи"
    }
    TnText {
        objectName:"caldavStatus"
        width:parent.width;theme:accountsPage.theme;color:accountsPage.theme.inkMuted;wrapMode:Text.Wrap
        text:controller?controller.status:""
    }
    TnText {
        objectName:"caldavScreenUnavailable"
        width:parent.width;theme:accountsPage.theme;color:accountsPage.theme.danger
        visible:!!controller&&!controller.screenReady
        text:"Екран вимкнено або стан недоступний"
    }
    TnText {
        width:parent.width;theme:accountsPage.theme;color:accountsPage.theme.inkMuted;wrapMode:Text.Wrap
        text:controller?controller.cacheStatus:"";visible:!!text
    }
    Column {
        width:parent.width;spacing:12;visible:!!controller&&!controller.unlocked
        TnText {
            width:parent.width;theme:accountsPage.theme;wrapMode:Text.Wrap;elide:Text.ElideNone
            text:"Потрібна наявна база «Паролі й ключі». Розблокування діє лише під час роботи Календаря та до чинної межі бездіяльності. Підписки доступні з кешу."
        }
        VaultField {
            id:master
            width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface;host:accountsPage.host
            label:"Головний пароль";secret:true;limit:256;fieldName:"caldavMaster"
            enabled:!!controller&&controller.screenReady&&!controller.busy
            onKeyboardRequested:function(f,p,e,t){accountsPage.keyboardRequested(f,p,e,t)}
            onAccepted:accountsPage.unlock()
        }
        TnButton {
            objectName:"caldavUnlock";width:parent.width;height:52;theme:accountsPage.theme;kind:"primary"
            label:controller&&controller.cooldown>0?"Зачекайте "+controller.cooldown+" с":"Розблокувати"
            enabled:!!controller&&controller.screenReady&&controller.canUnlock&&!!master.value&&!master.tooLong
            onClicked:accountsPage.unlock()
        }
    }
    Row {
        width:parent.width;spacing:12;visible:!!controller&&controller.unlocked
        TnButton {
            objectName:"caldavAdd";width:(parent.width-12)/2;height:52;theme:accountsPage.theme;kind:"primary"
            label:"+ Обліковий запис";enabled:!!controller&&!controller.busy
            onClicked:{accountsPage.pendingRemove="";accountsPage.adding=!accountsPage.adding;controller.touch()}
        }
        TnButton {
            width:(parent.width-12)/2;height:52;theme:accountsPage.theme;label:"Заблокувати";onClicked:controller.lock()
        }
    }
    Column {
        width:parent.width;spacing:12;visible:!!controller&&controller.unlocked&&accountsPage.adding
        Row {
            width:parent.width;spacing:8
            Repeater {
                model:[{id:"icloud",name:"iCloud"},{id:"caldav",name:"CalDAV за URL"}]
                TnButton {
                    required property var modelData
                    width:(accountsPage.width-8)/2;height:52;theme:accountsPage.theme
                    label:modelData.name;kind:accountsPage.provider===modelData.id?"primary":"alt"
                    onClicked:{accountsPage.provider=modelData.id;server.clear();controller.touch()}
                }
            }
        }
        TnText {
            width:parent.width;theme:accountsPage.theme;color:accountsPage.theme.inkMuted;wrapMode:Text.Wrap;elide:Text.ElideNone
            text:accountsPage.provider==="icloud"?"Apple ID і пароль застосунку. Типовий сервер caldav.icloud.com. Якщо Apple вказує регіональний хост, введіть його окремо.":"Введіть HTTPS-адресу сервера без логіна, пароля або параметрів URL."
        }
        VaultField {
            id:server
            width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface;host:accountsPage.host
            label:accountsPage.provider==="icloud"?"Сервер HTTPS (необов’язково)":"Сервер HTTPS"
            purpose:"url";limit:2048;fieldName:"caldavServer"
            onActivity:controller.touch()
            onKeyboardRequested:function(f,p,e,t){accountsPage.keyboardRequested(f,p,e,t)}
        }
        VaultField {
            id:login
            width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface;host:accountsPage.host
            label:accountsPage.provider==="icloud"?"Apple ID":"Логін";purpose:accountsPage.provider==="icloud"?"email":"text"
            limit:1024;fieldName:"caldavLogin"
            onActivity:controller.touch()
            onKeyboardRequested:function(f,p,e,t){accountsPage.keyboardRequested(f,p,e,t)}
        }
        VaultField {
            id:password
            width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface;host:accountsPage.host
            label:"Пароль застосунку";secret:true;limit:4096;fieldName:"caldavPassword"
            onActivity:controller.touch()
            onKeyboardRequested:function(f,p,e,t){accountsPage.keyboardRequested(f,p,e,t)}
        }
        Row {
            width:parent.width;spacing:12
            TnButton {
                width:(parent.width-12)/2;height:52;theme:accountsPage.theme;label:"Скасувати";onClicked:accountsPage.clear()
            }
            TnButton {
                objectName:"caldavCheck";width:(parent.width-12)/2;height:52;theme:accountsPage.theme;kind:"primary"
                label:"Перевірити й додати"
                enabled:!!controller&&!controller.busy&&!!login.value&&!!password.value&&!login.tooLong&&!password.tooLong&&!server.tooLong&&(accountsPage.provider==="icloud"||!!server.value)
                onClicked:accountsPage.add()
            }
        }
    }
    // Порожній список: вибір джерела.
    Rectangle {
        width:parent.width;height:empty.height+40;radius:accountsPage.theme.cardRadius
        color:accountsPage.theme.surface;border.width:1;border.color:accountsPage.theme.border
        visible:!!controller&&controller.accounts.length===0&&!accountsPage.adding
        Column {
            id:empty;x:20;y:20;width:parent.width-40;spacing:12
            TnText {width:parent.width;theme:accountsPage.theme;size:19;weight:Font.Bold;text:"Підключених облікових записів ще немає";wrapMode:Text.Wrap}
            Grid {
                columns:2;spacing:12
                TnButton {
                    objectName:"caldavSourceIcloud";width:(empty.width-12)/2;height:64;theme:accountsPage.theme;kind:"alt";label:"Apple iCloud"
                    enabled:!!controller&&controller.unlocked&&!controller.busy;onClicked:accountsPage.startAdding("icloud")
                }
                TnButton {
                    objectName:"caldavSourceUrl";width:(empty.width-12)/2;height:64;theme:accountsPage.theme;kind:"alt";label:"CalDAV за URL"
                    enabled:!!controller&&controller.unlocked&&!controller.busy;onClicked:accountsPage.startAdding("caldav")
                }
                TnButton {
                    width:(empty.width-12)/2;height:64;theme:accountsPage.theme;kind:"alt";label:"Google Календар"
                    onClicked:{accountsPage.clear();accountsPage.guideRequested()}
                }
                TnButton {
                    objectName:"caldavSourceIcs";width:(empty.width-12)/2;height:64;theme:accountsPage.theme;kind:"alt";label:"Файл .ics"
                    onClicked:{accountsPage.clear();accountsPage.importRequested()}
                }
            }
        }
    }
    Repeater {
        model:controller?controller.accounts:[]
        Rectangle {
            id:accountRow
            required property var modelData
            width:accountsPage.width;height:accountColumn.height+32;radius:accountsPage.theme.cardRadius
            color:accountsPage.theme.surface;border.width:1;border.color:accountsPage.theme.border
            Column {
                id:accountColumn;x:16;y:16;width:parent.width-32;spacing:10
                TnText {
                    width:parent.width;height:30;theme:accountsPage.theme;size:17;weight:Font.Bold;text:accountRow.modelData.label
                }
                Repeater {
                    model:accountRow.modelData.calendars
                    Column {
                        id:calendarRow
                        required property var modelData
                        readonly property string key:accountRow.modelData.id+"/"+modelData.id
                        width:accountColumn.width;spacing:6
                        Row {
                            width:parent.width;spacing:8
                            Rectangle {width:6;height:44;radius:3;color:calendarRow.modelData.color}
                            TnButton {
                                width:parent.width-102;theme:accountsPage.theme
                                label:(calendarRow.modelData.selected?"Показано: ":"Приховано: ")+calendarRow.modelData.name
                                kind:calendarRow.modelData.selected?"soft":"alt"
                                enabled:!!controller&&controller.unlocked&&!controller.busy
                                onClicked:controller.selectCalendar(accountRow.modelData.id,calendarRow.modelData.id,!calendarRow.modelData.selected,calendarRow.modelData.color)
                            }
                            TnButton {
                                objectName:"caldavColor";width:80;theme:accountsPage.theme;label:"Колір"
                                enabled:!!controller&&controller.unlocked&&!controller.busy
                                onClicked:{accountsPage.picking=accountsPage.picking===calendarRow.key?"":calendarRow.key;controller.touch()}
                            }
                        }
                        Row {
                            spacing:10;visible:accountsPage.picking===calendarRow.key
                            Repeater {
                                model:accountsPage.colors
                                Rectangle {
                                    id:swatch
                                    required property string modelData
                                    required property int index
                                    objectName:"caldavSwatch"
                                    width:44;height:44;radius:22;color:modelData
                                    border.width:calendarRow.modelData.color===modelData?3:0;border.color:accountsPage.theme.ink
                                    TapHandler {
                                        gesturePolicy: TapHandler.ReleaseWithinBounds
                                        onTapped:{
                                            accountsPage.picking=""
                                            controller.selectCalendar(accountRow.modelData.id,calendarRow.modelData.id,calendarRow.modelData.selected,swatch.modelData)
                                        }
                                    }
                                    Accessible.role:Accessible.Button
                                    Accessible.name:accountsPage.colorNames[index]
                                }
                            }
                        }
                        TnText {
                            width:parent.width;theme:accountsPage.theme;size:13;color:accountsPage.theme.inkMuted;wrapMode:Text.Wrap
                            visible:calendarRow.modelData.selected
                            text:(calendarRow.modelData.updated?"Оновлено: "+calendarRow.modelData.updated:"Ще не оновлено")+
                                 (calendarRow.modelData.skipped?" · "+calendarRow.modelData.skipped+" подій не показано":"")
                        }
                    }
                }
                TnButton {
                    width:parent.width;theme:accountsPage.theme;kind:"dangerSoft";label:"Видалити обліковий запис"
                    enabled:!!controller&&controller.unlocked&&!controller.busy
                    visible:accountsPage.pendingRemove!==accountRow.modelData.id
                    onClicked:{accountsPage.pendingRemove=accountRow.modelData.id;controller.touch()}
                }
                Column {
                    width:parent.width;spacing:8;visible:accountsPage.pendingRemove===accountRow.modelData.id
                    TnText {
                        width:parent.width;theme:accountsPage.theme;wrapMode:Text.Wrap;elide:Text.ElideNone
                        text:"Видалити запис із поточної бази KDBX та локальний кеш? Події на сервері не зміняться. Зашифровані резервні копії бази можуть містити старий запис."
                    }
                    Row {
                        width:parent.width;spacing:12
                        TnButton {
                            width:(parent.width-12)/2;theme:accountsPage.theme;label:"Скасувати";onClicked:accountsPage.pendingRemove=""
                        }
                        TnButton {
                            width:(parent.width-12)/2;theme:accountsPage.theme;kind:"danger";label:"Видалити"
                            enabled:!!controller&&controller.unlocked&&!controller.busy
                            onClicked:{const id=accountsPage.pendingRemove;accountsPage.pendingRemove="";controller.removeAccount(id,true)}
                        }
                    }
                }
            }
        }
    }
    Row {
        width:parent.width;spacing:12
        TnButton {
            objectName:"caldavRefresh";width:(parent.width-12)/2;height:52;theme:accountsPage.theme;icon:"reset"
            label:"Оновити";enabled:!!controller&&controller.unlocked&&!controller.busy
            onClicked:controller.sync()
        }
        TnButton {
            width:(parent.width-12)/2;height:52;theme:accountsPage.theme
            label:"Імпорт Google / Apple";onClicked:{accountsPage.clear();accountsPage.guideRequested()}
        }
    }
}
