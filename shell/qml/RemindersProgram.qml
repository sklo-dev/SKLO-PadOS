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
    readonly property var smartLists:controller.lists.filter(l=>l.smart)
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
    component ListRow: Rectangle {
        id: entry
        required property var modelData
        readonly property bool current: modelData.id===page.controller.selected
        objectName:"reminderList"
        width:226;height:48;radius:page.theme.radiusPanel
        color:current?page.theme.accent:page.theme.surface
        border.width:1;border.color:current?page.theme.accent:page.theme.border
        TnText {
            x:14;width:parent.width-72;height:parent.height;theme:page.theme;size:15;weight:Font.DemiBold
            color:entry.current?page.theme.accentInk:page.theme.ink;text:entry.modelData.name
        }
        TnText {
            anchors.right:parent.right;anchors.rightMargin:14;height:parent.height;theme:page.theme;mono:true;size:13
            color:entry.current?page.theme.accentInk:page.theme.inkMuted;text:entry.modelData.count
        }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds;onTapped:page.controller.select(entry.modelData.id)}
        Accessible.role:Accessible.Button
        Accessible.name:modelData.name
    }

    Item {
        x:24;width:page.width-48;height:page.height-16
        visible:!page.mode
        enabled:visible && !page.confirmation && page.controller.available && !page.controller.busy
        TnText {y:12;height:36;theme:page.theme;size:26;weight:Font.Bold;text:"Нагадування"}
        TnText {
            objectName:"reminderStatus"
            y:50;width:parent.width-showDone.width-16;height:38;theme:page.theme;size:13;wrapMode:Text.Wrap;maximumLineCount:2
            color:page.controller.error?page.theme.danger:page.theme.inkMuted
            text:((page.controller.error||page.controller.alert)?(page.controller.error||page.controller.alert)+"\n":"")+(page.wakeError||(page.wakeAvailable?"RTC: спільний план доступний":"RTC не підтверджено"))
        }
        TnButton {
            id:showDone
            anchors.right:parent.right;y:20;theme:page.theme
            label:page.controller.showCompleted?"Сховати виконані":"Показати виконані"
            kind:page.controller.showCompleted?"soft":"surface"
            visible:page.controller.selected!=="completed"
            onClicked:page.controller.setShowCompleted(!page.controller.showCompleted)
        }
        Item {
            id:left
            y:100;width:226;height:parent.height-y
            Flickable {
                width:parent.width;height:actions.y-12;clip:true;contentWidth:width;contentHeight:lists.height
                boundsBehavior:Flickable.StopAtBounds
                Column {
                    id:lists;width:parent.width;spacing:6
                    TnText {height:24;theme:page.theme;size:13;weight:Font.DemiBold;color:page.theme.inkMuted;text:"Списки"}
                    Repeater {model:page.smartLists;ListRow {}}
                    TnText {height:28;theme:page.theme;size:13;weight:Font.DemiBold;color:page.theme.inkMuted;text:"Мої списки"}
                    Repeater {model:page.customLists;ListRow {}}
                }
            }
            Column {
                id:actions;width:parent.width;spacing:8;y:parent.height-height
                TnButton {
                    objectName:"reminderNewList";width:parent.width;height:48;theme:page.theme;label:"+ Список";kind:"soft"
                    onClicked:page.openList("")
                }
                Row {
                    spacing:8
                    TnButton {
                        width:(left.width-8)*.6;theme:page.theme;label:"Перейменувати";size:13
                        enabled:!page.selectedList.smart&&page.selectedList.id!==page.inbox
                        onClicked:page.openList(page.selectedList.id)
                    }
                    TnButton {
                        width:(left.width-8)*.4;theme:page.theme;label:"Видалити";accessibleName:"Видалити список";size:13;kind:"dangerSoft"
                        objectName:"reminderDeleteList"
                        enabled:!page.selectedList.smart&&page.selectedList.id!==page.inbox
                        onClicked:{page.listTarget=page.selectedList.id;page.confirmation="list"}
                    }
                }
            }
        }
        Item {
            x:242;y:100;width:parent.width-x;height:parent.height-y
            TnText {
                width:parent.width-48;height:32;theme:page.theme;size:20;weight:Font.Bold;text:page.selectedList.name
            }
            TnText {
                anchors.right:parent.right;height:32;theme:page.theme;mono:true;color:page.theme.inkMuted;text:tasks.count
            }
            ListView {
                id:tasks
                objectName:"reminderRows"
                y:40;width:parent.width;height:Math.max(0,composer.y-y-12);clip:true;spacing:8
                model:page.controller.rows
                delegate:Rectangle {
                    id:row
                    objectName:"reminderRow"
                    required property var modelData
                    width:tasks.width;height:88;radius:page.theme.radiusPanel;color:page.theme.surface
                    border.width:1;border.color:page.theme.border
                    Item {
                        objectName:"reminderComplete"
                        width:56;height:parent.height
                        Rectangle {
                            anchors.centerIn:parent;width:30;height:30;radius:width/2
                            color:row.modelData.done?page.theme.accent:"transparent"
                            border.color:row.modelData.done?page.theme.accent:page.theme.borderStrong;border.width:2
                            TnIcon {anchors.centerIn:parent;width:18;name:"check";ink:page.theme.accentInk;visible:row.modelData.done}
                        }
                        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds;onTapped:page.controller.toggle(row.modelData.id)}
                        Accessible.role:Accessible.CheckBox
                        Accessible.name:row.modelData.title
                        Accessible.checkable:true
                        Accessible.checked:row.modelData.done
                        Accessible.onPressAction:if(enabled)page.controller.toggle(row.modelData.id)
                    }
                    Item {
                        x:56;width:parent.width-x-60;height:parent.height
                        TnText {
                            x:0;y:6;width:parent.width;height:46
                            theme:page.theme;size:16;weight:Font.DemiBold;wrapMode:Text.Wrap;maximumLineCount:2
                            text:"!".repeat(row.modelData.priority)+(row.modelData.priority?" ":"")+row.modelData.title
                            font.strikeout:row.modelData.done;opacity:row.modelData.done?.6:1
                        }
                        TnText {
                            x:0;y:56;width:parent.width;height:24
                            theme:page.theme;size:13
                            objectName:"reminderDisplayTime";color:row.modelData.overdue?page.theme.danger:page.theme.inkMuted
                            text:(row.modelData.display_date||"Без дати")+
                                 (row.modelData.display_time?" "+TimeDisplay.format(row.modelData.display_time,page.format24):"")+
                                 (row.modelData.repeat!=="none"?" · "+page.repeatLabels[page.repeats.indexOf(row.modelData.repeat)]:"")+
                                 (row.modelData.note?" · "+row.modelData.note:"")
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
                    TnButton {
                        objectName:"reminderRowDelete"
                        x:parent.width-52;y:(parent.height-height)/2;width:44;theme:page.theme;kind:"plain";icon:"trash"
                        accessibleName:"Видалити нагадування"
                        onClicked:{page.targetRow=row.modelData;page.confirmation="row"}
                    }
                }
            }
            Rectangle {
                anchors.fill:tasks;visible:tasks.count===0;radius:page.theme.radiusLarge
                color:page.theme.surface;border.width:1;border.color:page.theme.border
                TnText {anchors.centerIn:parent;theme:page.theme;color:page.theme.inkMuted;text:"Немає нагадувань"}
            }
            Rectangle {
                id:composer
                y:parent.height-height;width:parent.width;height:128
                radius:page.theme.radiusLarge;color:page.theme.surface;border.width:1;border.color:page.theme.border
                TnButton {
                    objectName:"reminderDefaultTimeButton"
                    x:12;y:10;theme:page.theme;kind:"alt";label:"Час без години";suffix:page.controller.dateTime;size:13
                    onClicked:{page.mode="settings";defaultTime.text=page.controller.dateTime;page.keyboardHideRequested()}
                }
                TnButton {
                    anchors.right:parent.right;anchors.rightMargin:12;y:10;theme:page.theme;kind:"soft";label:"+ З деталями";size:13
                    onClicked:page.openEditor(null)
                }
                ReminderField {
                    id:quick;objectName:"reminderQuick";x:12;y:64;width:parent.width-132
                    theme:page.theme;host:page;placeholder:"Нове нагадування";enterLabel:"Додати";maximumLength:160
                    onAccepted:page.addQuick()
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                }
                TnButton {
                    objectName:"reminderQuickAdd";x:parent.width-112;y:64;width:100;height:52
                    theme:page.theme;label:"Додати";kind:"primary"
                    enabled:!!quick.text.trim();onClicked:page.addQuick()
                }
            }
        }
    }

    // Only the active editor is interactive; data is saved by the model.
    Item {
        x:24;width:page.width-48;height:page.height-16
        visible:page.mode==="edit";enabled:visible&&!page.controller.busy
        TnText {
            y:16;width:parent.width-300;height:48;theme:page.theme;size:22;weight:Font.Bold
            text:page.targetRow?"Редагувати нагадування":"Нове нагадування"
        }
        Row {
            anchors.right:parent.right;y:16;spacing:12
            TnButton {width:130;height:48;theme:page.theme;label:"Скасувати";onClicked:page.cancel()}
            TnButton {
                objectName:"reminderSave";width:130;height:48;theme:page.theme
                label:"Зберегти";kind:"primary";enabled:!!titleField.text.trim();onClicked:page.saveEdit()
            }
        }
        TnScroll {
            id:formScroll;y:80;width:parent.width;height:parent.height-y
            ReminderField {
                id:titleField;objectName:"reminderTitle";width:parent.width;theme:page.theme
                host:page;placeholder:"Назва";maximumLength:160
                onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
            }
            Rectangle {
                width:parent.width;height:120;radius:page.theme.radiusControl;color:page.theme.surfaceAlt
                border.width:1;border.color:noteField.activeFocus?page.theme.accent:page.theme.border
                TextEdit {
                    id:noteField;objectName:"reminderNoteInput"
                    anchors.fill:parent;padding:14;clip:true;wrapMode:TextEdit.Wrap
                    textFormat:TextEdit.PlainText;selectByMouse:true;color:page.theme.ink
                    selectionColor:page.theme.accent;selectedTextColor:page.theme.accentInk
                    font.family:page.theme.fontFamily;font.pixelSize:18
                    property string keyboardPurpose:"text"
                    property string keyboardEnter:""
                    onTextChanged:if(length>2048)remove(2048,length)
                    TextHold {
                        field:noteField;host:page;theme:page.theme;typeface:page.theme.fontFamily
                        onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                    }
                    TnText {
                        x:14;y:14;theme:page.theme;text:"Нотатка";color:page.theme.inkSubtle
                        visible:!noteField.text&&!noteField.activeFocus
                    }
                }
            }
            TnText {theme:page.theme;size:13;color:page.theme.inkMuted;text:"Дата і час (необов'язкові)"}
            Row {
                width:parent.width;spacing:8
                ReminderField {
                    id:dateField;objectName:"reminderDate";width:(parent.width-8)*.6;mono:true;purpose:"date"
                    theme:page.theme;host:page;placeholder:"РРРР-ММ-ДД";maximumLength:10
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                }
                ReminderField {
                    id:timeField;objectName:"reminderTime";width:(parent.width-8)*.4;mono:true;purpose:"time"
                    theme:page.theme;host:page;placeholder:"ГГ:ХХ";maximumLength:5
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                }
            }
            Row {
                width:parent.width;spacing:8
                TnButton {
                    width:(parent.width-8)/2;theme:page.theme;label:"Сьогодні"
                    onClicked:dateField.text=page.controller.today
                }
                TnButton {
                    objectName:"reminderNoTime";width:(parent.width-8)/2;theme:page.theme;label:"Час без години"
                    kind:timeField.text?"surface":"soft";onClicked:timeField.text=""
                }
            }
            TnText {theme:page.theme;size:13;color:page.theme.inkMuted;text:"Повторення"}
            Flow {
                width:parent.width;spacing:8
                Repeater {
                    model:page.repeatLabels
                    TnButton {
                        required property int index;required property string modelData
                        theme:page.theme;label:modelData;kind:page.repeatValue===page.repeats[index]?"primary":"alt"
                        onClicked:page.repeatValue=page.repeats[index]
                    }
                }
            }
            TnText {theme:page.theme;size:13;color:page.theme.inkMuted;text:"Пріоритет"}
            Row {
                width:parent.width;spacing:8
                Repeater {
                    model:["Немає","!","!!","!!!"]
                    TnButton {
                        required property int index;required property string modelData
                        width:(formScroll.width-24)/4;theme:page.theme
                        label:modelData;kind:page.priorityValue===index?"primary":"alt";onClicked:page.priorityValue=index
                    }
                }
            }
            TnText {theme:page.theme;size:13;color:page.theme.inkMuted;text:"Список"}
            Flow {
                width:parent.width;spacing:8
                Repeater {
                    model:page.customLists
                    TnButton {
                        required property var modelData
                        width:Math.min(implicitWidth,formScroll.width);theme:page.theme
                        label:modelData.name;kind:page.targetList===modelData.id?"soft":"alt"
                        onClicked:page.targetList=modelData.id
                    }
                }
            }
        }
    }

    Column {
        x:24;y:16;width:page.width-48;spacing:16;visible:page.mode==="list"||page.mode==="settings"
        enabled:visible&&!page.controller.busy
        TnText {
            width:parent.width;height:48;theme:page.theme;size:22;weight:Font.Bold
            text:page.mode==="settings"?"Час для нагадувань без години":page.listTarget?"Перейменувати список":"Новий список"
        }
        ReminderField {
            id:listName;objectName:"reminderListName";width:parent.width;visible:page.mode==="list"
            theme:page.theme;host:page;placeholder:"Назва списку";maximumLength:80
            onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
        }
        ReminderField {
            id:defaultTime;objectName:"reminderDefaultTime";width:parent.width;visible:page.mode==="settings";mono:true;purpose:"time"
            theme:page.theme;host:page;placeholder:"ГГ:ХХ";maximumLength:5
            onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
        }
        Row {
            width:parent.width;spacing:12
            TnButton {width:(parent.width-12)/2;height:52;theme:page.theme;label:"Скасувати";onClicked:page.cancel()}
            TnButton {
                objectName:"reminderListSave";width:(parent.width-12)/2;height:52;theme:page.theme
                label:"Зберегти";kind:"primary"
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
        x:24;y:16;width:page.width-48;height:page.height-32;spacing:12;visible:page.mode==="move";enabled:visible&&!page.controller.busy
        TnText {width:parent.width;height:48;theme:page.theme;size:22;weight:Font.Bold;text:"Перемістити до списку"}
        ListView {
            id:moveList
            width:parent.width;height:Math.max(48,parent.height-124);clip:true;spacing:8;model:page.customLists
            delegate:TnButton {
                required property var modelData
                width:moveList.width;height:52;theme:page.theme;label:modelData.name
                onClicked:if(page.targetRow&&page.controller.move(page.targetRow.id,modelData.id))page.pending="close"
            }
        }
        TnButton {width:parent.width;height:52;theme:page.theme;label:"Скасувати";onClicked:page.cancel()}
    }
    Loader {
        anchors.fill:parent;z:8;active:!!page.menuRow
        sourceComponent:DockContextMenu {
            objectName:"reminderContextMenu";theme:page.theme;typeface:page.theme.fontFamily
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
        sourceComponent:TnConfirm {
            theme:page.theme;busy:page.controller.busy
            message:page.confirmation==="list"?"Видалити список? Його нагадування буде переміщено до типового списку.":"Видалити нагадування?"
            onRejected:page.cancel()
            onAccepted:{
                let ok=page.confirmation==="list"?page.controller.deleteList(page.listTarget):
                    page.targetRow&&page.controller.deleteReminder(page.targetRow.id)
                if(ok)page.pending="close"
            }
        }
    }
    TnText {
        x:24;y:parent.height-height;width:parent.width-48;height:54;z:14;visible:!!page.controller.error&&!!page.mode
        theme:page.theme;color:page.theme.danger;text:page.controller.error
        wrapMode:Text.Wrap;maximumLineCount:2
    }
}
