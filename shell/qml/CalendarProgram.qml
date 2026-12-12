// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TimeDisplay.js" as TimeDisplay

Item {
    id: page
    objectName: "calendarProgram"
    required property var theme
    required property string typeface
    property bool format24:true
    property var controller: null
    readonly property var caldav:controller ? controller.caldav : null
    property bool accountsOpen:false
    function activity(){if(caldav)caldav.touch()}
    function syncVisibility() {
        if(caldav)caldav.setActive(visible&&enabled)
    }
    onVisibleChanged:syncVisibility()
    onEnabledChanged:syncVisibility()
    onCaldavChanged:syncVisibility()
    Component.onCompleted:syncVisibility()
    Component.onDestruction:if(caldav)caldav.setActive(false)
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    property string editing: ""
    property string editingZone: ""
    property bool editor: false
    property bool guide: false
    property bool importOpen: false
    property bool deleting: false
    property string repeatValue: "none"
    property var repeats: [{id:"none",name:"Без повтору"},{id:"daily",name:"Щодня"},{id:"weekly",name:"Щотижня"},{id:"monthly",name:"Щомісяця"},{id:"yearly",name:"Щороку"}]
    function back() {
        if (editor || guide || importOpen || accountsOpen) {
            editor=false;guide=false;importOpen=false;accountsOpen=false;deleting=false;keyboardHideRequested();return true
        }
        return false
    }
    function openEvent(ident,day) {
        // Do not discard an existing draft/import or race a pending save.
        if(!controller || controller.busy || editor || importOpen || accountsOpen)return
        guide=false
        const row=controller.openOccurrence(ident,day)
        if(row && row.id)edit(row)
    }
    function edit(row) {
        page.activity()
        if(row && row.readonly)return
        editing=row ? row.id : ""
        editingZone=row ? row.zone : ""
        nameInput.text=row ? row.title : ""
        dateInput.text=row ? row.start.slice(0,10) : controller.day
        timeInput.text=row ? row.start.slice(11) : "09:00"
        durationInput.text=row ? String(row.minutes) : "60"
        reminderInput.text=row ? String(row.reminder) : "10"
        repeatValue=row ? row.repeat : "none"
        deleting=false;editor=true
    }
    Connections {
        target: page.controller
        function onSaved() { page.editor=false;page.importOpen=false;page.deleting=false;page.keyboardHideRequested() }
    }
    Flickable {
        anchors.fill: parent;clip:true;contentWidth:width;contentHeight:body.height
        boundsBehavior:Flickable.StopAtBounds
        onMovementStarted:page.activity()
        Column {
            id:body;width:parent.width;spacing:12
            SettingText {
                objectName:"calendarAlert";width:parent.width;theme:page.theme;typeface:page.typeface
                role:"accent";visible:!!page.controller&&!!page.controller.alert
                text:page.controller?page.controller.alert:""
            }
            SettingText {
                objectName:"calendarWriteWarning";width:parent.width;theme:page.theme;typeface:page.typeface
                role:"criticalFill";visible:!!page.controller&&!!page.controller.reminderWriteWarning
                text:page.controller?page.controller.reminderWriteWarning:""
            }
            Row {
                width:parent.width;spacing:8;visible:!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen
                Repeater {
                    model:[{id:"month",label:"Місяць"},{id:"week",label:"Тиждень"},{id:"day",label:"День"}]
                    SettingButton {
                        required property var modelData
                        width:(body.width-16)/3;height:56;theme:page.theme;typeface:page.typeface
                        label:modelData.label;filled:!!page.controller&&page.controller.mode===modelData.id
                        onClicked:{page.activity();page.controller.show(modelData.id,page.controller.day)}
                    }
                }
            }
            Row {
                width:parent.width;spacing:8;visible:!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen
                SettingButton { width:64;height:52;theme:page.theme;typeface:page.typeface;label:"‹";onClicked:{page.activity();page.controller.move(-1)} }
                SettingText { width:body.width-224;height:52;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2;horizontalAlignment:Text.AlignHCenter;text:page.controller?page.controller.heading:"" }
                SettingButton { width:64;height:52;theme:page.theme;typeface:page.typeface;label:"›";onClicked:{page.activity();page.controller.move(1)} }
                SettingButton { width:72;height:52;theme:page.theme;typeface:page.typeface;label:"Сьогодні";onClicked:{page.activity();page.controller.today()} }
            }
            Grid {
                width:parent.width;columns:7;spacing:4
                visible:!!page.controller&&page.controller.mode!=="day"&&!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen
                Repeater {
                    model:["Пн","Вт","Ср","Чт","Пт","Сб","Нд"]
                    SettingText { required property string modelData;width:(body.width-24)/7;height:28;theme:page.theme;typeface:page.typeface;role:"muted";horizontalAlignment:Text.AlignHCenter;text:modelData }
                }
                Repeater {
                    model:page.controller?page.controller.cells:[]
                    SettingButton {
                        required property var modelData
                        width:(body.width-24)/7;height:49;theme:page.theme;typeface:page.typeface
                        label:String(modelData.day)+(modelData.hasEvents?" •":"");opacity:modelData.inMonth?1:.55
                        filled:page.controller.day===modelData.date
                        onClicked:{page.activity();page.controller.show(page.controller.mode,modelData.date)}
                    }
                }
            }
            Row {
                width:parent.width;spacing:8;visible:!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen
                SettingButton {objectName:"calendarAdd";width:(body.width-16)/3;height:56;theme:page.theme;typeface:page.typeface;label:"+ Подія";filled:true;enabled:!!page.controller&&page.controller.available&&!page.controller.busy;onClicked:page.edit(null)}
                SettingButton {width:(body.width-16)/3;height:56;theme:page.theme;typeface:page.typeface;label:"Імпорт .ics";enabled:!!page.controller&&page.controller.available&&!page.controller.busy;onClicked:page.importOpen=true}
                SettingButton {width:(body.width-16)/3;height:56;theme:page.theme;typeface:page.typeface;label:"Облікові записи";onClicked:page.accountsOpen=true}
            }
            Row {
                width:parent.width;spacing:8;visible:!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen&&!!page.caldav&&page.caldav.accounts.length>0
                SettingButton {
                    width:160;height:56;theme:page.theme;typeface:page.typeface;label:"Оновити"
                    enabled:!!page.caldav&&!page.caldav.busy
                    onClicked:{if(page.caldav.unlocked)page.caldav.sync();else page.accountsOpen=true}
                }
                SettingText {width:body.width-168;theme:page.theme;typeface:page.typeface;role:"muted";text:page.caldav?page.caldav.cacheStatus:""}
            }
            SettingText {
                width:parent.width;theme:page.theme;typeface:page.typeface;role:"muted"
                visible:!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen&&!!page.caldav&&page.caldav.accounts.length>0
                text:page.caldav?page.caldav.status:""
            }
            Column {
                width:parent.width;spacing:8;visible:!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen
                SettingText {width:parent.width;height:32;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.headline;text:"Події "+(page.controller&&page.controller.mode==="week"?"тижня":page.controller?page.controller.day:"")}
                SettingText {width:parent.width;height:36;theme:page.theme;typeface:page.typeface;role:"muted";visible:!page.controller||page.controller.events.length===0;text:"Немає подій"}
                Repeater {
                    model:page.controller&& !page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen?page.controller.events:[]
                    Rectangle {
                        required property var modelData
                        width:body.width;height:modelData.readonly?100:70;radius:12;color:page.theme.colorFor("card")
                        SettingText {x:12;width:parent.width-24;height:35;theme:page.theme;typeface:page.typeface;text:modelData.title;elide:Text.ElideRight;wrapMode:Text.NoWrap}
                        SettingText {x:12;y:35;width:parent.width-24;height:30;theme:page.theme;typeface:page.typeface;role:"muted";objectName:"calendarDisplayTime";text:modelData.date+" · "+(modelData.allDay?"Увесь день":TimeDisplay.format(modelData.time,page.format24)+" · "+modelData.minutes+" хв")+(modelData.reminder>=0?" · нагадування":"")}
                        Rectangle {x:12;y:68;width:12;height:20;radius:4;visible:!!modelData.readonly;color:modelData.color||"transparent"}
                        SettingText {x:30;y:65;width:parent.width-42;height:32;visible:!!modelData.readonly;theme:page.theme;typeface:page.typeface;role:"muted";elide:Text.ElideRight;wrapMode:Text.NoWrap;text:modelData.readonly?modelData.calendar+" · лише читання":""}
                        MouseArea {anchors.fill:parent;enabled:!!page.controller&&!page.controller.busy&&!modelData.readonly;onClicked:page.edit(modelData)}
                    }
                }
            }
            Row {
                width:parent.width;spacing:8;visible:!!page.controller&&page.controller.eventCount>40&&!page.editor&&!page.guide&&!page.importOpen&&!page.accountsOpen
                SettingButton {width:160;height:52;theme:page.theme;typeface:page.typeface;label:"‹ Попередні";enabled:page.controller&&page.controller.eventPage>0;onClicked:{page.activity();page.controller.pageEvents(-1)}}
                SettingText {width:body.width-336;height:52;theme:page.theme;typeface:page.typeface;horizontalAlignment:Text.AlignHCenter;text:page.controller?(page.controller.eventPage+1)+" / "+Math.ceil(page.controller.eventCount/40):""}
                SettingButton {width:160;height:52;theme:page.theme;typeface:page.typeface;label:"Наступні ›";enabled:page.controller&&(page.controller.eventPage+1)*40<page.controller.eventCount;onClicked:{page.activity();page.controller.pageEvents(1)}}
            }
            Column {
                width:parent.width;spacing:8;visible:page.editor
                SettingText {width:parent.width;height:40;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2;text:page.editing?"Редагувати подію":"Нова подія"}
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"Назва"}
                Rectangle {
                    width:parent.width;height:54;radius:12;color:page.theme.colorFor("card")
                    TextInput {id:nameInput; property string keyboardPurpose: "text"; property string keyboardEnter: "Далі";property var keyboardNext:dateInput;objectName:"calendarTitle";anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:160;clip:true;selectByMouse:true}
                    TextHold {field:nameInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested:function(field,purpose,enterLabel,terminalTarget){page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}}
                }
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"Дата (РРРР-ММ-ДД) та час (ГГ:ХХ)"}
                SettingText {objectName:"calendarEventZone";width:parent.width;theme:page.theme;typeface:page.typeface;visible:!!page.editingZone;text:"Пояс: "+page.editingZone}
                Row {
                    width:parent.width;spacing:8
                    Rectangle {width:(parent.width-8)/2;height:54;radius:12;color:page.theme.colorFor("card")
                        TextInput {id:dateInput; property string keyboardPurpose: "date"; property string keyboardEnter: "Далі";property var keyboardNext:timeInput;anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:10;clip:true;inputMethodHints:Qt.ImhPreferNumbers}
                        TextHold {field:dateInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested:function(field,purpose,enterLabel,terminalTarget){page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}}
                    }
                    Rectangle {width:(parent.width-8)/2;height:54;radius:12;color:page.theme.colorFor("card")
                        TextInput {id:timeInput; property string keyboardPurpose: "time"; property string keyboardEnter: "Далі";property var keyboardNext:durationInput;anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:5;clip:true;inputMethodHints:Qt.ImhPreferNumbers}
                        TextHold {field:timeInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested:function(field,purpose,enterLabel,terminalTarget){page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}}
                    }
                }
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"Тривалість (хв) і нагадування за (хв; −1 — немає)"}
                Row {
                    width:parent.width;spacing:8
                    Rectangle {width:(parent.width-8)/2;height:54;radius:12;color:page.theme.colorFor("card")
                        TextInput {id:durationInput; property string keyboardPurpose: "integer"; property string keyboardEnter: "Далі";property var keyboardNext:reminderInput;anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:4;clip:true;inputMethodHints:Qt.ImhPreferNumbers}
                        TextHold {field:durationInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested:function(field,purpose,enterLabel,terminalTarget){page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}}
                    }
                    Rectangle {width:(parent.width-8)/2;height:54;radius:12;color:page.theme.colorFor("card")
                        TextInput {id:reminderInput; property string keyboardPurpose: "signed"; property string keyboardEnter: "Готово";anchors.fill:parent;padding:12;font.pixelSize:20;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:5;clip:true;inputMethodHints:Qt.ImhPreferNumbers}
                        TextHold {field:reminderInput;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested:function(field,purpose,enterLabel,terminalTarget){page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}}
                    }
                }
                Flow {
                    width:parent.width;spacing:8
                    Repeater {
                        model:page.repeats
                        SettingButton {required property var modelData;height:48;theme:page.theme;typeface:page.typeface;label:modelData.name;filled:page.repeatValue===modelData.id;onClicked:page.repeatValue=modelData.id}
                    }
                }
                SettingButton {objectName:"calendarSave";width:parent.width;height:56;theme:page.theme;typeface:page.typeface;filled:true;label:"Зберегти";enabled:!!page.controller&&!page.controller.busy&&nameInput.text.trim().length>0&&/^\d+$/.test(durationInput.text)&&/^-?\d+$/.test(reminderInput.text);onClicked:{page.keyboardHideRequested();page.controller.saveEvent(page.editing,nameInput.text,dateInput.text+"T"+timeInput.text,Number(durationInput.text),page.repeatValue,Number(reminderInput.text))}}
                SettingButton {width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:page.deleting?"Так, видалити всю серію":"Видалити подію / серію";role:"criticalFill";visible:!!page.editing;enabled:!!page.controller&&!page.controller.busy;onClicked:{if(page.deleting)page.controller.deleteEvent(page.editing);else page.deleting=true}}
                SettingButton {width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Скасувати";onClicked:page.back()}
            }
            Column {
                width:parent.width;spacing:12;visible:page.importOpen
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"Збережіть .ics у домашній теці. Введіть шлях до файла, наприклад Downloads/calendar.ics. Імпорт додає локальні копії; це не підписка. Складні повторення й події без часу відхиляються."}
                Rectangle {width:parent.width;height:56;radius:12;color:page.theme.colorFor("card")
                    TextInput {id:importPath; property string keyboardPurpose: "path"; property string keyboardEnter: "Готово";anchors.fill:parent;padding:12;font.pixelSize:18;font.family:page.typeface;color:page.theme.colorFor("primary");maximumLength:2048;clip:true}
                    TextHold {field:importPath;host:page;theme:page.theme;typeface:page.typeface;onKeyboardRequested:function(field,purpose,enterLabel,terminalTarget){page.keyboardRequested(field,purpose,enterLabel,terminalTarget)}}
                }
                SettingButton {width:parent.width;height:56;theme:page.theme;typeface:page.typeface;label:"Імпортувати";filled:true;enabled:!!page.controller&&!page.controller.busy&&!!importPath.text;onClicked:{page.keyboardHideRequested();page.controller.importFile(importPath.text)}}
                SettingButton {width:parent.width;height:52;theme:page.theme;typeface:page.typeface;label:"Назад";onClicked:page.back()}
            }
            Column {
                width:parent.width;spacing:14;visible:page.guide
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2;text:"Google Calendar"}
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"1. На комп’ютері відкрийте calendar.google.com.\n2. Налаштування → Імпорт і експорт → Експорт.\n3. Розпакуйте ZIP, перенесіть потрібний .ics до планшета.\n4. Тут натисніть «Імпорт .ics». Це копія, не синхронізація. Секретну адресу iCal не вставляйте в чат чи відкритий файл."}
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;metric:theme.typeScale.title2;text:"Apple Calendar"}
                SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;text:"1. На Mac відкрийте Календар і виберіть календар.\n2. Файл → Експорт → Експорт. Збережіть .ics.\n3. Перенесіть файл до домашньої теки планшета й імпортуйте.\nДля підписки CalDAV iCloud відкрийте «Облікові записи». Потрібен пароль застосунку Apple. Google OAuth не реалізовано."}
                SettingButton {width:parent.width;height:56;theme:page.theme;typeface:page.typeface;label:"Назад";onClicked:page.back()}
            }
            Loader {
                width:parent.width
                active:page.accountsOpen&&!!page.caldav
                sourceComponent:CalendarAccounts {
                    width:body.width
                    theme:page.theme;typeface:page.typeface;host:page;controller:page.caldav
                    onBackRequested:page.back()
                    onGuideRequested:{page.accountsOpen=false;page.guide=true}
                    onKeyboardRequested:function(f,p,e,t){page.keyboardRequested(f,p,e,t)}
                    onKeyboardHideRequested:page.keyboardHideRequested()
                }
            }
            SettingText {width:parent.width;theme:page.theme;typeface:page.typeface;role:"criticalFill";visible:!!page.controller&&!!page.controller.error;text:page.controller?page.controller.error:""}
        }
    }
}
