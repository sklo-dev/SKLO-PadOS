// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Flickable {
    id:page
    objectName:"timeSettings"
    required property var theme
    required property string typeface
    property var controller:null
    property bool blocked:false
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    readonly property var clockState:controller&&controller.data.time?controller.data.time:({available:false,ntp:false,synchronized:false,timezone:"",timezone_mode:"manual",location_current:false,utc:0})
    readonly property var prefs:controller&&controller.data.timePrefs?controller.data.timePrefs:({format24:true,style:"large"})
    readonly property bool busy:blocked||!controller||controller.busy
    property var zones:[]
    property bool searching:false
    property bool manual:false
    contentWidth:width;contentHeight:body.height;clip:true;boundsBehavior:Flickable.StopAtBounds
    function updateZones() { zones=controller?controller.timeZones(zoneInput.text):[] }
    function showKeyboard(field,purpose,enterLabel,terminalTarget) {page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}
    function hideKeyboard() {page.keyboardHideRequested();page.forceActiveFocus()}
    Column {
        id:body;width:parent.width;spacing:14
        SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline;text:"Системний час"}
        SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:!page.clockState.available?"Помічник часу недоступний.":page.clockState.ntp?(page.clockState.synchronized?"Автоматично · синхронізовано":"Автоматично · очікування синхронізації"):"Ручний режим"}
        SettingButton {objectName:"timeNtp";width:parent.width;height:56;theme:page.theme;typeface:page.typeface;filled:true;label:page.clockState.ntp?"Вимкнути автоматичний час":"Увімкнути автоматичний час";enabled:!page.busy&&page.clockState.available;onClicked:{page.manual=false;page.controller.setNtp(!page.clockState.ntp)}}
        SettingButton {objectName:"timeManual";width:parent.width;height:56;theme:page.theme;typeface:page.typeface;label:"Установити дату й час вручну";enabled:!page.busy&&page.clockState.available&&!page.clockState.ntp;onClicked:{page.manual=!page.manual;if(page.manual)manualInput.text=page.controller.manualTimeText()}}
        Column {
            width:parent.width;spacing:8;visible:page.manual&&!page.clockState.ntp
            SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"РРРР-ММ-ДД ГГ:ХХ · місцевий час у вибраному поясі"}
            Rectangle {
                width:parent.width;height:56;radius:12;color:page.theme.colorFor("card")
                TextInput {id:manualInput; property string keyboardPurpose: "datetime"; property string keyboardEnter: "Готово";objectName:"manualTime";anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:16;clip:true;selectByMouse:true}
                TextHold {field:manualInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { page.showKeyboard(field,purpose,enterLabel,terminalTarget) }}
            }
            SettingButton {width:parent.width;height:56;theme:page.theme;typeface:page.typeface;label:"Підтвердити зміну часу";filled:true;enabled:!page.busy&&page.clockState.available&&!page.clockState.ntp&&manualInput.text.length===16;onClicked:{page.hideKeyboard();page.controller.prepareTime(manualInput.text.replace(" ","T"))}}
        }
        SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline;text:"Часовий пояс"}
        SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:page.clockState.available?page.clockState.timezone+(page.clockState.timezone_mode==="location"?" · за місцем":" · вручну"):"Невідомий"}
        SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;role:"muted";text:"Автоматично за місцем: недоступно. Немає локальної географічної бази часових поясів."}
        SettingButton {objectName:"timeZoneSearch";width:parent.width;height:56;theme:page.theme;typeface:page.typeface;label:page.searching?"Закрити пошук":"Вибрати пояс вручну";enabled:!page.busy&&page.clockState.available;onClicked:{page.searching=!page.searching;if(page.searching)page.updateZones();else page.hideKeyboard()}}
        Column {
            width:parent.width;spacing:8;visible:page.searching
            Rectangle {
                width:parent.width;height:56;radius:12;color:page.theme.colorFor("card")
                TextInput {id:zoneInput; property string keyboardPurpose: "search"; property string keyboardEnter: "Шукати";objectName:"zoneQuery";anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:128;clip:true;selectByMouse:true;onTextChanged:zoneDelay.restart()}
                TextHold {field:zoneInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested: function(field,purpose,enterLabel,terminalTarget) { page.showKeyboard(field,purpose,enterLabel,terminalTarget) }}
                Timer {id:zoneDelay;interval:250;onTriggered:page.updateZones()}
            }
            ListView {
                width:parent.width;height:Math.min(280,contentHeight);clip:true;model:page.zones;spacing:4
                delegate:SettingButton {
                    required property var modelData
                    width:ListView.view ? ListView.view.width : 0;height:48;theme:page.theme;typeface:page.typeface;label:modelData.label+" · "+modelData.id;elide:Text.ElideRight
                    enabled:!page.busy;onClicked:{page.hideKeyboard();page.controller.setTimezone(modelData.id);page.searching=false}
                }
            }
        }
        SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline;text:"Вигляд годинника"}
        Row {
            width:parent.width;spacing:8
            Repeater {
                model:[true,false]
                SettingButton {required property bool modelData;width:(body.width-8)/2;height:56;theme:page.theme;typeface:page.typeface;label:modelData?"24 години":"12 годин";filled:page.prefs.format24===modelData;enabled:!page.busy;onClicked:page.controller.setTimeDisplay(modelData,page.prefs.style)}
            }
        }
        Row {
            width:parent.width;spacing:8
            Repeater {
                model:[{id:"large",label:"Великий"},{id:"compact",label:"Стриманий"}]
                SettingButton {required property var modelData;width:(body.width-8)/2;height:56;theme:page.theme;typeface:page.typeface;label:modelData.label;filled:page.prefs.style===modelData.id;enabled:!page.busy;onClicked:page.controller.setTimeDisplay(page.prefs.format24,modelData.id)}
            }
        }
    }
}
