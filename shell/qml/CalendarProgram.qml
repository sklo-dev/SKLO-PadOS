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
    readonly property bool main: !editor && !guide && !importOpen && !accountsOpen
    readonly property string mode: controller ? controller.mode : "month"
    readonly property var months: ["січня","лютого","березня","квітня","травня","червня","липня","серпня","вересня","жовтня","листопада","грудня"]
    readonly property var weekdays: ["Пн","Вт","Ср","Чт","Пт","Сб","Нд"]
    function longDate(iso) {
        const p = String(iso).split("-")
        return p.length === 3 ? Number(p[2]) + " " + months[Number(p[1]) - 1] + " " + p[0] : ""
    }
    readonly property string rangeText: {
        if (!controller) return ""
        if (mode === "month") return controller.heading
        if (mode === "day") return longDate(controller.day)
        const c = controller.cells
        return c.length === 7 ? longDate(c[0].date) + " – " + longDate(c[6].date) : ""
    }
    function back() {
        if (editor && deleting) { deleting = false; return true }
        if (accountsOpen && accountsLoader.item && accountsLoader.item.back()) return true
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
        deleting=false;editor=true;editorScroll.contentY=0
    }
    function save() {
        keyboardHideRequested()
        controller.saveEvent(editing,nameInput.text,dateInput.text+"T"+timeInput.text,Number(durationInput.text),repeatValue,Number(reminderInput.text))
    }
    function choose(day) { page.activity(); page.controller.show(page.controller.mode, day) }
    function step(direction) { page.activity(); page.controller.move(direction) }
    Connections {
        target: page.controller
        function onSaved() { page.editor=false;page.importOpen=false;page.deleting=false;page.keyboardHideRequested() }
    }

    Item {
        x: 24; width: page.width - 48; height: page.height - 16
        visible: page.main
        TnText { y: 12; height: 34; theme: page.theme; size: 26; weight: Font.Bold; text: "Календар" }
        TnText {
            y: 48; width: 340; height: 24; theme: page.theme; size: 14; color: page.theme.inkMuted
            text: page.rangeText + (page.controller && page.mode !== "month" ? " · Подій: " + page.controller.eventCount : "")
        }
        Row {
            anchors.right: parent.right; y: 18; spacing: 8
            TnButton {
                objectName: "calendarImport"; theme: page.theme; label: "Імпорт .ics"
                enabled: !!page.controller && page.controller.available && !page.controller.busy
                onClicked: page.importOpen = true
            }
            TnButton { objectName: "calendarAccountsButton"; theme: page.theme; label: "Облікові записи"; onClicked: page.accountsOpen = true }
        }
        Column {
            id: notices
            y: 80; width: parent.width; spacing: 4
            TnText {
                objectName: "calendarAlert"; width: parent.width; theme: page.theme; color: page.theme.accent; weight: Font.DemiBold
                visible: !!page.controller && !!page.controller.alert; wrapMode: Text.Wrap; maximumLineCount: 2
                text: page.controller ? page.controller.alert : ""
            }
            TnText {
                objectName: "calendarWriteWarning"; width: parent.width; theme: page.theme; color: page.theme.danger
                visible: !!page.controller && !!page.controller.reminderWriteWarning; wrapMode: Text.Wrap; maximumLineCount: 2
                text: page.controller ? page.controller.reminderWriteWarning : ""
            }
            TnText {
                objectName: "calendarError"; width: parent.width; theme: page.theme; color: page.theme.danger
                visible: !!page.controller && !!page.controller.error; wrapMode: Text.Wrap; maximumLineCount: 2
                text: page.controller ? page.controller.error : ""
            }
            Row {
                width: parent.width; spacing: 12
                visible: !!page.caldav && page.caldav.accounts.length > 0
                TnButton {
                    objectName: "calendarSync"; theme: page.theme; label: "Оновити"; icon: "reset"
                    enabled: !!page.caldav && !page.caldav.busy
                    onClicked: { if (page.caldav.unlocked) page.caldav.sync(); else page.accountsOpen = true }
                }
                TnText {
                    width: parent.width - 150; height: 44; theme: page.theme; size: 13; color: page.theme.inkMuted
                    wrapMode: Text.Wrap; maximumLineCount: 2
                    text: page.caldav ? [page.caldav.cacheStatus, page.caldav.status].filter(t => t).join("\n") : ""
                }
            }
        }
        Row {
            id: modeRow
            y: notices.y + notices.height + (notices.height ? 8 : 0); spacing: 8
            Rectangle {
                width: modeRow.parent.width - todayButton.width - addButton.width - 16; height: 48
                radius: page.theme.radiusPanel; color: page.theme.surface; border.width: 1; border.color: page.theme.border
                Row {
                    x: 2; y: 2; spacing: 2
                    Repeater {
                        model: [{id:"month",label:"Місяць"},{id:"week",label:"Тиждень"},{id:"day",label:"День"}]
                        TnButton {
                            required property var modelData
                            width: (parent.parent.width - 8) / 3; height: 44; theme: page.theme
                            label: modelData.label; kind: page.mode === modelData.id ? "primary" : "plain"
                            onClicked: { page.activity(); page.controller.show(modelData.id, page.controller.day) }
                        }
                    }
                }
            }
            TnButton { id: todayButton; height: 48; theme: page.theme; label: "Сьогодні"; onClicked: { page.activity(); page.controller.today() } }
            TnButton {
                id: addButton; objectName: "calendarAdd"; height: 48; theme: page.theme; label: "+ Подія"; kind: "primary"
                enabled: !!page.controller && page.controller.available && !page.controller.busy
                onClicked: page.edit(null)
            }
        }
        Item {
            id: body
            y: modeRow.y + 60; width: parent.width; height: Math.max(0, parent.height - y)

            // Місяць і події вибраного дня.
            Item {
                anchors.fill: parent; visible: page.mode === "month"
                Rectangle {
                    id: monthCard
                    width: parent.width; height: monthColumn.height + 24
                    radius: page.theme.cardRadius; color: page.theme.surface; border.width: 1; border.color: page.theme.border
                    Column {
                        id: monthColumn
                        x: 12; y: 12; width: parent.width - 24; spacing: 4
                        Item {
                            width: parent.width; height: 44
                            TnButton { width: 44; theme: page.theme; kind: "plain"; icon: "left"; accessibleName: "Попередній місяць"; onClicked: page.step(-1) }
                            TnText {
                                anchors.fill: parent; theme: page.theme; size: 17; weight: Font.Bold
                                horizontalAlignment: Text.AlignHCenter; text: page.controller ? page.controller.heading : ""
                            }
                            TnButton { anchors.right: parent.right; width: 44; theme: page.theme; kind: "plain"; icon: "right"; accessibleName: "Наступний місяць"; onClicked: page.step(1) }
                        }
                        Row {
                            Repeater {
                                model: page.weekdays
                                TnText {
                                    required property string modelData
                                    width: monthColumn.width / 7; height: 22; theme: page.theme; size: 12; color: page.theme.inkMuted
                                    horizontalAlignment: Text.AlignHCenter; text: modelData
                                }
                            }
                        }
                        Grid {
                            columns: 7
                            Repeater {
                                model: page.controller && page.mode === "month" ? page.controller.cells : []
                                Rectangle {
                                    id: cell
                                    required property var modelData
                                    readonly property bool chosen: page.controller.day === modelData.date
                                    objectName: "calendarCell"
                                    width: monthColumn.width / 7; height: 46; radius: page.theme.radiusControl
                                    color: chosen ? page.theme.accent : "transparent"
                                    TnText {
                                        y: 4; width: parent.width; height: 26; theme: page.theme; mono: true; size: 15; weight: Font.DemiBold
                                        horizontalAlignment: Text.AlignHCenter; text: cell.modelData.day
                                        color: cell.chosen ? page.theme.accentInk : cell.modelData.inMonth ? page.theme.ink : page.theme.inkSubtle
                                    }
                                    Rectangle {
                                        anchors.horizontalCenter: parent.horizontalCenter; y: 33; width: 6; height: 6; radius: 3
                                        visible: cell.modelData.hasEvents; color: cell.chosen ? page.theme.accentInk : page.theme.accent
                                    }
                                    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: page.choose(cell.modelData.date) }
                                    Accessible.role: Accessible.Button
                                    Accessible.name: page.longDate(modelData.date)
                                }
                            }
                        }
                    }
                }
                TnText {
                    y: monthCard.height + 8; width: parent.width; height: 28; theme: page.theme; weight: Font.Bold
                    text: page.controller ? "Події · " + page.longDate(page.controller.day) : ""
                }
                ListView {
                    id: agenda
                    objectName: "calendarAgenda"
                    y: monthCard.height + 40; width: parent.width
                    height: Math.max(0, parent.height - y - (pager.visible ? 56 : 0))
                    clip: true; spacing: 8
                    onMovementStarted: page.activity()
                    model: page.controller && page.main && page.mode === "month" ? page.controller.events : []
                    delegate: Rectangle {
                        id: entry
                        required property var modelData
                        width: agenda.width; height: modelData.readonly ? 84 : 64
                        radius: page.theme.radiusPanel; color: page.theme.surface; border.width: 1; border.color: page.theme.border
                        Rectangle {
                            x: 10; y: 10; width: 5; height: parent.height - 20; radius: 2.5
                            color: entry.modelData.readonly ? (entry.modelData.color || page.theme.accent) : page.theme.accent
                        }
                        TnText { x: 26; y: 8; width: parent.width - 40; height: 24; theme: page.theme; weight: Font.Bold; text: entry.modelData.title }
                        TnText {
                            objectName: "calendarDisplayTime"
                            x: 26; y: 34; width: parent.width - 40; height: 22; theme: page.theme; size: 13; color: page.theme.inkMuted
                            text: entry.modelData.date + " · " + (entry.modelData.allDay ? "Увесь день" : TimeDisplay.format(entry.modelData.time, page.format24) + " · " + entry.modelData.minutes + " хв") + (entry.modelData.reminder >= 0 ? " · нагадування" : "")
                        }
                        TnText {
                            x: 26; y: 56; width: parent.width - 40; height: 22; visible: !!entry.modelData.readonly
                            theme: page.theme; size: 13; color: page.theme.inkSubtle
                            text: entry.modelData.readonly ? entry.modelData.calendar + " · лише читання" : ""
                        }
                        MouseArea { anchors.fill: parent; enabled: !!page.controller && !page.controller.busy && !entry.modelData.readonly; onClicked: page.edit(entry.modelData) }
                    }
                    TnText {
                        anchors.fill: parent; theme: page.theme; color: page.theme.inkMuted
                        horizontalAlignment: Text.AlignHCenter; visible: agenda.count === 0; text: "Немає подій"
                    }
                }
                Row {
                    id: pager
                    y: parent.height - 48; width: parent.width; spacing: 8
                    visible: !!page.controller && page.controller.eventCount > 40
                    TnButton { width: 160; theme: page.theme; label: "‹ Попередні"; enabled: !!page.controller && page.controller.eventPage > 0; onClicked: { page.activity(); page.controller.pageEvents(-1) } }
                    TnText { width: parent.width - 336; height: 44; theme: page.theme; horizontalAlignment: Text.AlignHCenter; text: page.controller ? (page.controller.eventPage + 1) + " / " + Math.ceil(page.controller.eventCount / 40) : "" }
                    TnButton { width: 160; theme: page.theme; label: "Наступні ›"; enabled: !!page.controller && (page.controller.eventPage + 1) * 40 < page.controller.eventCount; onClicked: { page.activity(); page.controller.pageEvents(1) } }
                }
            }

            // Тиждень або день: годинна шкала.
            Rectangle {
                id: timeCard
                anchors.fill: parent; visible: page.mode !== "month"
                radius: page.theme.cardRadius; color: page.theme.surface; border.width: 1; border.color: page.theme.border
                readonly property var rows: page.controller && page.main && page.mode !== "month" ? page.controller.timeline : []
                readonly property var days: !page.controller || page.mode === "month" ? [] :
                    page.mode === "week" ? page.controller.cells : [{date: page.controller.day, day: 0}]
                readonly property var allDay: rows.filter(r => r.startMinute < 0)
                readonly property real gutter: 56
                readonly property real columnWidth: days.length ? (width - gutter - 12) / days.length : 0
                readonly property real hourHeight: 52
                function scrollToFirst() {
                    const starts = rows.filter(r => r.startMinute >= 0).map(r => r.startMinute)
                    const first = starts.length ? Math.min(...starts) : 480
                    hours.contentY = Math.max(0, Math.min(first / 60 * hourHeight - 8, hours.contentHeight - hours.height))
                }
                onRowsChanged: Qt.callLater(scrollToFirst)
                onVisibleChanged: Qt.callLater(scrollToFirst)
                Item {
                    id: dayHeader
                    x: 0; y: 8; width: parent.width; height: 52
                    TnButton { x: 8; y: 4; width: 44; theme: page.theme; kind: "plain"; icon: "left"; accessibleName: "Назад у часі"; onClicked: page.step(-1) }
                    TnText {
                        x: timeCard.gutter; width: parent.width - 2 * x; height: 52; visible: page.mode === "day"
                        theme: page.theme; weight: Font.Bold; horizontalAlignment: Text.AlignHCenter
                        text: page.controller ? page.longDate(page.controller.day) + (page.controller.eventCount ? " · подій: " + page.controller.eventCount : " · вільний день") : ""
                    }
                    Row {
                        x: timeCard.gutter; visible: page.mode === "week"
                        Repeater {
                            model: page.mode === "week" ? timeCard.days : []
                            Rectangle {
                                id: weekDay
                                required property var modelData
                                required property int index
                                readonly property bool chosen: !!page.controller && page.controller.day === modelData.date
                                objectName: "calendarWeekDay"
                                width: (timeCard.width - timeCard.gutter - 52) / 7; height: 52; radius: page.theme.radiusControl
                                color: chosen ? page.theme.accent : "transparent"
                                TnText { y: 4; width: parent.width; height: 18; theme: page.theme; size: 12; horizontalAlignment: Text.AlignHCenter; text: page.weekdays[weekDay.index]; color: weekDay.chosen ? page.theme.accentInk : page.theme.inkMuted }
                                TnText { y: 24; width: parent.width; height: 22; theme: page.theme; mono: true; weight: Font.Bold; horizontalAlignment: Text.AlignHCenter; text: weekDay.modelData.day; color: weekDay.chosen ? page.theme.accentInk : page.theme.ink }
                                TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: page.choose(weekDay.modelData.date) }
                            }
                        }
                    }
                    TnButton { x: parent.width - 52; y: 4; width: 44; theme: page.theme; kind: "plain"; icon: "right"; accessibleName: "Вперед у часі"; onClicked: page.step(1) }
                }
                Flow {
                    id: allDayStrip
                    x: timeCard.gutter; y: 64; width: parent.width - x - 12; spacing: 6
                    height: timeCard.allDay.length ? Math.min(implicitHeight, 92) : 0
                    clip: true
                    Repeater {
                        model: timeCard.allDay
                        Rectangle {
                            id: chip
                            required property var modelData
                            width: Math.min(280, allDayStrip.width); height: 40; radius: page.theme.radiusSmall
                            color: page.theme.accentSoft; border.width: 1; border.color: modelData.color || page.theme.accent
                            TnText {
                                objectName: "calendarDisplayTime"
                                x: 8; width: parent.width - 16; height: parent.height; theme: page.theme; size: 13
                                text: "Увесь день · " + chip.modelData.title + (chip.modelData.readonly ? " · " + chip.modelData.calendar + " · лише читання" : "")
                            }
                            MouseArea { anchors.fill: parent; enabled: !!page.controller && !page.controller.busy && !chip.modelData.readonly; onClicked: page.edit(chip.modelData) }
                        }
                    }
                }
                Flickable {
                    id: hours
                    objectName: "calendarHours"
                    x: 0; y: 68 + allDayStrip.height; width: parent.width; height: Math.max(0, parent.height - y - 8)
                    clip: true; contentWidth: width; contentHeight: 24 * timeCard.hourHeight + 12
                    boundsBehavior: Flickable.StopAtBounds
                    onMovementStarted: page.activity()
                    Repeater {
                        model: 24
                        Item {
                            required property int index
                            y: index * timeCard.hourHeight; width: hours.width; height: 1
                            Rectangle { x: timeCard.gutter; width: parent.width - x - 12; height: 1; color: page.theme.border }
                            TnText { x: 6; y: -2; height: 18; theme: page.theme; mono: true; size: 11; color: page.theme.inkSubtle; text: String(parent.index).padStart(2, "0") + ":00" }
                        }
                    }
                    Repeater {
                        model: timeCard.rows.filter(r => r.startMinute >= 0)
                        Rectangle {
                            id: block
                            objectName: "calendarBlock"
                            required property var modelData
                            readonly property int column: Math.max(0, timeCard.days.findIndex(d => d.date === modelData.date))
                            readonly property string shownTime: TimeDisplay.format(modelData.time, page.format24)
                            x: timeCard.gutter + column * timeCard.columnWidth + modelData.lane * (timeCard.columnWidth / modelData.lanes) + 2
                            y: modelData.startMinute / 60 * timeCard.hourHeight + 2
                            width: timeCard.columnWidth / modelData.lanes - 4
                            height: Math.max(44, (modelData.endMinute - modelData.startMinute) / 60 * timeCard.hourHeight - 2)
                            radius: page.theme.radiusSmall; clip: true
                            color: page.theme.surfaceAlt
                            border.width: 2; border.color: modelData.readonly ? (modelData.color || page.theme.accent) : page.theme.accent
                            Column {
                                x: 6; y: 4; width: parent.width - 12
                                TnText {
                                    width: parent.width; theme: page.theme; size: page.mode === "week" ? 11 : 15; weight: Font.Bold
                                    text: block.modelData.title
                                }
                                TnText {
                                    objectName: "calendarDisplayTime"
                                    width: parent.width; theme: page.theme; size: page.mode === "week" ? 11 : 13; color: page.theme.inkMuted
                                    text: page.mode === "week" ? block.shownTime :
                                          block.shownTime + " · " + block.modelData.minutes + " хв" +
                                          (block.modelData.reminder >= 0 ? " · нагадування" : "") +
                                          (block.modelData.readonly ? " · " + block.modelData.calendar + " · лише читання" : "")
                                }
                                TnText {
                                    width: parent.width; theme: page.theme; size: 11; color: page.theme.inkSubtle
                                    visible: !!block.modelData.readonly && block.height >= 60
                                    text: block.modelData.readonly ? "лише читання" : ""
                                }
                            }
                            MouseArea { anchors.fill: parent; enabled: !!page.controller && !page.controller.busy && !block.modelData.readonly; onClicked: page.edit(block.modelData) }
                        }
                    }
                }
            }
        }
    }

    Item {
        x: 24; width: page.width - 48; height: page.height - 16
        visible: page.editor
        TnText { y: 16; width: parent.width - 300; height: 48; theme: page.theme; size: 24; weight: Font.Bold; text: page.editing ? "Редагувати подію" : "Нова подія" }
        Row {
            anchors.right: parent.right; y: 16; spacing: 12
            TnButton { objectName: "calendarCancel"; width: 130; height: 48; theme: page.theme; label: "Скасувати"; onClicked: page.back() }
            TnButton {
                objectName: "calendarSave"; width: 130; height: 48; theme: page.theme; kind: "primary"; label: "Зберегти"
                enabled: !!page.controller && !page.controller.busy && nameInput.text.trim().length > 0 && /^\d+$/.test(durationInput.text) && /^-?\d+$/.test(reminderInput.text)
                onClicked: page.save()
            }
        }
        TnScroll {
            id: editorScroll
            y: 80; width: parent.width; height: parent.height - y
            onMovementStarted: page.activity()
            TnText {
                width: parent.width; theme: page.theme; color: page.theme.danger; wrapMode: Text.Wrap
                visible: !!page.controller && !!page.controller.error; text: page.controller ? page.controller.error : ""
            }
            TnText { theme: page.theme; size: 13; weight: Font.DemiBold; color: page.theme.inkMuted; text: "Назва" }
            TnField {
                id: nameInput; width: parent.width; inputName: "calendarTitle"; theme: page.theme; host: page
                placeholder: "Наприклад: візит до лікаря"; maximumLength: 160; enterLabel: "Далі"; next: dateInput
                onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
            }
            TnText { theme: page.theme; size: 13; weight: Font.DemiBold; color: page.theme.inkMuted; text: "Дата (РРРР-ММ-ДД) та час (ГГ:ХХ)" }
            TnText {
                objectName: "calendarEventZone"; width: parent.width; theme: page.theme; size: 13; color: page.theme.inkMuted
                visible: !!page.editingZone; text: "Пояс: " + page.editingZone
            }
            Row {
                width: parent.width; spacing: 12
                TnField {
                    id: dateInput; width: (parent.width - 12) / 2; theme: page.theme; host: page; mono: true
                    inputName: "calendarDate"; purpose: "date"; enterLabel: "Далі"; next: timeInput; maximumLength: 10; inputMethodHints: Qt.ImhPreferNumbers
                    onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
                }
                TnField {
                    id: timeInput; width: (parent.width - 12) / 2; theme: page.theme; host: page; mono: true
                    inputName: "calendarTime"; purpose: "time"; enterLabel: "Далі"; next: durationInput; maximumLength: 5; inputMethodHints: Qt.ImhPreferNumbers
                    onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
                }
            }
            TnText { width: parent.width; theme: page.theme; size: 13; weight: Font.DemiBold; color: page.theme.inkMuted; text: "Тривалість (хв) і нагадування за (хв; −1 — немає)" }
            Row {
                width: parent.width; spacing: 12
                TnField {
                    id: durationInput; width: (parent.width - 12) / 2; theme: page.theme; host: page; mono: true
                    inputName: "calendarDuration"; purpose: "integer"; enterLabel: "Далі"; next: reminderInput; maximumLength: 4; inputMethodHints: Qt.ImhPreferNumbers
                    onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
                }
                TnField {
                    id: reminderInput; width: (parent.width - 12) / 2; theme: page.theme; host: page; mono: true
                    inputName: "calendarReminder"; purpose: "signed"; maximumLength: 5; inputMethodHints: Qt.ImhPreferNumbers
                    onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
                }
            }
            TnText { theme: page.theme; size: 13; weight: Font.DemiBold; color: page.theme.inkMuted; text: "Повторення" }
            Flow {
                width: parent.width; spacing: 8
                Repeater {
                    model: page.repeats
                    TnButton {
                        required property var modelData
                        theme: page.theme; label: modelData.name; kind: page.repeatValue === modelData.id ? "primary" : "alt"
                        onClicked: page.repeatValue = modelData.id
                    }
                }
            }
            TnButton {
                objectName: "calendarDelete"
                width: parent.width; height: 52; theme: page.theme; icon: "trash"
                label: page.deleting ? "Так, видалити всю серію" : "Видалити подію / серію"
                kind: page.deleting ? "danger" : "dangerSoft"; visible: !!page.editing
                enabled: !!page.controller && !page.controller.busy
                onClicked: { if (page.deleting) page.controller.deleteEvent(page.editing); else page.deleting = true }
            }
        }
    }

    Item {
        x: 24; width: page.width - 48; height: page.height - 16
        visible: page.importOpen
        TnText { y: 16; height: 48; theme: page.theme; size: 24; weight: Font.Bold; text: "Імпорт .ics" }
        TnScroll {
            y: 80; width: parent.width; height: parent.height - y; spacing: 16
            TnText {
                width: parent.width; theme: page.theme; color: page.theme.inkMuted; wrapMode: Text.Wrap; elide: Text.ElideNone
                text: "Збережіть .ics у домашній теці. Введіть шлях до файла, наприклад Downloads/calendar.ics. Імпорт додає локальні копії; це не підписка. Складні повторення й події без часу відхиляються."
            }
            TnField {
                id: importPath; width: parent.width; theme: page.theme; host: page
                inputName: "calendarImportPath"; purpose: "path"; maximumLength: 2048; placeholder: "Downloads/calendar.ics"
                onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
            }
            Row {
                width: parent.width; spacing: 12
                TnButton { width: (parent.width - 12) / 2; height: 52; theme: page.theme; label: "Скасувати"; onClicked: page.back() }
                TnButton {
                    width: (parent.width - 12) / 2; height: 52; theme: page.theme; kind: "primary"; label: "Імпортувати"
                    enabled: !!page.controller && !page.controller.busy && !!importPath.text
                    onClicked: { page.keyboardHideRequested(); page.controller.importFile(importPath.text) }
                }
            }
            TnText {
                width: parent.width; theme: page.theme; color: page.theme.danger; wrapMode: Text.Wrap
                visible: !!page.controller && !!page.controller.error; text: page.controller ? page.controller.error : ""
            }
        }
    }

    Item {
        x: 24; width: page.width - 48; height: page.height - 16
        visible: page.guide
        TnText { y: 16; height: 48; theme: page.theme; size: 24; weight: Font.Bold; text: "Імпорт Google / Apple" }
        TnScroll {
            y: 80; width: parent.width; height: parent.height - y; spacing: 16
            TnText { theme: page.theme; size: 19; weight: Font.Bold; text: "Google Calendar" }
            TnText { width: parent.width; theme: page.theme; wrapMode: Text.Wrap; elide: Text.ElideNone; text: "1. На комп’ютері відкрийте calendar.google.com.\n2. Налаштування → Імпорт і експорт → Експорт.\n3. Розпакуйте ZIP, перенесіть потрібний .ics до планшета.\n4. Тут натисніть «Імпорт .ics». Це копія, не синхронізація. Секретну адресу iCal не вставляйте в чат чи відкритий файл." }
            TnText { theme: page.theme; size: 19; weight: Font.Bold; text: "Apple Calendar" }
            TnText { width: parent.width; theme: page.theme; wrapMode: Text.Wrap; elide: Text.ElideNone; text: "1. На Mac відкрийте Календар і виберіть календар.\n2. Файл → Експорт → Експорт. Збережіть .ics.\n3. Перенесіть файл до домашньої теки планшета й імпортуйте.\nДля підписки CalDAV iCloud відкрийте «Облікові записи». Потрібен пароль застосунку Apple. Google OAuth не реалізовано." }
            TnButton { width: parent.width; height: 52; theme: page.theme; kind: "primary"; label: "Зрозуміло"; onClicked: page.back() }
        }
    }

    Item {
        x: 24; width: page.width - 48; height: page.height - 16
        visible: page.accountsOpen
        TnScroll {
            y: 16; width: parent.width; height: parent.height - y
            onMovementStarted: page.activity()
            Loader {
                id: accountsLoader
                width: parent.width
                active: page.accountsOpen && !!page.caldav
                sourceComponent: CalendarAccounts {
                    width: accountsLoader.width
                    theme: page.theme; typeface: page.theme.fontFamily; host: page; controller: page.caldav
                    onGuideRequested: { page.accountsOpen = false; page.guide = true }
                    onImportRequested: { page.accountsOpen = false; page.importOpen = true }
                    onKeyboardRequested: function(f,p,e,t) { page.keyboardRequested(f,p,e,t) }
                    onKeyboardHideRequested: page.keyboardHideRequested()
                }
            }
            TnText {
                width: parent.width; theme: page.theme; color: page.theme.danger; wrapMode: Text.Wrap
                visible: !!page.controller && !!page.controller.error; text: page.controller ? page.controller.error : ""
            }
        }
    }
}
