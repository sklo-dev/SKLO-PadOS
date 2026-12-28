// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TimeDisplay.js" as TimeDisplay

Item {
    id: page
    objectName:"alarmPage"
    required property var theme
    required property string typeface
    property bool format24:true
    required property var controller
    signal keyboardRequested(var field,string purpose,string enterLabel,var terminalTarget)
    signal keyboardHideRequested()
    readonly property var dayNames:["Пн","Вт","Ср","Чт","Пт","Сб","Нд"]
    enabled:!controller.alarmSaving
    property string editing:""
    property bool editor:false
    property var menuRow:null
    property point menuPoint:Qt.point(0,0)
    property var days:[0,1,2,3,4,5,6]
    property string melody:"alarm-clock-elapsed"
    property int snoozeMinutes:9
    property int alarmVolume:80
    property var testRow:null
    property var next:({})
    function pad(v){return String(v).padStart(2,"0")}
    function timeText(row){return TimeDisplay.format(pad(row.hour)+":"+pad(row.minute),format24)}
    function daysLabel(list){return list.length===7?"Щодня":list.map(d=>dayNames[d]).join(" ")}
    function melodyName(id){const found=controller.alarmMelodies.find(r=>r.id===id);return found?found.label:"Запасний сигнал"}
    function refreshNext(){next=controller.nextAlarm()}
    Component.onCompleted:refreshNext()
    function edit(row){
        stopTest()
        editing=row?row.id:""
        alarmHour.value=row?row.hour:7
        alarmMinute.value=row?row.minute:0
        days=row?row.days.slice():[0,1,2,3,4,5,6]
        alarmTitle.text=row?row.title||"Будильник":"Будильник"
        melody=row?row.melody||"alarm-clock-elapsed":"alarm-clock-elapsed"
        snoozeMinutes=row?row.snooze_minutes||9:9
        alarmVolume=row?row.alarm_volume||80:80
        editor=true;formScroll.contentY=0
    }
    function reset(){
        editor=false;editing="";menuRow=null
        controller.stopAlarmPreview();keyboardHideRequested()
    }
    // Пробний дзвінок: лише показ і прослуховування, стан будильників не змінюється.
    function startTest(row){
        testRow=row
        controller.previewAlarm(row.melody||"alarm-clock-elapsed",row.alarm_volume||80)
    }
    function stopTest(){
        if(!testRow)return
        testRow=null;controller.stopAlarmPreview()
    }
    function back(){
        if(testRow){stopTest();return true}
        if(menuRow){menuRow=null;return true}
        if(editor){if(!controller.alarmSaving)reset();return true}
        return false
    }
    Component.onDestruction:if(page.controller)page.controller.stopAlarmPreview()
    onEnabledChanged:if(!enabled&&controller)controller.stopAlarmPreview()
    onVisibleChanged:if(!visible&&controller){testRow=null;controller.stopAlarmPreview()}
    Connections {
        target:page.controller
        function onClockChanged(){page.refreshNext()}
        function onRingingChanged(){if(page.controller.ringing)page.testRow=null}
        function onAlarmSavingChanged(){if(page.controller.alarmSaving)page.menuRow=null}
        function onAlarmFormSaved(){page.reset()}
        function onAlarmsChanged(){
            page.refreshNext()
            if(page.editing&&!page.controller.alarms.some(r=>r.id===page.editing))page.reset()
        }
    }
    Item {
        anchors.fill:parent;visible:!page.editor
        TnText {y:16;theme:page.theme;size:26;weight:Font.Bold;text:"Будильник"}
        TnText {
            objectName:"alarmNext"
            y:52;width:parent.width-add.width-16;theme:page.theme;color:page.theme.inkMuted
            text:page.next.time?"Найближчий о "+TimeDisplay.format(page.next.time,page.format24)+" · "+page.next.text:
                 page.controller.alarms.length?"Усі будильники вимкнено":"Активних будильників немає"
        }
        TnButton {
            id:add;objectName:"alarmAdd";anchors.right:parent.right;y:20;height:52
            theme:page.theme;kind:"primary";label:"+ Новий будильник"
            onClicked:page.edit(null)
        }
        Rectangle {
            id:note;y:88;width:parent.width;height:64;radius:page.theme.radiusPanel
            color:page.theme.surface;border.width:1;border.color:page.theme.border
            TnText {
                x:16;width:parent.width-32;height:parent.height;theme:page.theme;size:14;color:page.theme.inkMuted
                wrapMode:Text.Wrap;maximumLineCount:2
                text:page.controller.wakeAvailable?"Пробудження зі сну підтримується.":
                     page.controller.wakeError||"Пробудження зі сну ще не підтверджено. Спрацювання під час неспання."
            }
        }
        ListView {
            id:list;y:168;width:parent.width;height:Math.max(0,parent.height-y)
            clip:true;spacing:12;model:page.controller.alarms
            delegate:Rectangle {
                id:row;objectName:"alarmRow";required property var modelData
                width:list.width;height:128;radius:page.theme.radiusLarge;color:page.theme.surface
                border.width:1;border.color:modelData.enabled?page.theme.borderStrong:page.theme.border
                Item {
                    width:parent.width-144;height:parent.height;opacity:row.modelData.enabled?1:.65
                    TnText {
                        x:20;y:10;width:parent.width-24;height:52;theme:page.theme;mono:true;size:42;weight:Font.Bold
                        objectName:"alarmDisplayTime";text:page.timeText(row.modelData)
                    }
                    TnText {
                        x:20;y:66;width:parent.width-24;height:24;theme:page.theme;size:16;weight:Font.DemiBold
                        text:(row.modelData.title||"Будильник")+" · "+page.daysLabel(row.modelData.days)
                    }
                    TnText {
                        x:20;y:92;width:parent.width-24;height:22;theme:page.theme;size:14;color:page.theme.inkMuted
                        text:"Відкладення "+(row.modelData.snooze_minutes||9)+" хв · Гучність "+(row.modelData.alarm_volume||80)+" % · "+
                             page.melodyName(row.modelData.melody||"alarm-clock-elapsed")
                    }
                    TapHandler {
                        gesturePolicy:TapHandler.DragThreshold;longPressThreshold:.5
                        property bool held:false
                        onPressedChanged:if(pressed)held=false
                        onLongPressed:{
                            held=true;page.menuPoint=row.mapToItem(page,row.width/2,row.height/2);page.menuRow=row.modelData
                        }
                        onTapped:if(!held)page.edit(row.modelData)
                    }
                }
                TnButton {
                    objectName:"alarmTestButton"
                    x:parent.width-136;y:(parent.height-height)/2;width:44;theme:page.theme;icon:"bell"
                    accessibleName:"Перевірити дзвінок"
                    onClicked:page.startTest(row.modelData)
                }
                AlarmToggle {
                    objectName:"alarmToggle";x:parent.width-82;y:(parent.height-height)/2;width:72;height:48
                    theme:page.theme;checked:row.modelData.enabled
                    onToggled:page.controller.alarmToggle(row.modelData.id)
                }
            }
        }
        Rectangle {
            anchors.fill:list;visible:list.count===0;radius:page.theme.cardRadius
            color:page.theme.surface;border.width:1;border.color:page.theme.border
            Column {
                anchors.centerIn:parent;width:420;spacing:16
                Rectangle {
                    anchors.horizontalCenter:parent.horizontalCenter;width:64;height:64;radius:page.theme.radiusPanel
                    color:page.theme.accentSoft
                    TnIcon {anchors.centerIn:parent;width:32;name:"bell";ink:page.theme.accent}
                }
                TnText {width:parent.width;theme:page.theme;size:22;weight:Font.Bold;text:"Немає будильників";horizontalAlignment:Text.AlignHCenter}
                TnText {
                    width:parent.width;theme:page.theme;color:page.theme.inkMuted;wrapMode:Text.Wrap;horizontalAlignment:Text.AlignHCenter
                    text:"Додайте перший будильник із потрібними днями повторення, мелодією та інтервалом відкладення."
                }
            }
        }
    }
    Loader {
        anchors.fill:parent;z:2;active:!!page.menuRow&&!page.controller.alarmSaving&&!page.editor
        sourceComponent:DockContextMenu {
            objectName:"alarmContextMenu";theme:page.theme;typeface:page.typeface
            title:page.menuRow?page.timeText(page.menuRow):""
            anchorX:page.menuPoint.x;bottomLimit:Math.min(height-8,Math.max(210,page.menuPoint.y+180))
            rows:[{action:"edit",label:"Редагувати",enabled:true,conId:""},{action:"trash",label:"Видалити",enabled:true,conId:""}]
            onDismissed:page.menuRow=null
            onChosen:function(action,conId){
                if(!page.menuRow)return
                const ident=page.menuRow.id;page.menuRow=null
                const row=page.controller.alarms.find(r=>r.id===ident)
                if(!row)return
                if(action==="edit")page.edit(row)
                else if(action==="trash")page.controller.alarmDelete(ident)
            }
        }
    }
    Item {
        anchors.fill:parent;visible:page.editor
        TnText {
            y:16;width:parent.width-300;height:52;theme:page.theme;size:24;weight:Font.Bold
            text:page.editing?"Редагувати будильник":"Новий будильник"
        }
        Row {
            anchors.right:parent.right;y:18;spacing:12
            TnButton {objectName:"alarmCancel";height:48;width:130;theme:page.theme;label:"Скасувати";onClicked:page.reset()}
            TnButton {
                objectName:"alarmSave";height:48;width:130;theme:page.theme;kind:"primary";label:"Зберегти"
                enabled:page.days.length>0&&page.controller.alarmsAvailable&&alarmTitle.text.trim().length>0
                onClicked:{
                    page.keyboardHideRequested()
                    page.controller.alarmSave(page.editing,alarmHour.value,alarmMinute.value,page.days,
                        alarmTitle.text,page.melody,page.snoozeMinutes,page.alarmVolume)
                }
            }
        }
        TnScroll {
            id:formScroll;objectName:"alarmEditor";y:84;width:parent.width;height:parent.height-y;spacing:16
            Rectangle {
                width:parent.width;height:timeColumn.height+40;radius:page.theme.cardRadius
                color:page.theme.surface;border.width:1;border.color:page.theme.border
                Column {
                    id:timeColumn;x:20;y:20;width:parent.width-40;spacing:12
                    TnText {theme:page.theme;color:page.theme.inkMuted;weight:Font.DemiBold;text:"Назва"}
                    TnField {
                        id:alarmTitle;width:parent.width;inputName:"alarmTitle";theme:page.theme;host:page
                        placeholder:"Наприклад: Підйом";maximumLength:80
                        onAccepted:page.keyboardHideRequested()
                        onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                    }
                    TnText {
                        width:parent.width;theme:page.theme;color:page.theme.danger;size:14
                        visible:!page.controller.alarmsAvailable
                        text:"Часовий пояс або сховище будильників недоступні"
                    }
                    Row {
                        width:parent.width;spacing:16
                        TimePicker {id:alarmHour;width:(timeColumn.width-16)/2;theme:page.theme;caption:"Години";maximum:23;value:7}
                        TimePicker {id:alarmMinute;width:(timeColumn.width-16)/2;theme:page.theme;caption:"Хвилини"}
                    }
                }
            }
            Rectangle {
                width:parent.width;height:dayColumn.height+40;radius:page.theme.cardRadius
                color:page.theme.surface;border.width:1;border.color:page.theme.border
                Column {
                    id:dayColumn;x:20;y:20;width:parent.width-40;spacing:12
                    Item {
                        width:parent.width;height:22
                        TnText {theme:page.theme;weight:Font.DemiBold;text:"Дні повторення"}
                        TnText {
                            anchors.right:parent.right;theme:page.theme;color:page.theme.inkMuted
                            text:page.days.length?page.daysLabel(page.days):"Виберіть хоча б один день"
                        }
                    }
                    Row {
                        spacing:6
                        Repeater {
                            model:page.dayNames
                            TnButton {
                                required property int index;required property string modelData
                                width:(dayColumn.width-36)/7;height:50;theme:page.theme
                                label:modelData;kind:page.days.includes(index)?"primary":"alt"
                                onClicked:{
                                    let next=page.days.slice()
                                    if(next.includes(index))next=next.filter(d=>d!==index)
                                    else next.push(index)
                                    page.days=next.sort((a,b)=>a-b)
                                }
                            }
                        }
                    }
                    Row {
                        spacing:8
                        Repeater {
                            model:[{name:"Будні",set:[0,1,2,3,4]},{name:"Вихідні",set:[5,6]},{name:"Щодня",set:[0,1,2,3,4,5,6]}]
                            TnButton {
                                required property var modelData
                                width:(dayColumn.width-16)/3;height:46;theme:page.theme;label:modelData.name
                                onClicked:page.days=modelData.set.slice()
                            }
                        }
                    }
                }
            }
            Rectangle {
                width:parent.width;height:soundColumn.height+40;radius:page.theme.cardRadius
                color:page.theme.surface;border.width:1;border.color:page.theme.border
                Column {
                    id:soundColumn;x:20;y:20;width:parent.width-40;spacing:12
                    TnText {theme:page.theme;weight:Font.DemiBold;text:"Відкладення"}
                    Row {
                        spacing:8
                        Repeater {
                            model:[5,9,10,15]
                            TnButton {
                                required property int modelData
                                width:(soundColumn.width-24)/4;height:50;theme:page.theme
                                label:modelData+" хв";kind:page.snoozeMinutes===modelData?"soft":"alt"
                                onClicked:page.snoozeMinutes=modelData
                            }
                        }
                    }
                    TnText {theme:page.theme;weight:Font.DemiBold;text:"Гучність сигналу: "+page.alarmVolume+" %"}
                    Row {
                        spacing:12
                        TnButton {
                            width:56;height:48;theme:page.theme;kind:"alt";icon:"minus";accessibleName:"Зменшити гучність сигналу"
                            enabled:page.alarmVolume>20;onClicked:page.alarmVolume=Math.max(20,page.alarmVolume-10)
                        }
                        Rectangle {
                            width:soundColumn.width-136;height:12;radius:6;y:18;color:page.theme.surfaceAlt
                            Rectangle {width:parent.width*page.alarmVolume/100;height:12;radius:6;color:page.theme.accent}
                        }
                        TnButton {
                            width:56;height:48;theme:page.theme;kind:"alt";icon:"plus";accessibleName:"Збільшити гучність сигналу"
                            enabled:page.alarmVolume<100;onClicked:page.alarmVolume=Math.min(100,page.alarmVolume+10)
                        }
                    }
                    TnText {theme:page.theme;weight:Font.DemiBold;text:"Мелодія"}
                    TnText {
                        width:parent.width;theme:page.theme;color:page.theme.inkMuted;wrapMode:Text.Wrap
                        visible:!page.controller.alarmMelodies.some(r=>r.id===page.melody)
                        text:"Обрана мелодія відсутня; буде запасний сигнал"
                    }
                    Grid {
                        columns:2;spacing:8
                        Repeater {
                            model:page.controller.alarmMelodies
                            TnButton {
                                required property var modelData
                                width:(soundColumn.width-8)/2;height:50;theme:page.theme
                                label:modelData.label;kind:page.melody===modelData.id?"soft":"alt"
                                icon:page.melody===modelData.id?"check":""
                                onClicked:{page.controller.stopAlarmPreview();page.melody=modelData.id}
                            }
                        }
                    }
                    TnText {
                        width:parent.width;theme:page.theme;color:page.theme.danger;wrapMode:Text.Wrap
                        visible:!!page.controller.alarmPreviewError;text:page.controller.alarmPreviewError
                    }
                    Row {
                        spacing:8
                        TnButton {
                            objectName:"alarmPreview";width:(soundColumn.width-8)/2;height:52;theme:page.theme;icon:"play"
                            label:"Прослухати";onClicked:page.controller.previewAlarm(page.melody,page.alarmVolume)
                        }
                        TnButton {
                            width:(soundColumn.width-8)/2;height:52;theme:page.theme
                            label:"Зупинити прослуховування";onClicked:page.controller.stopAlarmPreview()
                        }
                    }
                }
            }
            TnButton {
                objectName:"alarmTestEditor";width:parent.width;height:52;theme:page.theme;icon:"bell";label:"Перевірити дзвінок"
                onClicked:{
                    page.keyboardHideRequested()
                    page.startTest({hour:alarmHour.value,minute:alarmMinute.value,title:alarmTitle.text,melody:page.melody,
                                    snooze_minutes:page.snoozeMinutes,alarm_volume:page.alarmVolume})
                }
            }
            TnButton {
                width:parent.width;height:52;theme:page.theme;kind:"dangerSoft";icon:"trash"
                label:"Видалити будильник";visible:!!page.editing
                onClicked:page.controller.alarmDelete(page.editing)
            }
        }
    }
    QtObject {
        id:testController
        readonly property var ringingAlarm:page.testRow||({})
        readonly property bool ringMuted:false
        readonly property bool alarmSaving:false
        readonly property bool snoozePending:false
        readonly property bool dismissPending:false
        readonly property string ringAudioError:page.controller?page.controller.alarmPreviewError:""
        function silenceAlarm(){page.controller.stopAlarmPreview()}
        function snoozeAlarm(){page.stopTest()}
        function dismissAlarm(){page.stopTest()}
    }
    Loader {
        anchors.fill:parent;anchors.leftMargin:-24;anchors.rightMargin:-24;z:4;active:!!page.testRow
        onLoaded:item.forceActiveFocus()
        sourceComponent:AlarmRing {
            objectName:"alarmTest";test:true
            theme:page.theme;typeface:page.typeface;format24:page.format24;controller:testController
        }
    }
}
