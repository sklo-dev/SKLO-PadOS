// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Програма «Паролі й ключі»: увесь простір під смугою стану.
FocusScope {
    id: vault
    objectName:"vaultProgram"
    required property var theme
    required property var controller
    readonly property string typeface: theme.fontFamily
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    function forward(f,p,e,t){keyboardRequested(f,p,e,t)}
    // true — щось закрито всередині; false — база замкнена й програму слід закрити.
    function back(){
        if(body.item&&body.item.back&&body.item.back())return true
        if(controller.unlocked)controller.lock()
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
    Column {
        id:top
        x:24;y:12;width:parent.width-48;spacing:8
        Item {
            width:parent.width;height:52
            Column {
                width:parent.width-(lockButton.visible?lockButton.width+12:0)
                TnText {
                    width:parent.width;height:32;theme:vault.theme;size:26;weight:Font.Bold
                    text:"Паролі й ключі"
                }
                TnText {
                    width:parent.width;height:20;theme:vault.theme;size:15;color:vault.theme.inkMuted
                    text:!vault.controller.available?"":vault.controller.unlocked?"Локальна зашифрована база":
                        vault.controller.exists?"Розблокувати базу":"Створити зашифровану базу"
                }
            }
            TnButton {
                id:lockButton
                objectName:"vaultLock"
                anchors.right:parent.right;width:170;height:48;theme:vault.theme
                visible:vault.controller.unlocked;label:"Заблокувати"
                onClicked:vault.controller.lock()
            }
        }
        TnText {
            objectName:"vaultStatus"
            width:parent.width;visible:!!text;elide:Text.ElideNone
            theme:vault.theme;size:15;wrapMode:Text.WordWrap
            color:vault.controller.error?vault.theme.danger:vault.theme.inkMuted
            text:vault.controller.cooldown>0?"Наступна спроба через "+vault.controller.cooldown+" с":
                 vault.controller.error||
                 // Поки видно банер буфера, той самий факт у рядку стану не повторюється.
                 (vault.controller.clipboardActive&&vault.controller.notice.startsWith("Скопійовано")?"":vault.controller.notice)||(!vault.controller.screenReady?"Екран вимкнено або стан недоступний":"")
        }
        TnText {
            objectName:"vaultConflicts"
            width:parent.width;visible:!!text;elide:Text.ElideNone
            theme:vault.theme;size:14;color:vault.theme.inkMuted;wrapMode:Text.WordWrap
            text:vault.controller.conflicts
        }
    }
    Loader {
        id:body
        x:24;y:top.y+top.height+10;width:parent.width-48
        height:Math.max(0,parent.height-y-(banner.visible?banner.height+20:12))
        sourceComponent:!vault.controller.available?missing:
            !vault.controller.unlocked?locked:
            Object.keys(vault.controller.draft).length?editor:
            Object.keys(vault.controller.card).length?cardPage:listPage
    }
    Rectangle {
        id:banner
        objectName:"vaultClipboardBanner"
        x:24;width:parent.width-48
        y:parent.height-height-12
        height:Math.max(64,message.implicitHeight+20)
        visible:vault.controller.clipboardActive||vault.controller.clipboardWarning!==""
        radius:vault.theme.radiusPanel
        color:vault.theme.warningSoft;border.width:1;border.color:vault.theme.warning
        Column {
            id:message
            x:16;anchors.verticalCenter:parent.verticalCenter;width:parent.width-clearButton.width-44
            TnText {
                objectName:"vaultClipboardText"
                width:parent.width;visible:!vault.controller.clipboardWarning
                theme:vault.theme;size:15;weight:Font.DemiBold;wrapMode:Text.WordWrap
                text:vault.controller.clipboardLabel+" у буфері"+
                    (vault.controller.clipboardSeconds>0?" · очищення через "+vault.controller.clipboardSeconds+" с":"")
            }
            TnText {
                objectName:"vaultClipboardWarning"
                width:parent.width;visible:!!text
                theme:vault.theme;size:15;weight:Font.DemiBold;wrapMode:Text.WordWrap;elide:Text.ElideNone
                text:vault.controller.clipboardWarning
            }
        }
        TnButton {
            id:clearButton
            objectName:"vaultClipboardClear"
            anchors.right:parent.right;anchors.rightMargin:8;anchors.verticalCenter:parent.verticalCenter
            width:170;height:48;theme:vault.theme;label:"Очистити зараз"
            onClicked:vault.controller.clearClipboardNow()
        }
    }
    Component {
        id:missing
        Column {
            spacing:12
            TnText {
                width:parent.width;theme:vault.theme;wrapMode:Text.WordWrap;elide:Text.ElideNone
                text:"Програма «Паролі й ключі» потребує бібліотек pykeepass і pyotp."
            }
            TnText {
                width:parent.width;theme:vault.theme;color:vault.theme.inkMuted;wrapMode:Text.WordWrap;elide:Text.ElideNone
                text:"Потрібні пакети: python3-pykeepass, python3-pyotp. Після встановлення перезапустіть оболонку."
            }
        }
    }
    Component {
        id:locked
        TnScroll {
            id:loginPage
            objectName:"vaultUnlockPage"
            function clearSecrets(){master.clear();again.clear()}
            function back(){
                if(master.dismissMenu()||again.dismissMenu())return true
                if(master.revealed||again.revealed){master.revealed=false;again.revealed=false;return true}
                return false
            }
            function submit(){
                if(!unlockButton.enabled)return
                const value=master.value, confirmation=again.value
                clearSecrets()
                vault.keyboardHideRequested()
                vault.controller.unlock(value,confirmation)
            }
            spacing:10
            TnText {
                objectName:"vaultCreationDescription"
                width:parent.width;visible:!vault.controller.exists
                theme:vault.theme;wrapMode:Text.WordWrap;elide:Text.ElideNone
                text:"Тут: паролі систем і програм, SSH- і API-ключі, коди 2FA"
            }
            Rectangle {
                width:parent.width;height:visible?loss.implicitHeight+20:0;visible:!vault.controller.exists
                radius:vault.theme.radiusPanel;color:vault.theme.dangerSoft
                border.width:1;border.color:vault.theme.danger
                TnText {
                    id:loss
                    x:14;y:10;width:parent.width-28
                    theme:vault.theme;color:vault.theme.danger;weight:Font.DemiBold;wrapMode:Text.WordWrap;elide:Text.ElideNone
                    text:"Якщо забудете головний пароль — відновити базу неможливо."
                }
            }
            TnText {
                width:parent.width;visible:vault.controller.exists
                theme:vault.theme;color:vault.theme.inkMuted;wrapMode:Text.WordWrap;elide:Text.ElideNone
                text:"Введіть головний пароль для доступу до локальної зашифрованої бази."
            }
            VaultField {
                id:master;fieldName:"vaultMaster";label:"Головний пароль";secret:true
                theme:vault.theme;typeface:vault.typeface;host:vault
                enabled:!vault.controller.busy&&vault.controller.screenReady
                onKeyboardRequested:function(f,p,e,t){vault.forward(f,p,e,t)}
                onActivity:vault.controller.touch()
                onAccepted:if(vault.controller.exists)loginPage.submit()
            }
            VaultStrength {
                visible:!vault.controller.exists&&master.value.length>0
                width:parent.width;theme:vault.theme;textName:"vaultStrength"
                score:vault.controller.strength(master.value)
            }
            TnText {
                objectName:"vaultMasterAdvice"
                width:parent.width;visible:!vault.controller.exists
                readonly property bool shortPassword:master.value.length>0&&!master.overLimit(master.value,11)
                theme:vault.theme;size:14;wrapMode:Text.WordWrap;elide:Text.ElideNone
                color:shortPassword?vault.theme.warning:vault.theme.inkMuted
                text:(shortPassword?"Короткий пароль. ":"")+"Радимо щонайменше 12 символів: короткий пароль легко підібрати, якщо хтось отримає копію файла бази."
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
            TnText {
                objectName:"vaultMismatch"
                width:parent.width;visible:!vault.controller.exists&&again.value.length>0&&again.value!==master.value
                theme:vault.theme;size:14;color:vault.theme.danger;text:"Паролі не збігаються."
            }
            TnButton {
                id:unlockButton;objectName:"vaultUnlock"
                width:parent.width;height:56;kind:"primary";theme:vault.theme;size:17
                label:vault.controller.busy?"Зачекайте…":vault.controller.exists?"Розблокувати":"Створити"
                enabled:!vault.controller.busy&&vault.controller.canUnlock&&vault.controller.screenReady&&
                    !master.tooLong&&(vault.controller.exists||!again.tooLong)&&
                    master.value.length>0&&(vault.controller.exists||master.value===again.value)
                onClicked:loginPage.submit()
            }
            TnText {
                width:parent.width;theme:vault.theme;size:14;color:vault.theme.inkMuted
                wrapMode:Text.WordWrap;horizontalAlignment:Text.AlignHCenter
                text:"Лише на цьому пристрої. Не пов’язано з паролями Chrome."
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
        id:cardPage
        VaultCard { theme:vault.theme;controller:vault.controller }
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
