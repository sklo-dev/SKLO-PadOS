// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// The clock itself belongs to StatusBar; Home keeps the room for it.
Item {
    id: panel
    objectName: "homePanel"
    width: 768; height: 1024
    required property var settings
    required property var theme
    required property var live
    property var controller: null
    property bool clockLarge: true
    signal openRequested(string appId)
    signal newNoteRequested()
    signal noteRequested(string ident)
    signal launchRequested(string appId)

    readonly property var hub: controller && controller.hub ? controller.hub : null
    readonly property var summary: hub ? hub.data : null
    // The separately installed SKLO News takes the place of the reminders card; without it the reminders stay.
    readonly property var news: controller && controller.news && controller.news.available ? controller.news : null
    readonly property real gridTop: clockLarge ? 236 : 148
    readonly property real gridBottom: 886
    readonly property real cardWidth: (width - 2 * theme.screenMargin - theme.spaceLg) / 2
    readonly property real topHeight: clockLarge ? 248 : (gridBottom - gridTop - theme.spaceLg) / 2
    readonly property real bottomHeight: clockLarge ? 214 : topHeight
    readonly property int maxRows: clockLarge ? 3 : 4

    function refresh() {
        if (!hub || !visible) return
        hub.refresh()
        hub.refreshNotes()
    }
    onVisibleChanged: { refresh(); showNews() }
    onHubChanged: refresh()
    onControllerChanged: showNews()
    function showNews() { if (controller && controller.news) controller.news.setVisible(visible) }

    function eventsText(count) {
        if (count === 0) return "Вільний день"
        const one = count % 10, two = count % 100
        const word = one === 1 && two !== 11 ? " подія" : one >= 2 && one <= 4 && (two < 12 || two > 14) ? " події" : " подій"
        return count + word + (clockLarge ? " сьогодні" : "")
    }
    function pad(value) { return (value < 10 ? "0" : "") + value }
    function countdown(seconds) {
        const hours = Math.floor(seconds / 3600)
        return (hours ? hours + ":" : "") + pad(Math.floor(seconds / 60) % 60) + ":" + pad(seconds % 60)
    }

    component Label: Text {
        required property var theme
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: theme.ink
        font.family: theme.fontFamily
        font.pixelSize: theme.fontSecondary
    }
    component Press: TapHandler {
        gesturePolicy: TapHandler.ReleaseWithinBounds
    }
    // Small action with a soft accent or neutral fill.
    component HubButton: Rectangle {
        id: button
        required property var theme
        property string text: ""
        property bool soft: true
        signal clicked()
        implicitWidth: Math.max(theme.touchTarget, caption.implicitWidth + 2 * theme.spaceMd + 2)
        implicitHeight: theme.touchTarget
        radius: theme.radiusControl
        color: soft ? theme.accentSoft : theme.surfaceAlt
        opacity: hit.pressed ? .7 : 1
        Text {
            id: caption
            anchors.centerIn: parent
            text: button.text
            textFormat: Text.PlainText
            color: button.soft ? button.theme.accent : button.theme.ink
            font.family: button.theme.fontFamily
            font.pixelSize: button.theme.fontSecondary
            font.weight: Font.DemiBold
        }
        Press { id: hit; onTapped: button.clicked() }
        Accessible.role: Accessible.Button
        Accessible.name: text
    }
    component HubCard: Rectangle {
        id: card
        required property var theme
        property string title: ""
        property string note: ""
        signal titleClicked()
        radius: theme.radiusLarge
        color: theme.surface
        border.width: 1
        border.color: theme.border
        Item {
            objectName: card.objectName + "Title"
            x: card.theme.spaceXl; y: 8
            width: Math.max(card.theme.touchTarget, heading.implicitWidth); height: card.theme.touchTarget
            Label {
                id: heading
                theme: card.theme
                anchors.verticalCenter: parent.verticalCenter
                text: card.title
                font.pixelSize: card.theme.fontBody
                font.weight: Font.DemiBold
            }
            Press { onTapped: card.titleClicked() }
            Accessible.role: Accessible.Button
            Accessible.name: card.title
        }
        Label {
            theme: card.theme
            anchors.right: parent.right; anchors.rightMargin: card.theme.spaceXl
            y: 8; height: card.theme.touchTarget
            verticalAlignment: Text.AlignVCenter
            text: card.note
            color: card.theme.inkMuted
            font.pixelSize: card.theme.fontCaption
        }
    }

    // A baseline-anchored label: its position is stable across tones.
    SvgLabel {
        id: date
        objectName: "homeDate"
        anchorX: panel.clockLarge || !extras.visible ? 384 : extras.x - 8 - width / 2
        baselineY: panel.clockLarge ? 152 : 119
        metric: ({size:17, line:22, tracking:0, weight:500}); centered: true
        color: panel.theme.inkMuted; typeface: panel.theme.fontFamily
        text: panel.live.date === undefined ? "" : panel.live.date
    }
    Label {
        id: eventsLine
        theme: panel.theme
        objectName: "homeEvents"
        visible: panel.clockLarge && !!panel.summary && panel.summary.calendarAvailable
        x: 24; y: 164; width: 720
        horizontalAlignment: Text.AlignHCenter
        text: panel.summary ? panel.eventsText(panel.summary.eventCount) : ""
        color: panel.theme.inkMuted
    }
    Row {
        id: extras
        visible: !!panel.summary
        // Large: one line under the date. Small: everything in one line.
        x: panel.clockLarge ? (panel.width - width) / 2 : 396 - width / 2 + date.width / 2 + 4
        y: panel.clockLarge ? 188 : 92
        height: panel.theme.touchTarget
        spacing: panel.theme.spaceSm
        Label {
            theme: panel.theme
            objectName: "homeEventsInline"
            visible: !panel.clockLarge && !!panel.summary && panel.summary.calendarAvailable
            height: parent.height; verticalAlignment: Text.AlignVCenter
            text: panel.summary ? "· " + panel.eventsText(panel.summary.eventCount) + " ·" : ""
            color: panel.theme.inkMuted
            font.pixelSize: panel.theme.fontBody
        }
        Item {
            id: alarm
            objectName: "homeAlarm"
            visible: !!panel.summary && panel.summary.alarmsAvailable
            width: alarmRow.width + 2 * panel.theme.spaceMd; height: parent.height
            readonly property string value: panel.summary && panel.summary.nextAlarm ? panel.summary.nextAlarm : "Вимкн."
            Rectangle {
                anchors.fill: parent; radius: panel.theme.radiusControl
                color: panel.theme.surface; visible: alarmTap.pressed
            }
            Row {
                id: alarmRow
                anchors.centerIn: parent
                spacing: panel.theme.spaceSm
                Label {
                    theme: panel.theme
                    text: panel.clockLarge ? "Найближчий будильник ·" : "Будильник"
                    color: panel.theme.inkMuted
                    font.pixelSize: panel.theme.fontSecondary + 1
                }
                Label {
                    theme: panel.theme
                    objectName: "homeAlarmTime"
                    text: alarm.value
                    font.family: panel.summary && panel.summary.nextAlarm ? panel.theme.monoFamily : panel.theme.fontFamily
                    font.pixelSize: panel.theme.fontSecondary + 1
                    font.weight: Font.DemiBold
                }
            }
            Press { id: alarmTap; onTapped: panel.openRequested("sklo-alarm") }
            Accessible.role: Accessible.Button
            Accessible.name: "Найближчий будильник: " + value
        }
    }

    Grid {
        objectName: "homeHub"
        x: panel.theme.screenMargin; y: panel.gridTop
        columns: 2; spacing: panel.theme.spaceLg
        visible: !!panel.summary

        HubCard {
            theme: panel.theme
            objectName: "homeCalendar"
            width: panel.cardWidth; height: panel.topHeight
            title: "Сьогодні в календарі"
            note: panel.summary ? panel.summary.day : ""
            function open() {
                panel.openRequested("sklo-calendar")
                if (panel.controller.calendar) panel.controller.calendar.today()
            }
            onTitleClicked: open()
            Column {
                id: agenda
                x: panel.theme.spaceXl; y: 60; width: parent.width - 2 * x
                spacing: 10
                Repeater {
                    model: panel.summary ? panel.summary.events.slice(0, panel.maxRows) : []
                    Rectangle {
                        id: event
                        required property var modelData
                        objectName: "homeEvent"
                        width: agenda.width; height: 48
                        radius: panel.theme.radiusControl
                        color: panel.theme.surfaceAlt
                        Rectangle {
                            x: 12; anchors.verticalCenter: parent.verticalCenter
                            width: 4; height: 28; radius: 2
                            color: event.modelData.color || panel.theme.accent
                        }
                        Column {
                            x: 28; width: parent.width - x - 10
                            anchors.verticalCenter: parent.verticalCenter
                            Label { theme: panel.theme; width: parent.width; text: event.modelData.title; font.weight: Font.DemiBold }
                            Label {
                                theme: panel.theme; width: parent.width
                                text: event.modelData.time + " · " + event.modelData.minutes + " хв"
                                color: panel.theme.inkMuted; font.pixelSize: 12
                            }
                        }
                        Press { onTapped: agenda.parent.open() }
                    }
                }
            }
            Column {
                x: panel.theme.spaceXl; width: parent.width - 2 * x
                anchors.verticalCenter: parent.verticalCenter
                visible: !!panel.summary && panel.summary.events.length === 0
                spacing: panel.theme.spaceMd
                Label {
                    theme: panel.theme; width: parent.width; wrapMode: Text.Wrap
                    text: panel.summary && !panel.summary.calendarAvailable ? "Календар недоступний" : "На сьогодні подій немає"
                    color: panel.theme.inkMuted
                }
                HubButton { theme: panel.theme; objectName: "homeOpenCalendar"; text: "Відкрити календар"; onClicked: parent.parent.open() }
            }
        }

        HubCard {
            id: remindersCard
            theme: panel.theme
            objectName: "homeReminders"
            visible: !panel.news
            width: panel.cardWidth; height: panel.topHeight
            title: "Нагадування"
            note: panel.summary && panel.summary.remindersAvailable ? panel.summary.reminderCount + " активн." : ""
            onTitleClicked: panel.openRequested("sklo-reminders")
            Column {
                id: tasks
                x: panel.theme.spaceXl; y: 60; width: parent.width - 2 * x
                spacing: panel.theme.spaceSm
                Repeater {
                    model: panel.summary ? panel.summary.reminders.slice(0, panel.maxRows) : []
                    Rectangle {
                        id: task
                        required property var modelData
                        width: tasks.width; height: 48
                        radius: panel.theme.radiusControl
                        color: panel.theme.surfaceAlt
                        Item {
                            objectName: "homeReminderDone"
                            width: panel.theme.touchTarget; height: parent.height
                            Rectangle {
                                anchors.centerIn: parent
                                width: 24; height: 24; radius: 12
                                color: done.pressed ? panel.theme.accentSoft : "transparent"
                                border.width: 2
                                border.color: done.pressed ? panel.theme.accent : panel.theme.borderStrong
                            }
                            Press { id: done; onTapped: panel.controller.reminders.toggle(task.modelData.id) }
                            Accessible.role: Accessible.Button
                            Accessible.name: "Позначити виконаним: " + task.modelData.title
                        }
                        Item {
                            objectName: "homeReminderText"
                            x: panel.theme.touchTarget; width: parent.width - x - 8; height: parent.height
                            Column {
                                width: parent.width
                                anchors.verticalCenter: parent.verticalCenter
                                Label { theme: panel.theme; width: parent.width; text: task.modelData.title; font.weight: Font.Medium }
                                Label {
                                    theme: panel.theme; width: parent.width; text: task.modelData.due
                                    color: task.modelData.overdue ? panel.theme.danger : panel.theme.inkMuted
                                    font.pixelSize: 12
                                }
                            }
                            Press { onTapped: panel.openRequested("sklo-reminders") }
                        }
                    }
                }
            }
            Column {
                x: panel.theme.spaceXl; width: parent.width - 2 * x
                anchors.verticalCenter: parent.verticalCenter
                visible: !!panel.summary && panel.summary.reminders.length === 0
                spacing: panel.theme.spaceMd
                Label {
                    theme: panel.theme; width: parent.width; wrapMode: Text.Wrap
                    text: panel.summary && !panel.summary.remindersAvailable ? "Нагадування недоступні" : "Усі справи виконано"
                    color: panel.theme.inkMuted
                }
                HubButton { theme: panel.theme; text: "+ Додати нагадування"; onClicked: panel.openRequested("sklo-reminders") }
            }
        }

        HubCard {
            id: newsCard
            theme: panel.theme
            objectName: "homeNews"
            visible: !!panel.news
            width: panel.cardWidth; height: panel.topHeight
            title: "SKLO News"
            readonly property var info: panel.news ? panel.news.data : null
            readonly property var channels: info && info.channels ? info.channels : []
            readonly property string error: panel.news ? panel.news.error : ""
            note: channels.length === 0 ? "" : (error !== "" ? "Немає зв’язку · " : info.stopped > 0 ? "Не вийшло " + info.stopped + " · "
                  : info.working > 0 ? "У роботі " + info.working + " · " : "") + info.updated
            function open() { panel.launchRequested("sklo-news") }
            onTitleClicked: open()
            Column {
                id: newsRows
                x: panel.theme.spaceLg; y: 56; width: parent.width - 2 * x
                height: parent.height - y - panel.theme.spaceLg
                spacing: panel.theme.spaceSm
                Repeater {
                    model: newsCard.channels
                    Rectangle {
                        id: channel
                        required property var modelData
                        objectName: "homeNewsChannel"
                        width: newsRows.width; height: (newsRows.height - 2 * newsRows.spacing) / 3
                        radius: panel.theme.radiusControl
                        color: panel.theme.surfaceAlt
                        Column {
                            x: 14; width: parent.width - 28
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Label { theme: panel.theme; width: parent.width; text: channel.modelData.name; font.weight: Font.DemiBold }
                            Item {
                                width: parent.width; height: detail.height
                                Label {
                                    id: detail
                                    theme: panel.theme; width: parent.width - quick.width - 8
                                    text: channel.modelData.detail
                                    color: channel.modelData.phase === "held" ? panel.theme.warning
                                         : channel.modelData.phase === "published" || channel.modelData.phase === "scheduled" ? panel.theme.accent : panel.theme.inkMuted
                                    font.pixelSize: panel.theme.fontCaption
                                }
                                Label {
                                    id: quick
                                    theme: panel.theme
                                    anchors.right: parent.right
                                    text: channel.modelData.paused ? "Швидкі на паузі" : "Швидкі: " + channel.modelData.quick
                                    color: panel.theme.inkMuted; font.pixelSize: panel.theme.fontCaption
                                }
                            }
                        }
                        Press { onTapped: newsCard.open() }
                        Accessible.role: Accessible.Button
                        Accessible.name: "SKLO News, " + modelData.name + ", " + modelData.detail
                    }
                }
            }
            Label {
                theme: panel.theme
                objectName: "homeNewsEmpty"
                visible: newsCard.channels.length === 0
                x: panel.theme.spaceXl; y: 56; width: parent.width - 2 * x; height: parent.height - y - panel.theme.spaceLg
                verticalAlignment: Text.AlignVCenter; wrapMode: Text.Wrap
                text: newsCard.error !== "" ? newsCard.error : "Отримую стан новин"
                color: panel.theme.inkMuted
            }
        }

        HubCard {
            id: timerCard
            theme: panel.theme
            objectName: "homeTimer"
            width: panel.cardWidth; height: panel.bottomHeight
            title: "Таймер"
            readonly property int seconds: panel.controller && panel.controller.remaining !== undefined ? panel.controller.remaining : 0
            readonly property bool running: !!panel.controller && panel.controller.timerRunning === true
            note: running ? "Йде відлік" : seconds > 0 ? "Пауза" : "Швидкий запуск"
            onTitleClicked: panel.openRequested("sklo-timer")
            Item {
                x: panel.theme.spaceXl; width: parent.width - 2 * x
                y: 52 + (parent.height - 52 - 60 - height) / 2; height: 48
                Label {
                    theme: panel.theme
                    objectName: "homeTimerValue"
                    anchors.verticalCenter: parent.verticalCenter
                    text: panel.countdown(timerCard.seconds)
                    font.pixelSize: panel.clockLarge ? 40 : 48
                    font.weight: Font.Bold
                    font.features: ({"tnum": 1})
                }
                Row {
                    anchors.right: parent.right
                    spacing: panel.theme.spaceSm
                    Rectangle {
                        objectName: "homeTimerToggle"
                        width: 48; height: 48; radius: panel.theme.radiusControl
                        color: toggle.pressed ? panel.theme.accentHover : panel.theme.accent
                        // Drawn glyphs: pause bars or a play triangle.
                        Row {
                            anchors.centerIn: parent; spacing: 5; visible: timerCard.running
                            Repeater { model: 2; Rectangle { width: 5; height: 18; radius: 1.5; color: panel.theme.accentInk } }
                        }
                        Canvas {
                            anchors.centerIn: parent; width: 18; height: 18; visible: !timerCard.running
                            readonly property color ink: panel.theme.accentInk
                            onInkChanged: requestPaint()
                            onPaint: {
                                const c = getContext("2d")
                                c.reset(); c.fillStyle = ink
                                c.moveTo(3, 1); c.lineTo(17, 9); c.lineTo(3, 17); c.closePath(); c.fill()
                            }
                        }
                        Press {
                            id: toggle
                            onTapped: {
                                if (timerCard.seconds === 0) panel.controller.timerStart(300)
                                else panel.controller.timerToggle()
                            }
                        }
                        Accessible.role: Accessible.Button
                        Accessible.name: timerCard.running ? "Пауза таймера" : "Запустити таймер"
                    }
                    Rectangle {
                        objectName: "homeTimerReset"
                        visible: timerCard.seconds > 0
                        width: 48; height: 48; radius: panel.theme.radiusControl
                        color: reset.pressed ? panel.theme.accentSoft : panel.theme.surfaceAlt
                        Text {
                            anchors.centerIn: parent; text: "×"; textFormat: Text.PlainText
                            color: panel.theme.inkMuted
                            font.family: panel.theme.fontFamily; font.pixelSize: panel.theme.fontHeading
                        }
                        Press { id: reset; onTapped: panel.controller.timerCancel() }
                        Accessible.role: Accessible.Button
                        Accessible.name: "Скинути таймер"
                    }
                }
            }
            Row {
                x: panel.theme.spaceXl; width: parent.width - 2 * x
                anchors.bottom: parent.bottom; anchors.bottomMargin: panel.theme.spaceLg
                spacing: panel.theme.spaceSm
                Repeater {
                    model: [5, 10, 15]
                    HubButton {
                        required property int modelData
                        objectName: "homeTimerPreset"
                        theme: panel.theme; soft: false
                        width: (parent.width - 2 * panel.theme.spaceSm) / 3
                        text: modelData + " хв"
                        onClicked: panel.controller.timerStart(modelData * 60)
                    }
                }
            }
        }

        HubCard {
            id: notesCard
            theme: panel.theme
            objectName: "homeNotes"
            width: panel.cardWidth; height: panel.bottomHeight
            title: "Нотатки"
            readonly property var latest: panel.summary && panel.summary.note && panel.summary.note.id ? panel.summary.note : null
            onTitleClicked: panel.openRequested("sklo-notes")
            HubButton {
                theme: panel.theme
                objectName: "homeNewNote"
                anchors.right: parent.right; anchors.rightMargin: panel.theme.spaceLg
                y: 8
                text: "+ Нова"
                onClicked: panel.newNoteRequested()
            }
            Rectangle {
                objectName: "homeNote"
                visible: !!notesCard.latest
                x: panel.theme.spaceLg; y: 60
                width: parent.width - 2 * x; height: parent.height - y - panel.theme.spaceLg
                radius: panel.theme.radiusControl
                color: panel.theme.surfaceAlt
                clip: true
                Label {
                    id: noteTitle
                    theme: panel.theme
                    x: 14; y: 10; width: parent.width - 28
                    text: notesCard.latest ? notesCard.latest.title : ""
                    font.pixelSize: 15; font.weight: Font.DemiBold
                }
                Label {
                    theme: panel.theme
                    x: 14; anchors.top: noteTitle.bottom; anchors.topMargin: 4
                    width: parent.width - 28
                    anchors.bottom: noteFooter.top; anchors.bottomMargin: 4
                    text: notesCard.latest ? notesCard.latest.preview || "Порожня нотатка" : ""
                    wrapMode: Text.Wrap
                    maximumLineCount: Math.max(1, Math.floor(height / 19))
                    color: panel.theme.inkMuted
                    font.pixelSize: 13
                    clip: true
                }
                Label {
                    id: noteFooter
                    theme: panel.theme
                    x: 14; width: parent.width - 28
                    anchors.bottom: parent.bottom; anchors.bottomMargin: 8
                    text: notesCard.latest ? notesCard.latest.updated + " · Усього " + panel.summary.noteCount : ""
                    color: panel.theme.inkSubtle
                    font.pixelSize: 12
                }
                Press { onTapped: panel.noteRequested(notesCard.latest.id) }
            }
            Label {
                theme: panel.theme
                visible: !notesCard.latest
                x: panel.theme.spaceXl; y: 60
                width: parent.width - 2 * x; height: parent.height - y - panel.theme.spaceLg
                verticalAlignment: Text.AlignVCenter; wrapMode: Text.Wrap
                text: panel.summary && panel.summary.notesError ? panel.summary.notesError
                      : "Немає нотаток. Натисніть «Нова», щоб почати запис."
                color: panel.theme.inkMuted
            }
        }
    }
}
