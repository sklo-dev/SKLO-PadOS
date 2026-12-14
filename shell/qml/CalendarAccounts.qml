// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Column {
    id: accountsPage
    required property var theme
    required property string typeface
    required property var controller
    required property Item host
    signal backRequested()
    signal guideRequested()
    signal keyboardRequested(var field,string purpose,string enterLabel,var terminalTarget)
    signal keyboardHideRequested()
    spacing:12
    property string provider:"icloud"
    property bool adding:false
    property string pendingRemove:""
    readonly property var colors:["#426275","#2E7D59","#9E5B45","#8A672C","#785E98","#A44D79"]
    function clear() {
        master.clear();server.clear();login.clear();password.clear()
        pendingRemove="";adding=false
        keyboardHideRequested()
    }
    function unlock() {
        if(!controller || !controller.canUnlock || !master.value || master.tooLong)return
        const value=master.value
        master.clear()
        keyboardHideRequested()
        controller.unlock(value)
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
    SettingText {
        width:parent.width;height:48;theme:accountsPage.theme;typeface:accountsPage.typeface
        metric:theme.typeScale.title2;text:"Облікові записи"
    }
    SettingText {
        objectName:"caldavStatus"
        width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface
        text:controller?controller.status:"";role:"muted"
    }
    SettingText {
        objectName:"caldavScreenUnavailable"
        width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface
        visible:!!controller&&!controller.screenReady
        text:"Екран вимкнено або стан недоступний";role:"criticalFill"
    }
    SettingText {
        width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface
        text:controller?controller.cacheStatus:"";visible:!!text;role:"muted"
    }
    Column {
        width:parent.width;spacing:8;visible:!!controller&&!controller.unlocked
        SettingText {
            width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface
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
        SettingButton {
            objectName:"caldavUnlock";width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
            label:controller&&controller.cooldown>0?"Зачекайте "+controller.cooldown+" с":"Розблокувати";filled:true;enabled:!!controller&&controller.screenReady&&controller.canUnlock&&!!master.value&&!master.tooLong
            onClicked:accountsPage.unlock()
        }
    }
    Row {
        width:parent.width;spacing:8;visible:!!controller&&controller.unlocked
        SettingButton {
            objectName:"caldavAdd";width:(parent.width-8)/2;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
            label:"+ Обліковий запис";filled:true;enabled:!!controller&&!controller.busy
            onClicked:{accountsPage.pendingRemove="";accountsPage.adding=!accountsPage.adding;controller.touch()}
        }
        SettingButton {
            width:(parent.width-8)/2;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
            label:"Заблокувати";onClicked:controller.lock()
        }
    }
    Column {
        width:parent.width;spacing:8;visible:!!controller&&controller.unlocked&&accountsPage.adding
        Row {
            width:parent.width;spacing:8
            Repeater {
                model:[{id:"icloud",name:"iCloud"},{id:"caldav",name:"CalDAV за URL"}]
                SettingButton {
                    required property var modelData
                    width:(accountsPage.width-8)/2;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
                    label:modelData.name;filled:accountsPage.provider===modelData.id
                    onClicked:{accountsPage.provider=modelData.id;server.clear();controller.touch()}
                }
            }
        }
        SettingText {
            width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface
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
        SettingButton {
            objectName:"caldavCheck";width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
            label:"Перевірити й додати";filled:true
            enabled:!!controller&&!controller.busy&&!!login.value&&!!password.value&&!login.tooLong&&!password.tooLong&&!server.tooLong&&(accountsPage.provider==="icloud"||!!server.value)
            onClicked:accountsPage.add()
        }
        SettingButton {
            width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
            label:"Скасувати";onClicked:accountsPage.clear()
        }
    }
    Repeater {
        model:controller?controller.accounts:[]
        Column {
            id:accountRow
            required property var modelData
            width:accountsPage.width;spacing:8
            SettingText {
                width:parent.width;height:42;theme:accountsPage.theme;typeface:accountsPage.typeface
                metric:theme.typeScale.headline;text:accountRow.modelData.label
            }
            Repeater {
                model:accountRow.modelData.calendars
                Column {
                    id:calendarRow
                    required property var modelData
                    width:accountRow.width;spacing:4
                    Row {
                        width:parent.width;spacing:8
                        Rectangle {width:12;height:48;radius:6;color:calendarRow.modelData.color}
                        SettingButton {
                            width:parent.width-132;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
                            label:(calendarRow.modelData.selected?"Показано: ":"Приховано: ")+calendarRow.modelData.name
                            elide:Text.ElideRight;filled:calendarRow.modelData.selected
                            enabled:!!controller&&controller.unlocked&&!controller.busy
                            onClicked:controller.selectCalendar(accountRow.modelData.id,calendarRow.modelData.id,!calendarRow.modelData.selected,calendarRow.modelData.color)
                        }
                        SettingButton {
                            width:104;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
                            label:"Колір";enabled:!!controller&&controller.unlocked&&!controller.busy
                            onClicked:{
                                const i=accountsPage.colors.indexOf(calendarRow.modelData.color)
                                controller.selectCalendar(accountRow.modelData.id,calendarRow.modelData.id,calendarRow.modelData.selected,accountsPage.colors[(i+1)%accountsPage.colors.length])
                            }
                        }
                    }
                    SettingText {
                        width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface;role:"muted"
                        visible:calendarRow.modelData.selected
                        text:(calendarRow.modelData.updated?"Оновлено: "+calendarRow.modelData.updated:"Ще не оновлено")+
                             (calendarRow.modelData.skipped?" · "+calendarRow.modelData.skipped+" подій не показано":"")
                    }
                }
            }
            SettingButton {
                width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
                label:"Видалити обліковий запис";role:"criticalFill"
                enabled:!!controller&&controller.unlocked&&!controller.busy
                visible:accountsPage.pendingRemove!==accountRow.modelData.id
                onClicked:{accountsPage.pendingRemove=accountRow.modelData.id;controller.touch()}
            }
            Column {
                width:parent.width;spacing:8;visible:accountsPage.pendingRemove===accountRow.modelData.id
                SettingText {
                    width:parent.width;theme:accountsPage.theme;typeface:accountsPage.typeface
                    text:"Видалити запис із поточної бази KDBX та локальний кеш? Події на сервері не зміняться. Зашифровані резервні копії бази можуть містити старий запис."
                }
                Row {
                    width:parent.width;spacing:8
                    SettingButton {
                        width:(parent.width-8)/2;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
                        label:"Видалити";filled:true;role:"criticalFill";enabled:!!controller&&controller.unlocked&&!controller.busy
                        onClicked:{const id=accountsPage.pendingRemove;accountsPage.pendingRemove="";controller.removeAccount(id,true)}
                    }
                    SettingButton {
                        width:(parent.width-8)/2;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
                        label:"Скасувати";onClicked:accountsPage.pendingRemove=""
                    }
                }
            }
        }
    }
    SettingButton {
        objectName:"caldavRefresh";width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
        label:"Оновити";filled:true;enabled:!!controller&&controller.unlocked&&!controller.busy
        onClicked:controller.sync()
    }
    SettingButton {
        width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
        label:"Імпорт Google / Apple";onClicked:{accountsPage.clear();accountsPage.guideRequested()}
    }
    SettingButton {
        width:parent.width;height:56;theme:accountsPage.theme;typeface:accountsPage.typeface
        label:"Назад";onClicked:{accountsPage.clear();accountsPage.backRequested()}
    }
}
