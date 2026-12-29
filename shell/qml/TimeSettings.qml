// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

TnScroll {
    id:page
    objectName:"timeSettings"
    required property var theme
    property var controller:null
    property bool blocked:false
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    signal displayRequested()
    readonly property var clockState:controller&&controller.data.time?controller.data.time:({available:false,ntp:false,synchronized:false,timezone:"",timezone_mode:"manual",location_current:false,utc:0})
    readonly property var prefs:controller&&controller.data.timePrefs?controller.data.timePrefs:({format24:true,style:"large"})
    readonly property bool busy:blocked||!controller||controller.busy
    property var zones:[]
    property bool searching:false
    property bool manual:false
    spacing: 16
    function updateZones() { zones=controller?controller.timeZones(zoneInput.text):[] }
    function showKeyboard(field,purpose,enterLabel,terminalTarget) {page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}
    function hideKeyboard() {page.keyboardHideRequested();page.forceActiveFocus()}
    // «Назад»: меню тексту, тоді відкритий пошук поясу чи ручний час.
    function back() {
        if(manualInput.menuOpen||zoneInput.menuOpen){manualInput.dismissMenu();zoneInput.dismissMenu();return true}
        if(searching){searching=false;hideKeyboard();return true}
        if(manual){manual=false;hideKeyboard();return true}
        return false
    }
    SettingsCard {
        theme: page.theme; title: "Системний час"
        TnText {width:parent.width;wrapMode:Text.Wrap;theme:page.theme;size:17;weight:Font.DemiBold;text:!page.clockState.available?"Помічник часу недоступний.":page.clockState.ntp?(page.clockState.synchronized?"Автоматично · синхронізовано":"Автоматично · очікування синхронізації"):"Ручний режим"}
        TnButton {objectName:"timeNtp";width:parent.width;height:52;theme:page.theme;kind:"soft";label:page.clockState.ntp?"Вимкнути автоматичний час":"Увімкнути автоматичний час";enabled:!page.busy&&page.clockState.available;onClicked:{page.manual=false;page.controller.setNtp(!page.clockState.ntp)}}
        TnButton {objectName:"timeManual";width:parent.width;height:52;theme:page.theme;kind:"alt";label:"Установити дату й час вручну";enabled:!page.busy&&page.clockState.available&&!page.clockState.ntp;onClicked:{page.manual=!page.manual;if(page.manual)manualInput.text=page.controller.manualTimeText()}}
        Column {
            width:parent.width;spacing:8;visible:page.manual&&!page.clockState.ntp
            TnText {width:parent.width;wrapMode:Text.Wrap;theme:page.theme;size:14;color:page.theme.inkMuted;text:"РРРР-ММ-ДД ГГ:ХХ · місцевий час у вибраному поясі"}
            SettingsField {
                id:manualInput;width:parent.width;theme:page.theme;host:page
                inputName:"manualTime";purpose:"datetime";maximumLength:16
                onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { page.showKeyboard(field,purpose,enterLabel,terminalTarget) }
            }
            TnButton {objectName:"timeApply";width:parent.width;height:52;theme:page.theme;kind:"primary";label:"Підтвердити зміну часу";enabled:!page.busy&&page.clockState.available&&!page.clockState.ntp&&manualInput.text.length===16;onClicked:{page.hideKeyboard();page.controller.prepareTime(manualInput.text.replace(" ","T"))}}
        }
    }
    SettingsCard {
        theme: page.theme; title: "Часовий пояс"
        note: "Автоматично за місцем: недоступно. Немає локальної географічної бази часових поясів."
        TnText {width:parent.width;wrapMode:Text.Wrap;theme:page.theme;size:17;weight:Font.DemiBold;text:page.clockState.available?page.clockState.timezone+(page.clockState.timezone_mode==="location"?" · за місцем":" · вручну"):"Невідомий"}
        TnButton {objectName:"timeZoneSearch";width:parent.width;height:52;theme:page.theme;kind:"alt";label:page.searching?"Закрити пошук":"Вибрати пояс вручну";enabled:!page.busy&&page.clockState.available;onClicked:{page.searching=!page.searching;if(page.searching)page.updateZones();else page.hideKeyboard()}}
        Column {
            width:parent.width;spacing:8;visible:page.searching
            SettingsField {
                id:zoneInput;width:parent.width;theme:page.theme;host:page
                inputName:"zoneQuery";purpose:"search";enterLabel:"Шукати";maximumLength:128
                onTextChanged:zoneDelay.restart()
                onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { page.showKeyboard(field,purpose,enterLabel,terminalTarget) }
                Timer {id:zoneDelay;interval:250;onTriggered:page.updateZones()}
            }
            ListView {
                objectName:"timeZoneList"
                width:parent.width;height:Math.min(280,contentHeight);clip:true;model:page.zones;spacing:4
                delegate:TnButton {
                    required property var modelData
                    width:ListView.view ? ListView.view.width : 0;height:48;theme:page.theme;kind:"alt";label:modelData.label+" · "+modelData.id;elide:Text.ElideRight
                    enabled:!page.busy;onClicked:{page.hideKeyboard();page.controller.setTimezone(modelData.id);page.searching=false}
                }
            }
        }
    }
    SettingsCard {
        objectName: "timeFormat"
        theme: page.theme; title: "Вигляд годинника"
        Row {
            width:parent.width;spacing:8
            Repeater {
                model:[true,false]
                TnButton {required property bool modelData;objectName:modelData?"clock24":"clock12";width:(parent.width-8)/2;height:52;theme:page.theme;label:modelData?"24 години":"12 годин";kind:page.prefs.format24===modelData?"primary":"alt";enabled:!page.busy;onClicked:page.controller.setTimeDisplay(modelData,page.prefs.style)}
            }
        }
        TnButton {objectName:"timeClockSize";width:parent.width;height:52;theme:page.theme;kind:"plain";label:"Розмір годинника на Домівці — в «Екран і тема» ›";size:14;enabled:!page.blocked;onClicked:page.displayRequested()}
    }
}
