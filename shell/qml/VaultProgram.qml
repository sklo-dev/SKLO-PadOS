// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: vault
    objectName:"vaultProgram"
    required property var theme
    required property string typeface
    required property var controller
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    function forward(f,p,e,t){keyboardRequested(f,p,e,t)}
    function back(){
        if(!controller.unlocked)return false
        if(Object.keys(controller.draft).length){keyboardHideRequested();controller.cancelEditor();return true}
        if(body.item&&body.item.back&&body.item.back())return true
        controller.lock()
        return false
    }
    function syncVisible(){
        if(controller)controller.setVisible(visible&&enabled)
    }
    onVisibleChanged:syncVisible()
    onEnabledChanged:syncVisible()
    Component.onCompleted:syncVisible()
    function clearSecrets(){
        keyboardHideRequested()
        if(body.item&&body.item.clearSecrets)body.item.clearSecrets()
    }
    Component.onDestruction: if (controller) controller.lock()
    Connections {
        target:vault.controller
        function onResetRequested(){
            vault.clearSecrets()
        }
    }
    PointHandler {
        onActiveChanged:if(active&&vault.controller)vault.controller.touch()
    }
    Keys.onPressed:function(e){if(vault.controller)vault.controller.touch()}
    Row {
        id:toolbar
        visible:vault.controller.unlocked
        width:parent.width;height:visible?56:0;spacing:8
        SettingText {
            width:parent.width-220;height:56;theme:vault.theme;typeface:vault.typeface
            text:"Локальна зашифрована база";role:"muted"
        }
        SettingButton {
            objectName:"vaultLock"
            width:212;height:56;theme:vault.theme;typeface:vault.typeface
            label:"Заблокувати";filled:true
            onClicked:vault.controller.lock()
        }
    }
    SettingText {
        id:status
        y:toolbar.height+4;width:parent.width
        text:vault.controller.cooldown>0?"Наступна спроба через "+vault.controller.cooldown+" с":
             vault.controller.error||vault.controller.notice||(!vault.controller.screenReady?"Екран вимкнено або стан недоступний":"")
        height:text?56:0;visible:!!text
        theme:vault.theme;typeface:vault.typeface
        role:vault.controller.error?"criticalFill":"muted"
        wrapMode:Text.WordWrap;maximumLineCount:2
    }
    SettingText {
        id:clipboardWarning
        objectName:"vaultClipboardWarning"
        y:status.y+status.height+4;width:parent.width
        text:vault.controller.clipboardWarning
        height:text?Math.max(56,implicitHeight):0;visible:!!text
        theme:vault.theme;typeface:vault.typeface;role:"criticalFill"
        wrapMode:Text.WordWrap
    }
    SettingText {
        id:conflicts
        objectName:"vaultConflicts"
        y:clipboardWarning.y+clipboardWarning.height+4;width:parent.width
        text:vault.controller.conflicts
        height:text?80:0;visible:!!text
        theme:vault.theme;typeface:vault.typeface;role:"muted"
        wrapMode:Text.WordWrap;maximumLineCount:3
    }
    Loader {
        id:body
        y:conflicts.y+conflicts.height+4;width:parent.width;height:Math.max(0,parent.height-y)
        sourceComponent:!vault.controller.available?missing:
            !vault.controller.unlocked?locked:
            Object.keys(vault.controller.draft).length?editor:listPage
    }
    Component {
        id:missing
        Column {
            spacing:12
            SettingText {
                width:parent.width;height:96
                theme:vault.theme;typeface:vault.typeface;text:"Розділ «Паролі й ключі» потребує бібліотек pykeepass і pyotp."
                wrapMode:Text.WordWrap
            }
            SettingText {
                width:parent.width;height:100;theme:vault.theme;typeface:vault.typeface;role:"muted"
                text:"Потрібні пакети: python3-pykeepass, python3-pyotp. Після встановлення перезапустіть оболонку."
                wrapMode:Text.WordWrap
            }
        }
    }
    Component {
        id:locked
        Flickable {
            id:loginPage
            objectName:"vaultUnlockPage"
            clip:true;contentWidth:width;contentHeight:fields.height+12
            boundsBehavior:Flickable.StopAtBounds
            function clearSecrets(){master.clear();again.clear()}
            function submit(){
                if(!unlockButton.enabled)return
                const value=master.value, confirmation=again.value
                clearSecrets()
                vault.keyboardHideRequested()
                vault.controller.unlock(value,confirmation)
            }
            Column {
                id:fields;width:loginPage.width;spacing:8
                SettingText {
                    width:parent.width;height:60;theme:vault.theme;typeface:vault.typeface
                    metric:vault.theme.typeScale.title2
                    text:vault.controller.exists?"Розблокувати базу":"Створити зашифровану базу"
                }
                SettingText {
                    objectName:"vaultCreationDescription"
                    width:parent.width;height:visible?80:0;visible:!vault.controller.exists
                    theme:vault.theme;typeface:vault.typeface;role:"muted"
                    text:"Тут: паролі систем і програм, SSH- і API-ключі, коди 2FA"
                    wrapMode:Text.WordWrap
                }
                SettingText {
                    width:parent.width;height:visible?implicitHeight:0;visible:!vault.controller.exists
                    theme:vault.theme;typeface:vault.typeface;role:"criticalFill"
                    text:"Якщо забудете головний пароль — відновити базу неможливо."
                    wrapMode:Text.WordWrap
                }
                VaultField {
                    id:master;fieldName:"vaultMaster";label:"Головний пароль";secret:true
                    theme:vault.theme;typeface:vault.typeface;host:vault
                    enabled:!vault.controller.busy&&vault.controller.screenReady
                    onKeyboardRequested:function(f,p,e,t){vault.forward(f,p,e,t)}
                    onActivity:vault.controller.touch()
                    onAccepted:if(vault.controller.exists)loginPage.submit()
                }
                SettingText {
                    objectName:"vaultMasterAdvice"
                    width:parent.width;height:visible?implicitHeight:0;visible:!vault.controller.exists
                    theme:vault.theme;typeface:vault.typeface
                    readonly property bool shortPassword:master.value.length>0&&!master.overLimit(master.value,11)
                    role:shortPassword?"lowFill":"muted"
                    text:(shortPassword?"Короткий пароль. ":"")+"Радимо щонайменше 12 символів: короткий пароль легко підібрати, якщо хтось отримає копію файла бази."
                    wrapMode:Text.WordWrap
                }
                Row {
                    width:parent.width;spacing:8;visible:!vault.controller.exists&&master.value.length>0
                    readonly property int score:vault.controller.strength(master.value)
                    Repeater {
                        model:4
                        Rectangle {
                            required property int index
                            width:(parent.width-24)/4;height:8;radius:4
                            color:index<parent.score?vault.theme.colorFor("accent"):vault.theme.colorFor("line")
                        }
                    }
                }
                SettingText {
                    objectName:"vaultStrength"
                    width:parent.width;height:48;visible:!vault.controller.exists&&master.value.length>0
                    theme:vault.theme;typeface:vault.typeface;role:"muted"
                    text:"Оцінка сили: "+["низька","низька","середня","добра","висока"][vault.controller.strength(master.value)]
                }
                VaultField {
                    id:again;fieldName:"vaultConfirm";label:"Повторіть головний пароль";secret:true
                    visible:!vault.controller.exists
                    enabled:!vault.controller.busy&&vault.controller.screenReady
                    theme:vault.theme;typeface:vault.typeface;host:vault
                    onKeyboardRequested:function(f,p,e,t){vault.forward(f,p,e,t)}
                    onActivity:vault.controller.touch()
                    onAccepted:loginPage.submit()
                }
                SettingButton {
                    id:unlockButton;objectName:"vaultUnlock"
                    width:parent.width;height:56;filled:true
                    theme:vault.theme;typeface:vault.typeface
                    label:vault.controller.busy?"Зачекайте…":vault.controller.exists?"Розблокувати":"Створити"
                    enabled:!vault.controller.busy&&vault.controller.canUnlock&&vault.controller.screenReady&&
                        !master.tooLong&&(vault.controller.exists||!again.tooLong)&&
                        master.value.length>0&&(vault.controller.exists||master.value===again.value)
                    onClicked:loginPage.submit()
                }
                SettingText {
                    width:parent.width;height:88;theme:vault.theme;typeface:vault.typeface;role:"muted"
                    text:"Лише на цьому пристрої. Не пов’язано з паролями Chrome."
                    wrapMode:Text.WordWrap
                }
            }
        }
    }
    Component {
        id:editor
        VaultForm {
            theme:vault.theme;typeface:vault.typeface;controller:vault.controller;host:vault
            onKeyboardRequested:function(f,p,e,t){vault.forward(f,p,e,t)}
            onKeyboardHideRequested:vault.keyboardHideRequested()
        }
    }
    Component {
        id:listPage
        VaultList {
            theme:vault.theme;typeface:vault.typeface;controller:vault.controller;host:vault
            onKeyboardRequested:function(f,p,e,t){vault.forward(f,p,e,t)}
            onKeyboardHideRequested:vault.keyboardHideRequested()
        }
    }
}
