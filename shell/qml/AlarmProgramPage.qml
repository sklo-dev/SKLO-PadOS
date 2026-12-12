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
    function pad(v){return String(v).padStart(2,"0")}
    function edit(row){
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
    function back(){
        if(menuRow){menuRow=null;return true}
        if(editor){if(!controller.alarmSaving)reset();return true}
        return false
    }
    Component.onDestruction:if(page.controller)page.controller.stopAlarmPreview()
    onEnabledChanged:if(!enabled&&controller)controller.stopAlarmPreview()
    onVisibleChanged:if(!visible&&controller)controller.stopAlarmPreview()
    Connections {
        target:page.controller
        function onAlarmSavingChanged(){if(page.controller.alarmSaving)page.menuRow=null}
        function onAlarmFormSaved(){page.reset()}
        function onAlarmsChanged(){
            if(page.editing&&!page.controller.alarms.some(r=>r.id===page.editing))page.reset()
        }
    }
    SettingText {
        x:0;y:0;width:parent.width;height:56;visible:!page.editor
        theme:page.theme;typeface:page.typeface;role:"muted";metric:theme.typeScale.callout
        text:page.controller.wakeAvailable?"Пробудження зі сну підтримується.":
             page.controller.wakeError||"Пробудження зі сну ще не підтверджено. Спрацювання під час неспання."
    }
    SettingButton {
        objectName:"alarmAdd";x:0;y:64;width:parent.width;height:56;visible:!page.editor
        theme:page.theme;typeface:page.typeface;label:"+ Новий будильник";filled:true
        onClicked:page.edit(null)
    }
    ListView {
        id:list;x:0;y:132;width:parent.width;height:Math.max(0,parent.height-y)
        visible:!page.editor;clip:true;spacing:8;model:page.controller.alarms
        delegate:Rectangle {
            id:row;objectName:"alarmRow";required property var modelData
            width:list.width;height:104;radius:12;color:page.theme.colorFor("card")
            Item {
                width:parent.width-128;height:parent.height
                SettingText {
                    x:12;y:8;width:parent.width-24;height:44;theme:page.theme;typeface:page.typeface
                    objectName:"alarmDisplayTime";metric:theme.typeScale.title1;text:TimeDisplay.format(page.pad(row.modelData.hour)+":"+page.pad(row.modelData.minute),page.format24)
                }
                SettingText {
                    x:12;y:54;width:parent.width-24;height:42;theme:page.theme;typeface:page.typeface;role:"muted"
                    text:(row.modelData.title||"Будильник")+" · "+row.modelData.days.map(d=>page.dayNames[d]).join(" ")
                    maximumLineCount:1;elide:Text.ElideRight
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
            AlarmToggle {
                objectName:"alarmToggle";x:parent.width-116;y:22;width:104;height:60
                theme:page.theme;checked:row.modelData.enabled
                onToggled:page.controller.alarmToggle(row.modelData.id)
            }
        }
    }
    Loader {
        anchors.fill:parent;z:2;active:!!page.menuRow&&!page.controller.alarmSaving&&!page.editor
        sourceComponent:DockContextMenu {
            objectName:"alarmContextMenu";theme:page.theme;typeface:page.typeface
            title:page.menuRow?TimeDisplay.format(page.pad(page.menuRow.hour)+":"+page.pad(page.menuRow.minute),page.format24):""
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
    Flickable {
        id:formScroll;objectName:"alarmEditor";anchors.fill:parent;visible:page.editor;clip:true
        contentWidth:width;contentHeight:form.height+12;boundsBehavior:Flickable.StopAtBounds
        Column {
            id:form;width:formScroll.width;spacing:10
            SettingText {
                width:parent.width;height:48;theme:page.theme;typeface:page.typeface
                metric:theme.typeScale.title2;text:page.editing?"Змінити будильник":"Новий будильник"
            }
            Row {
                width:parent.width;spacing:8
                SettingButton {
                    objectName:"alarmCancel";width:(parent.width-8)/2;height:56
                    theme:page.theme;typeface:page.typeface;label:"Скасувати";onClicked:page.reset()
                }
                SettingButton {
                    objectName:"alarmSave";width:(parent.width-8)/2;height:56;filled:true
                    theme:page.theme;typeface:page.typeface;label:"Зберегти"
                    enabled:page.days.length>0&&page.controller.alarmsAvailable&&alarmTitle.text.trim().length>0
                    onClicked:{
                        page.keyboardHideRequested()
                        page.controller.alarmSave(page.editing,alarmHour.value,alarmMinute.value,page.days,
                            alarmTitle.text,page.melody,page.snoozeMinutes,page.alarmVolume)
                    }
                }
            }
            SettingText {width:parent.width;height:34;theme:page.theme;typeface:page.typeface;role:"muted";text:"Назва"}
            Rectangle {
                width:parent.width;height:54;radius:12;color:page.theme.colorFor("card")
                TextInput {
                    id:alarmTitle;objectName:"alarmTitle";anchors.fill:parent;padding:12;clip:true
                    property string keyboardPurpose:"text"
                    property string keyboardEnter:"Готово"
                    maximumLength:80;selectByMouse:true;verticalAlignment:TextInput.AlignVCenter
                    font.family:page.typeface;font.pixelSize:22;color:page.theme.colorFor("primary")
                    onAccepted:page.keyboardHideRequested()
                }
                TextHold {
                    field:alarmTitle;host:page;theme:page.theme;typeface:page.typeface
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                }
            }
            Row {
                width:parent.width;spacing:12
                TimePicker {id:alarmHour;width:(parent.width-12)/2;theme:page.theme;typeface:page.typeface;caption:"Години";maximum:23;value:7}
                TimePicker {id:alarmMinute;width:(parent.width-12)/2;theme:page.theme;typeface:page.typeface;caption:"Хвилини"}
            }
            SettingText {width:parent.width;height:34;theme:page.theme;typeface:page.typeface;role:"muted";text:"Дні повторення"}
            Row {
                width:parent.width;spacing:4
                Repeater {
                    model:page.dayNames
                    SettingButton {
                        required property int index;required property string modelData
                        width:(form.width-24)/7;height:52;theme:page.theme;typeface:page.typeface
                        label:modelData;filled:page.days.includes(index);role:filled?"accent":"muted"
                        onClicked:{
                            let next=page.days.slice()
                            if(next.includes(index))next=next.filter(d=>d!==index)
                            else next.push(index)
                            page.days=next.sort((a,b)=>a-b)
                        }
                    }
                }
            }
            SettingText {width:parent.width;height:36;theme:page.theme;typeface:page.typeface;role:"muted";text:"Відкладення"}
            Row {
                width:parent.width;spacing:8
                Repeater {
                    model:[5,9,10,15]
                    SettingButton {
                        required property int modelData
                        width:(form.width-24)/4;height:52;theme:page.theme;typeface:page.typeface
                        label:modelData+" хв";filled:page.snoozeMinutes===modelData
                        onClicked:page.snoozeMinutes=modelData
                    }
                }
            }
            Row {
                width:parent.width;spacing:8
                SettingButton {
                    width:64;height:52;theme:page.theme;typeface:page.typeface;label:"−"
                    enabled:page.alarmVolume>20;onClicked:page.alarmVolume=Math.max(20,page.alarmVolume-10)
                }
                SettingText {
                    width:parent.width-144;height:52;theme:page.theme;typeface:page.typeface
                    horizontalAlignment:Text.AlignHCenter;text:"Гучність сигналу: "+page.alarmVolume+" %"
                }
                SettingButton {
                    width:64;height:52;theme:page.theme;typeface:page.typeface;label:"+"
                    enabled:page.alarmVolume<100;onClicked:page.alarmVolume=Math.min(100,page.alarmVolume+10)
                }
            }
            SettingText {width:parent.width;height:36;theme:page.theme;typeface:page.typeface;role:"muted";text:"Мелодія"}
            SettingText {
                width:parent.width;height:48;theme:page.theme;typeface:page.typeface;role:"muted"
                visible:!page.controller.alarmMelodies.some(r=>r.id===page.melody)
                text:"Обрана мелодія відсутня; буде запасний сигнал"
            }
            Grid {
                width:parent.width;columns:2;spacing:8
                Repeater {
                    model:page.controller.alarmMelodies
                    SettingButton {
                        required property var modelData
                        width:(form.width-8)/2;height:52;theme:page.theme;typeface:page.typeface
                        label:modelData.label;filled:page.melody===modelData.id
                        onClicked:{page.controller.stopAlarmPreview();page.melody=modelData.id}
                    }
                }
            }
            SettingText {
                width:parent.width;height:48;theme:page.theme;typeface:page.typeface;role:"criticalFill"
                visible:!!page.controller.alarmPreviewError;text:page.controller.alarmPreviewError
            }
            SettingButton {
                objectName:"alarmPreview";width:parent.width;height:56;theme:page.theme;typeface:page.typeface
                label:"Прослухати";onClicked:page.controller.previewAlarm(page.melody,page.alarmVolume)
            }
            SettingButton {
                width:parent.width;height:52;theme:page.theme;typeface:page.typeface
                label:"Зупинити прослуховування";onClicked:page.controller.stopAlarmPreview()
            }
            SettingButton {
                width:parent.width;height:52;theme:page.theme;typeface:page.typeface
                label:"Видалити";role:"criticalFill";visible:!!page.editing
                onClicked:page.controller.alarmDelete(page.editing)
            }
            SettingText {
                width:parent.width;height:66;theme:page.theme;typeface:page.typeface
                text:"Часовий пояс або сховище будильників недоступні";role:"criticalFill"
                visible:!page.controller.alarmsAvailable
            }
        }
    }
}
