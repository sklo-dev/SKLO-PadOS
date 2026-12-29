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
    readonly property bool isNew: !record.id
    property bool uriMode: false
    property bool generatorOpen: false
    property bool confirmDiscard: false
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
    readonly property bool dirty: {
        const r=record
        const changed=(value,key)=>value!==(r[key]||"")
        if(changed(titleField.value,"title")||changed(noteField.value,"note"))return true
        if(kind==="password")return changed(loginField.value,"login")||changed(passwordField.value,"secret")||changed(urlField.value,"url")
        if(kind==="key")return changed(keyField.value,"secret")||controller.keyTypes[keyTypeIndex]!==(r.keyType||"Інше")
        if(uriMode&&uriField.value!=="")return true
        return changed(issuerField.value,"issuer")||changed(accountField.value,"account")||changed(otpField.value,"secret")||
            digits!==(r.digits===8?8:6)||period!==(r.period===60?60:30)||algorithm!==(r.algorithm||"SHA1")
    }
    readonly property var inputs: [titleField,loginField,passwordField,urlField,keyField,uriField,issuerField,accountField,otpField,noteField]
    function closeGenerator(){generator.clear();generatorOpen=false}
    function clearSecrets(){
        keyboardHideRequested()
        titleField.clear();loginField.clear();passwordField.clear();urlField.clear()
        keyField.clear();uriField.clear();issuerField.clear();accountField.clear();otpField.clear();noteField.clear()
        closeGenerator()
        confirmDiscard=false
    }
    function requestCancel(){
        keyboardHideRequested()
        if(dirty&&!controller.busy)confirmDiscard=true
        else controller.cancelEditor()
    }
    function back(){
        if(confirmDiscard){confirmDiscard=false;return true}
        for(const field of inputs)if(field.dismissMenu())return true
        if(generatorOpen){closeGenerator();return true}
        let hidden=false
        for(const field of [passwordField,keyField,uriField,otpField])if(field.revealed){field.revealed=false;hidden=true}
        if(hidden)return true
        requestCancel()
        return true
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
    Row {
        id:head
        width:parent.width;spacing:12
        TnButton {
            objectName:"vaultCancel"
            width:(parent.width-12)/2;height:52;theme:form.theme;label:"Скасувати"
            enabled:!form.controller.busy
            onClicked:form.requestCancel()
        }
        TnButton {
            objectName:"vaultSave";width:(parent.width-12)/2;height:52;kind:"primary"
            theme:form.theme;label:"Зберегти"
            enabled:!form.tooLong&&!form.controller.busy
            onClicked:form.save()
        }
    }
    TnScroll {
        id: scroll
        y:64;width:parent.width;height:Math.max(0,parent.height-y)
        enabled:!form.controller.busy
        onMovementStarted:form.controller.touch()
        TnText {
            width:parent.width;height:28;theme:form.theme;size:19;weight:Font.Bold
            text:(form.isNew?"Новий ":"Редагування: ")+(form.kind==="totp"?"код 2FA":form.kind==="key"?"ключ":form.isNew?"запис":"пароль")
        }
        Row {
            width:parent.width;spacing:8;visible:form.isNew&&form.kind!=="totp"
            Repeater {
                model:[["password","Пароль"],["key","Ключ SSH / API"]]
                TnButton {
                    required property var modelData
                    objectName:"vaultType-"+modelData[0]
                    width:(parent.width-8)/2;height:46;theme:form.theme;label:modelData[1]
                    kind:form.kind===modelData[0]?"primary":"alt"
                    onClicked:if(form.kind!==modelData[0]){
                        form.keyboardHideRequested();form.closeGenerator()
                        form.controller.setDraftKind(modelData[0],titleField.value,noteField.value)
                    }
                }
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
            value:form.record.login||"";theme:form.theme;typeface:form.typeface;host:form.host;mono:true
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
        VaultStrength {
            visible:form.kind==="password"&&passwordField.value.length>0
            width:parent.width;theme:form.theme;textName:"vaultPasswordStrength"
            score:form.controller.strength(passwordField.value)
        }
        TnButton {
            objectName:"vaultGeneratorToggle"
            width:parent.width;height:48;visible:form.kind==="password"
            theme:form.theme;kind:form.generatorOpen?"soft":"alt"
            label:form.generatorOpen?"Закрити генератор":"Генератор паролів"
            onClicked:{
                form.keyboardHideRequested()
                if(form.generatorOpen)form.closeGenerator()
                else {form.generatorOpen=true;generator.regenerate()}
                form.controller.touch()
            }
        }
        VaultGenerator {
            id:generator
            width:parent.width;visible:form.kind==="password"&&form.generatorOpen
            theme:form.theme;controller:form.controller
            onChosen:function(value){passwordField.value=value;form.closeGenerator()}
        }
        VaultField {
            id:urlField;visible:form.kind==="password";fieldName:"vaultUrl";label:"Адреса";limit:4096
            value:form.record.url||"";theme:form.theme;typeface:form.typeface;host:form.host;mono:true
            onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
            onActivity:form.controller.touch()
        }
        Flow {
            width:parent.width;spacing:8;visible:form.kind==="key"
            Repeater {
                model:form.controller.keyTypes
                TnButton {
                    required property int index;required property string modelData
                    objectName:"vaultKeyType-"+index
                    height:46;theme:form.theme;label:modelData
                    kind:form.keyTypeIndex===index?"primary":"alt"
                    onClicked:{form.keyTypeIndex=index;form.controller.touch()}
                }
            }
        }
        VaultTextArea {
            id:keyField;visible:form.kind==="key";fieldName:"vaultKey";label:"Значення ключа";secret:true
            limit:65536;value:form.kind==="key"?(form.record.secret||""):""
            theme:form.theme;typeface:form.typeface;host:form.host
            onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
            onActivity:form.controller.touch()
        }
        TnText {
            objectName:"vaultOtpInvalid"
            width:parent.width;theme:form.theme;color:form.theme.danger;size:15;wrapMode:Text.WordWrap
            visible:form.kind==="totp" && form.record.otpInvalid===true
            text:"Непридатний код. Введіть новий секрет або вставте URI."
        }
        Row {
            width:parent.width;spacing:8;visible:form.kind==="totp"
            TnButton {
                objectName:"vaultOtpManual"
                width:(parent.width-8)/2;height:48;theme:form.theme;kind:form.uriMode?"alt":"primary"
                label:"Вручну";onClicked:{form.uriMode=false;form.keyboardHideRequested();form.controller.touch()}
            }
            TnButton {
                objectName:"vaultOtpUriMode"
                width:(parent.width-8)/2;height:48;theme:form.theme;kind:form.uriMode?"primary":"alt"
                label:"Вставити URI";onClicked:{form.uriMode=true;form.keyboardHideRequested();form.controller.touch()}
            }
        }
        VaultField {
            id:uriField;visible:form.kind==="totp"&&form.uriMode;fieldName:"vaultOtpUri";label:"otpauth://totp/…";secret:true;limit:4096
            theme:form.theme;typeface:form.typeface;host:form.host
            onKeyboardRequested:function(f,p,e,t){form.forward(f,p,e,t)}
            onActivity:form.controller.touch()
        }
        TnButton {
            visible:form.kind==="totp"&&form.uriMode;width:parent.width;height:48;theme:form.theme;kind:"alt";label:"Вставити з буфера"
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
            TnButton {
                width:(parent.width-16)/3;height:48;theme:form.theme;kind:"alt"
                label:form.digits+" цифр";onClicked:{form.digits=form.digits===6?8:6;form.controller.touch()}
            }
            TnButton {
                width:(parent.width-16)/3;height:48;theme:form.theme;kind:"alt"
                label:form.period+" с";onClicked:{form.period=form.period===30?60:30;form.controller.touch()}
            }
            TnButton {
                width:(parent.width-16)/3;height:48;theme:form.theme;kind:"alt"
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
    TnConfirm {
        objectName:"vaultDiscardDialog"
        parent:form.host;anchors.fill:parent;z:20;visible:form.confirmDiscard
        theme:form.theme;message:"Закрити без збереження? Зміни буде втрачено.";acceptText:"Закрити"
        onAccepted:{form.confirmDiscard=false;form.controller.cancelEditor()}
        onRejected:form.confirmDiscard=false
    }
}
