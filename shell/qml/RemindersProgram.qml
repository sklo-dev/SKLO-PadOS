// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TimeDisplay.js" as TimeDisplay

Item {
    id:page
    objectName:"remindersProgram"
    required property var theme
    required property string typeface
    property bool format24:true
    required property var controller
    property bool wakeAvailable:false
    property string wakeError:""
    signal keyboardRequested(var field,string purpose,string enterLabel,var terminalTarget)
    signal keyboardHideRequested()
    readonly property string inbox:"00000000000000000000000000000000"
    readonly property var customLists:controller.lists.filter(l=>!l.smart)
    readonly property var selectedList:controller.lists.find(l=>l.id===controller.selected)||({id:inbox,name:"Нагадування",smart:false})
    readonly property var repeats:["none","daily","weekly","monthly","yearly"]
    readonly property var repeatLabels:["Без повтору","Щодня","Щотижня","Щомісяця","Щороку"]
    property string mode:""
    property string pending:""
    property var targetRow:null
    property var menuRow:null
    property point menuPoint:Qt.point(0,0)
    property string targetList:inbox
    property string repeatValue:"none"
    property int priorityValue:0
    property string listTarget:""
    property string confirmation:""
    function cancel(){
        if(controller.busy)return
        mode="";targetRow=null;menuRow=null;confirmation="";pending=""
        keyboardHideRequested()
    }
    function back(){
        if(menuRow){menuRow=null;return true}
        if(confirmation||mode){cancel();return true}
        return false
    }
    function openEditor(row){
        keyboardHideRequested()
        targetRow=row;targetList=row?row.list:(selectedList.smart?inbox:selectedList.id)
        repeatValue=row?row.repeat:"none";priorityValue=row?row.priority:0
        mode="edit"
        titleField.text=row?row.title:""
        noteField.text=row?row.note:""
        dateField.text=row?row.date:(controller.selected==="today"||controller.selected==="scheduled"?controller.today:"")
        timeField.text=row?row.time:""
        formScroll.contentY=0
    }
    function openList(ident){
        keyboardHideRequested()
        listTarget=ident;mode="list"
        listName.text=ident?selectedList.name:""
    }
    function addQuick(){
        if(controller.busy||!quick.text.trim())return
        if(controller.quickAdd(quick.text)){pending="quick";keyboardHideRequested()}
    }
    function saveEdit(){
        keyboardHideRequested()
        if(controller.saveReminder(targetRow?targetRow.id:"",targetList,titleField.text,noteField.text,
                                   dateField.text.trim(),timeField.text.trim(),repeatValue,priorityValue))pending="close"
    }
    Connections {
        target:page.controller
        function onChanged(){
            if(page.controller.busy)page.menuRow=null
            else if(page.controller.error)page.pending=""
        }
        function onSaved(){
            if(page.pending==="quick")quick.text=""
            else if(page.pending==="close")page.cancel()
            page.pending=""
        }
    }

    Item {
        anchors.fill:parent
        visible:!page.mode
        enabled:visible && !page.confirmation && page.controller.available && !page.controller.busy
        Column {
            id:left
            width:226;height:parent.height;spacing:6
            SettingText {
                width:parent.width;height:40;theme:page.theme;typeface:page.typeface
                metric:theme.typeScale.headline;text:"Списки"
            }
            ListView {
                id:listsView
                width:parent.width;height:Math.max(52,left.height-292);clip:true;spacing:5
                model:page.controller.lists
                delegate:Rectangle {
                    required property var modelData
                    width:listsView.width;height:66;radius:12
                    color:modelData.id===page.controller.selected?page.theme.colorFor("accentSoft"):page.theme.colorFor("card")
                    SettingText {
                        x:10;y:0;width:parent.width-60;height:parent.height
                        theme:page.theme;typeface:page.typeface;text:modelData.name
                        metric:theme.typeScale.callout;maximumLineCount:2;elide:Text.ElideRight
                    }
                    SettingText {
                        anchors.right:parent.right;anchors.rightMargin:8;width:40;height:parent.height
                        theme:page.theme;typeface:page.typeface;role:"muted";horizontalAlignment:Text.AlignRight
                        text:modelData.count
                    }
                    TapHandler {onTapped:page.controller.select(modelData.id)}
                    Accessible.role:Accessible.Button
                    Accessible.name:modelData.name
                }
            }
            SettingButton {
                objectName:"reminderNewList";width:parent.width;height:52;theme:page.theme;typeface:page.typeface
                label:"+ Список";filled:true;onClicked:page.openList("")
            }
            SettingButton {
                width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Перейменувати"
                enabled:!page.selectedList.smart&&page.selectedList.id!==page.inbox
                onClicked:page.openList(page.selectedList.id)
            }
            SettingButton {
                width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Видалити список";role:"criticalFill"
                enabled:!page.selectedList.smart&&page.selectedList.id!==page.inbox
                onClicked:{page.listTarget=page.selectedList.id;page.confirmation="list"}
            }
            SettingButton {
                width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Час без години"
                onClicked:{page.mode="settings";defaultTime.text=page.controller.dateTime;page.keyboardHideRequested()}
            }
        }
        Item {
            x:238;width:parent.width-x;height:parent.height
            SettingText {
                x:0;y:0;width:parent.width;height:42;theme:page.theme;typeface:page.typeface
                metric:theme.typeScale.title2;text:page.selectedList.name;elide:Text.ElideRight;wrapMode:Text.NoWrap
            }
            SettingButton {
                x:0;y:46;width:parent.width;height:52;theme:page.theme;typeface:page.typeface
                label:page.controller.showCompleted?"Сховати виконані":"Показати виконані"
                visible:page.controller.selected!=="completed"
                onClicked:page.controller.setShowCompleted(!page.controller.showCompleted)
            }
            SettingText {
                x:0;y:100;width:parent.width;height:52;theme:page.theme;typeface:page.typeface;role:"muted"
                metric:theme.typeScale.footnote;text:((page.controller.error||page.controller.alert)?(page.controller.error||page.controller.alert)+"\n":"")+(page.wakeError||(page.wakeAvailable?"RTC: спільний план доступний":"RTC не підтверджено"))
                maximumLineCount:2;elide:Text.ElideRight
                color:page.theme.colorFor(page.controller.error?"criticalFill":"muted")
            }
            ListView {
                id:tasks
                objectName:"reminderRows"
                x:0;y:156;width:parent.width;height:Math.max(0,parent.height-y-132);clip:true;spacing:8
                model:page.controller.rows
                delegate:Rectangle {
                    id:row
                    objectName:"reminderRow"
                    required property var modelData
                    width:tasks.width;height:112;radius:12;color:page.theme.colorFor("card")
                    Item {
                        objectName:"reminderComplete"
                        width:66;height:parent.height
                        Rectangle {
                            anchors.centerIn:parent;width:38;height:38;radius:width/2
                            color:row.modelData.done?page.theme.colorFor("accent"):"transparent"
                            border.color:page.theme.colorFor("accent");border.width:2
                            SettingText {
                                anchors.fill:parent;theme:page.theme;typeface:page.typeface;horizontalAlignment:Text.AlignHCenter
                                text:row.modelData.done?"✓":"";color:page.theme.colorFor("backdrop")
                            }
                        }
                        TapHandler {onTapped:page.controller.toggle(row.modelData.id)}
                        Accessible.role:Accessible.CheckBox
                        Accessible.name:row.modelData.title
                        Accessible.checkable:true
                        Accessible.checked:row.modelData.done
                        Accessible.onPressAction:if(enabled)page.controller.toggle(row.modelData.id)
                    }
                    Item {
                        x:66;width:parent.width-x;height:parent.height
                        SettingText {
                            x:0;y:4;width:parent.width-10;height:52
                            theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline
                            text:"!".repeat(row.modelData.priority)+(row.modelData.priority?" ":"")+row.modelData.title
                            font.strikeout:row.modelData.done;maximumLineCount:2;elide:Text.ElideRight
                        }
                        SettingText {
                            x:0;y:56;width:parent.width-10;height:48
                            theme:page.theme;typeface:page.typeface;metric:theme.typeScale.footnote
                            objectName:"reminderDisplayTime";role:row.modelData.overdue?"criticalFill":"muted"
                            text:(row.modelData.display_date||"Без дати")+
                                 (row.modelData.display_time?" "+TimeDisplay.format(row.modelData.display_time,page.format24):"")+
                                 (row.modelData.repeat!=="none"?" · "+page.repeatLabels[page.repeats.indexOf(row.modelData.repeat)]:"")+
                                 (row.modelData.note?" · "+row.modelData.note:"")
                            maximumLineCount:2;elide:Text.ElideRight
                        }
                        TapHandler {
                            gesturePolicy:TapHandler.DragThreshold;longPressThreshold:.5
                            property bool held:false
                            onPressedChanged:if(pressed)held=false
                            onLongPressed:{
                                held=true;page.menuPoint=row.mapToItem(page,row.width/2,row.height/2);page.menuRow=row.modelData
                            }
                            onTapped:if(!held)page.openEditor(row.modelData)
                        }
                    }
                }
            }
            SettingText {
                anchors.centerIn:tasks;width:tasks.width;height:64;theme:page.theme;typeface:page.typeface;role:"muted"
                horizontalAlignment:Text.AlignHCenter;visible:tasks.count===0;text:"Немає нагадувань"
            }
            SettingButton {
                x:0;y:parent.height-122;width:parent.width;height:52
                theme:page.theme;typeface:page.typeface;label:"+ З деталями";filled:true
                onClicked:page.openEditor(null)
            }
            ReminderField {
                id:quick;objectName:"reminderQuick";x:0;y:parent.height-62;width:parent.width-106
                theme:page.theme;typeface:page.typeface;host:page;placeholder:"Нове нагадування";enterLabel:"Додати";maximumLength:160
                onAccepted:page.addQuick()
                onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
            }
            SettingButton {
                objectName:"reminderQuickAdd";x:parent.width-100;y:parent.height-62;width:100;height:56
                theme:page.theme;typeface:page.typeface;label:"Додати";filled:true
                enabled:!!quick.text.trim();onClicked:page.addQuick()
            }
        }
    }

    // Only the active editor is interactive; data is saved by the model.
    Flickable {
        id:formScroll
        anchors.fill:parent;visible:page.mode==="edit";enabled:visible&&!page.controller.busy
        contentWidth:width;contentHeight:form.height+12;clip:true;boundsBehavior:Flickable.StopAtBounds
        Column {
            id:form;width:formScroll.width;spacing:10
            Row {
                width:parent.width;spacing:8
                SettingButton {
                    width:(parent.width-8)/2;height:56;theme:page.theme;typeface:page.typeface
                    label:"Скасувати";onClicked:page.cancel()
                }
                SettingButton {
                    objectName:"reminderSave";width:(parent.width-8)/2;height:56;theme:page.theme;typeface:page.typeface
                    label:"Зберегти";filled:true;enabled:!!titleField.text.trim();onClicked:page.saveEdit()
                }
            }
            ReminderField {
                id:titleField;objectName:"reminderTitle";width:parent.width;theme:page.theme;typeface:page.typeface
                host:page;placeholder:"Назва";maximumLength:160
                onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
            }
            Rectangle {
                width:parent.width;height:132;radius:12;color:page.theme.colorFor("card");border.color:page.theme.colorFor("line")
                TextEdit {
                    id:noteField;objectName:"reminderNoteInput"
                    anchors.fill:parent;padding:12;clip:true;wrapMode:TextEdit.Wrap
                    textFormat:TextEdit.PlainText;selectByMouse:true;color:page.theme.colorFor("primary")
                    font.family:page.typeface;font.pixelSize:20
                    property string keyboardPurpose:"text"
                    property string keyboardEnter:""
                    onTextChanged:if(length>2048)remove(2048,length)
                    TextHold {
                        field:noteField;host:page;theme:page.theme;typeface:page.typeface
                        onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                    }
                    SettingText {
                        anchors.fill:parent;anchors.margins:12;theme:page.theme;typeface:page.typeface
                        text:"Нотатка";role:"muted";visible:!noteField.text&&!noteField.activeFocus;verticalAlignment:Text.AlignTop
                    }
                }
            }
            SettingText {
                width:parent.width;height:42;theme:page.theme;typeface:page.typeface;role:"muted"
                text:"Дата і час (необов'язкові)"
            }
            Row {
                width:parent.width;spacing:8
                ReminderField {
                    id:dateField;objectName:"reminderDate";width:(parent.width-8)*.6
                    theme:page.theme;typeface:page.typeface;host:page;placeholder:"РРРР-ММ-ДД";maximumLength:10
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                }
                ReminderField {
                    id:timeField;objectName:"reminderTime";width:(parent.width-8)*.4
                    theme:page.theme;typeface:page.typeface;host:page;placeholder:"ГГ:ХХ";maximumLength:5
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                }
            }
            SettingButton {
                width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Сьогодні"
                onClicked:dateField.text=page.controller.today
            }
            SettingText {
                width:parent.width;height:36;theme:page.theme;typeface:page.typeface;role:"muted";text:"Повторення"
            }
            Grid {
                width:parent.width;columns:2;spacing:8
                Repeater {
                    model:page.repeatLabels
                    SettingButton {
                        required property int index;required property string modelData
                        width:(form.width-8)/2;height:52;theme:page.theme;typeface:page.typeface
                        label:modelData;filled:page.repeatValue===page.repeats[index]
                        onClicked:page.repeatValue=page.repeats[index]
                    }
                }
            }
            SettingText {
                width:parent.width;height:36;theme:page.theme;typeface:page.typeface;role:"muted";text:"Пріоритет"
            }
            Row {
                width:parent.width;spacing:8
                Repeater {
                    model:["Немає","!","!!","!!!"]
                    SettingButton {
                        required property int index;required property string modelData
                        width:(form.width-24)/4;height:52;theme:page.theme;typeface:page.typeface
                        label:modelData;filled:page.priorityValue===index;onClicked:page.priorityValue=index
                    }
                }
            }
            SettingText {
                width:parent.width;height:36;theme:page.theme;typeface:page.typeface;role:"muted";text:"Список"
            }
            Repeater {
                model:page.customLists
                SettingButton {
                    required property var modelData
                    width:form.width;height:52;theme:page.theme;typeface:page.typeface
                    label:modelData.name;elide:Text.ElideRight;filled:page.targetList===modelData.id
                    onClicked:page.targetList=modelData.id
                }
            }
        }
    }

    Column {
        anchors.fill:parent;spacing:12;visible:page.mode==="list"||page.mode==="settings"
        enabled:visible&&!page.controller.busy
        SettingText {
            width:parent.width;height:56;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2
            text:page.mode==="settings"?"Час для нагадувань без години":page.listTarget?"Перейменувати список":"Новий список"
        }
        ReminderField {
            id:listName;objectName:"reminderListName";width:parent.width;visible:page.mode==="list"
            theme:page.theme;typeface:page.typeface;host:page;placeholder:"Назва списку";maximumLength:80
            onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
        }
        ReminderField {
            id:defaultTime;objectName:"reminderDefaultTime";width:parent.width;visible:page.mode==="settings"
            theme:page.theme;typeface:page.typeface;host:page;placeholder:"ГГ:ХХ";maximumLength:5
            onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
        }
        Row {
            width:parent.width;spacing:8
            SettingButton {
                width:(parent.width-8)/2;height:56;theme:page.theme;typeface:page.typeface
                label:"Скасувати";onClicked:page.cancel()
            }
            SettingButton {
                objectName:"reminderListSave";width:(parent.width-8)/2;height:56;theme:page.theme;typeface:page.typeface
                label:"Зберегти";filled:true
                onClicked:{
                    page.keyboardHideRequested()
                    if(page.mode==="settings" && defaultTime.text===page.controller.dateTime){page.cancel();return}
                    let ok=page.mode==="list"?page.controller.saveList(page.listTarget,listName.text):
                        page.controller.setDateTime(defaultTime.text.trim())
                    if(ok)page.pending="close"
                }
            }
        }
    }
    Column {
        anchors.fill:parent;spacing:8;visible:page.mode==="move";enabled:visible&&!page.controller.busy
        SettingText {
            width:parent.width;height:52;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2
            text:"Перемістити до списку"
        }
        ListView {
            width:parent.width;height:Math.max(48,parent.height-124);clip:true;spacing:6;model:page.customLists
            delegate:SettingButton {
                required property var modelData
                width:page.width;height:56;theme:page.theme;typeface:page.typeface;label:modelData.name;elide:Text.ElideRight
                onClicked:if(page.targetRow&&page.controller.move(page.targetRow.id,modelData.id))page.pending="close"
            }
        }
        SettingButton {
            width:parent.width;height:56;theme:page.theme;typeface:page.typeface;label:"Скасувати";onClicked:page.cancel()
        }
    }
    Loader {
        anchors.fill:parent;z:8;active:!!page.menuRow
        sourceComponent:DockContextMenu {
            objectName:"reminderContextMenu";theme:page.theme;typeface:page.typeface
            title:page.menuRow?page.menuRow.title:""
            anchorX:page.menuPoint.x;bottomLimit:Math.min(height-8,Math.max(260,page.menuPoint.y+230))
            rows:[{action:"edit",label:"Редагувати",enabled:true,conId:""},
                  {action:"move",label:"Перемістити в список",enabled:true,conId:""},
                  {action:"trash",label:"Видалити",enabled:true,conId:""}]
            onDismissed:page.menuRow=null
            onChosen:function(action,conId){
                const row=page.menuRow;page.menuRow=null
                if(!row)return
                if(action==="edit")page.openEditor(row)
                else if(action==="move"){page.targetRow=row;page.mode="move"}
                else if(action==="trash"){page.targetRow=row;page.confirmation="row"}
            }
        }
    }
    Loader {
        anchors.fill:parent;z:12;active:!!page.confirmation
        sourceComponent:Item {
            Rectangle {anchors.fill:parent;color:"#99000000"}
            MouseArea {anchors.fill:parent;acceptedButtons:Qt.AllButtons}
            Rectangle {
                anchors.centerIn:parent;width:Math.min(parent.width-24,580);height:250;radius:20;color:page.theme.colorFor("card")
                Column {
                    anchors.fill:parent;anchors.margins:16;spacing:8
                    SettingText {
                        width:parent.width;height:130;theme:page.theme;typeface:page.typeface
                        text:page.confirmation==="list"?"Видалити список? Його нагадування буде переміщено до типового списку.":"Видалити нагадування?"
                        maximumLineCount:4
                    }
                    Row {
                        width:parent.width;spacing:8
                        SettingButton {
                            width:(parent.width-8)/2;height:56;theme:page.theme;typeface:page.typeface
                            label:"Скасувати";enabled:!page.controller.busy;onClicked:page.cancel()
                        }
                        SettingButton {
                            width:(parent.width-8)/2;height:56;theme:page.theme;typeface:page.typeface
                            label:"Видалити";role:"criticalFill";filled:true;enabled:!page.controller.busy
                            onClicked:{
                                let ok=page.confirmation==="list"?page.controller.deleteList(page.listTarget):
                                    page.targetRow&&page.controller.deleteReminder(page.targetRow.id)
                                if(ok)page.pending="close"
                            }
                        }
                    }
                }
            }
        }
    }
    SettingText {
        anchors.bottom:parent.bottom;width:parent.width;height:54;z:14;visible:!!page.controller.error&&!!page.mode
        theme:page.theme;typeface:page.typeface;role:"criticalFill";text:page.controller.error
        maximumLineCount:2;elide:Text.ElideRight
    }
}
