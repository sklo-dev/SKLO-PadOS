// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: form
    objectName: "vaultEditor"
    required property var theme
    required property string typeface
    required property var controller
    required property Item host
    readonly property var record: controller.draft
    readonly property string kind: record.kind || ""
    property bool uriMode: false
    property bool generatorOpen: false
    property int lengthChoice: 24
    property var classes: [true,true,true,true]
    property int keyTypeIndex: Math.max(0,controller.keyTypes.indexOf(record.keyType || "Інше"))
    property int digits: record.digits===8?8:6
    property int period: record.period===60?60:30
    property string algorithm: record.algorithm || "SHA1"
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    function forward(f,p,e,t){keyboardRequested(f,p,e,t)}
    readonly property bool tooLong: titleField.tooLong || noteField.tooLong ||
        (kind==="password" && (loginField.tooLong || passwordField.tooLong || urlField.tooLong)) ||
        (kind==="key" && keyField.tooLong) ||
        (kind==="totp" && (uriMode ? uriField.tooLong : (issuerField.tooLong || accountField.tooLong || otpField.tooLong)))
    function clearSecrets(){
        keyboardHideRequested()
        titleField.clear();loginField.clear();passwordField.clear();urlField.clear()
        keyField.clear();uriField.clear();issuerField.clear();accountField.clear();otpField.clear();noteField.clear()
        generatorOpen=false
    }
    function save(){
        if(tooLong || controller.busy)return
        keyboardHideRequested()
        controller.saveEntry({title:titleField.value,login:loginField.value,
            secret:kind==="key"?keyField.value:kind==="totp"?otpField.value:passwordField.value,
            url:urlField.value,note:noteField.value,keyType:controller.keyTypes[keyTypeIndex],
            issuer:issuerField.value,account:accountField.value,digits:digits,period:period,
            algorithm:algorithm,uriMode:form.uriMode,uri:uriMode?uriField.value:""})
    }
    Flickable {
        id: scroll
        anchors.fill:parent; clip:true; contentWidth:width
        contentHeight:column.height+16;boundsBehavior:Flickable.StopAtBounds
        enabled:!form.controller.busy
        onMovementStarted:form.controller.touch()
        Column {
            id:column; width:scroll.width; spacing:8
            Row {
                width:parent.width;spacing:8
                SettingButton {
                    width:(parent.width-8)/2;height:56;theme:form.theme;typeface:form.typeface;label:"Скасувати"
                    onClicked:{form.keyboardHideRequested();form.controller.cancelEditor()}
                }
                SettingButton {
                    objectName:"vaultSave";width:(parent.width-8)/2;height:56;filled:true
                    theme:form.theme;typeface:form.typeface;label:"Зберегти"
                    enabled:!form.tooLong
                    onClicked:form.save()
                }
            }
            VaultField {
                id:titleField;fieldName:"vaultTitle";label:"Назва";value:form.record.title||""
                theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            VaultField {
                id:loginField;visible:form.kind==="password";fieldName:"vaultLogin";label:"Логін";limit:1024
                value:form.record.login||"";theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            VaultField {
                id:passwordField;visible:form.kind==="password";fieldName:"vaultPassword";label:"Пароль"
                secret:true;limit:65536;value:form.kind==="password"?(form.record.secret||""):""
                theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            SettingButton {
                width:parent.width;height:52;visible:form.kind==="password"
                theme:form.theme;typeface:form.typeface;label:form.generatorOpen?"Закрити генератор":"Генератор паролів"
                onClicked:{form.generatorOpen=!form.generatorOpen;form.controller.touch()}
            }
            Column {
                width:parent.width;spacing:8;visible:form.kind==="password"&&form.generatorOpen
                Row {
                    width:parent.width;spacing:8
                    SettingButton{width:72;height:52;label:"−";theme:form.theme;typeface:form.typeface;enabled:form.lengthChoice>12;onClicked:form.lengthChoice--}
                    SettingText {width:parent.width-160;height:52;theme:form.theme;typeface:form.typeface;text:"Довжина: "+form.lengthChoice;horizontalAlignment:Text.AlignHCenter}
                    SettingButton{width:72;height:52;label:"+";theme:form.theme;typeface:form.typeface;enabled:form.lengthChoice<128;onClicked:form.lengthChoice++}
                }
                Repeater {
                    model:["Малі літери","Великі літери","Цифри","Спеціальні символи"]
                    SettingButton {
                        required property int index;required property string modelData
                        width:column.width;height:48;theme:form.theme;typeface:form.typeface
                        label:(form.classes[index]?"✓  ":"□  ")+modelData
                        onClicked:{const c=form.classes.slice();c[index]=!c[index];form.classes=c;form.controller.touch()}
                    }
                }
                SettingButton {
                    width:parent.width;height:56;filled:true;theme:form.theme;typeface:form.typeface;label:"Згенерувати"
                    onClicked:{
                        const c=form.classes
                        const result=form.controller.generate(form.lengthChoice,c[0],c[1],c[2],c[3])
                        if(result)passwordField.value=result
                    }
                }
            }
            VaultField {
                id:urlField;visible:form.kind==="password";fieldName:"vaultUrl";label:"Адреса";limit:4096
                value:form.record.url||"";theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            SettingButton {
                width:parent.width;height:56;visible:form.kind==="key";theme:form.theme;typeface:form.typeface
                label:"Тип: "+form.controller.keyTypes[form.keyTypeIndex]+"  ▾"
                onClicked:{form.keyTypeIndex=(form.keyTypeIndex+1)%form.controller.keyTypes.length;form.controller.touch()}
            }
            VaultTextArea {
                id:keyField;visible:form.kind==="key";fieldName:"vaultKey";label:"Значення ключа";secret:true
                limit:65536;value:form.kind==="key"?(form.record.secret||""):""
                theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            SettingText {
                objectName:"vaultOtpInvalid"
                width:parent.width;theme:form.theme;typeface:form.typeface;role:"criticalFill"
                visible:form.kind==="totp" && form.record.otpInvalid===true
                text:"Непридатний код. Введіть новий секрет або вставте URI."
            }
            Row {
                width:parent.width;spacing:8;visible:form.kind==="totp"
                SettingButton {
                    width:(parent.width-8)/2;height:56;theme:form.theme;typeface:form.typeface;filled:!form.uriMode
                    label:"Вручну";onClicked:{form.uriMode=false;form.keyboardHideRequested();form.controller.touch()}
                }
                SettingButton {
                    width:(parent.width-8)/2;height:56;theme:form.theme;typeface:form.typeface;filled:form.uriMode
                    label:"Вставити URI";onClicked:{form.uriMode=true;form.keyboardHideRequested();form.controller.touch()}
                }
            }
            VaultField {
                id:uriField;visible:form.kind==="totp"&&form.uriMode;fieldName:"vaultOtpUri";label:"otpauth://totp/…";secret:true;limit:4096
                theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            SettingButton {
                visible:form.kind==="totp"&&form.uriMode;width:parent.width;height:52;theme:form.theme;typeface:form.typeface;label:"Вставити з буфера"
                onClicked:uriField.paste()
            }
            VaultField {
                id:issuerField;visible:form.kind==="totp"&&!form.uriMode;fieldName:"vaultIssuer";label:"Видавець"
                value:form.record.issuer||"";theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            VaultField {
                id:accountField;visible:form.kind==="totp"&&!form.uriMode;fieldName:"vaultAccount";label:"Обліковий запис (або назва)"
                value:form.record.account||"";theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            VaultField {
                id:otpField;visible:form.kind==="totp"&&!form.uriMode;fieldName:"vaultOtpSecret";label:"Секрет Base32";secret:true;limit:1024
                value:form.kind==="totp"?(form.record.secret||""):"";theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
            Row {
                width:parent.width;spacing:8;visible:form.kind==="totp"&&!form.uriMode
                SettingButton {
                    width:(parent.width-16)/3;height:56;theme:form.theme;typeface:form.typeface
                    label:form.digits+" цифр";onClicked:{form.digits=form.digits===6?8:6;form.controller.touch()}
                }
                SettingButton {
                    width:(parent.width-16)/3;height:56;theme:form.theme;typeface:form.typeface
                    label:form.period+" с";onClicked:{form.period=form.period===30?60:30;form.controller.touch()}
                }
                SettingButton {
                    width:(parent.width-16)/3;height:56;theme:form.theme;typeface:form.typeface
                    label:form.algorithm;onClicked:{const a=["SHA1","SHA256","SHA512"];form.algorithm=a[(a.indexOf(form.algorithm)+1)%3];form.controller.touch()}
                }
            }
            VaultTextArea {
                id:noteField;fieldName:"vaultNote";label:"Нотатка";value:form.record.note||""
                theme:form.theme;typeface:form.typeface;host:form.host
                onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
                onActivity:form.controller.touch()
            }
        }
    }
}
