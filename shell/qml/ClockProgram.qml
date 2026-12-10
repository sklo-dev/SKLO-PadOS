// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: clock
    required property string kind
    objectName: clock.kind === "sklo-stopwatch" ? "stopwatchProgram" :
                clock.kind === "sklo-timer" ? "timerProgram" :
                clock.kind === "sklo-alarm" ? "alarmProgram" : ""
    required property var theme
    required property string typeface
    required property var controller
    readonly property var dayNames: ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]
    function pad(value) { return String(value).padStart(2, "0") }
    function duration(seconds, fraction) {
        const whole = Math.floor(seconds)
        return pad(Math.floor(whole / 3600)) + ":" + pad(Math.floor(whole / 60) % 60) + ":" + pad(whole % 60) +
               (fraction ? "." + Math.floor(seconds * 10) % 10 : "")
    }
    function back() {
        if (clock.kind === "sklo-alarm" && tabPage.item && tabPage.item.menuRow) { tabPage.item.menuRow = null; return true }
        return false
    }
    Loader {
        id: tabPage
        objectName: "clockTabLoader"
        x: 0; y: 0; width: clock.width; height: clock.height - 64
        sourceComponent: clock.kind === "sklo-stopwatch" ? stopwatchPage :
                         clock.kind === "sklo-timer" ? timerPage :
                         clock.kind === "sklo-alarm" ? alarmPage : null
    }
    SettingText {
        objectName: "clockAlert"
        x: 0; y: clock.height - 60; width: clock.width; height: 60
        theme: clock.theme; typeface: clock.typeface; role: "accent"; metric: theme.typeScale.callout
        text: clock.kind === "sklo-timer" ? clock.controller.timerAlert :
              clock.kind === "sklo-alarm" ? clock.controller.alarmAlert : ""
        maximumLineCount: 2; elide: Text.ElideRight
    }
    Component {
        id: stopwatchPage
        Item {
            objectName: "stopwatchPage"
            SettingText {
                x: 0; y: 12; width: parent.width; height: 112
                theme: clock.theme; typeface: clock.typeface
                metric: ({size: 70, line: 84, tracking: 0, weight: 400})
                text: clock.duration(clock.controller.elapsed, true); horizontalAlignment: Text.AlignHCenter
            }
            Row {
                x: 0; y: 138; spacing: 12
                SettingButton {
                    width: 232; height: 64; theme: clock.theme; typeface: clock.typeface; filled: true
                    label: clock.controller.stopwatchRunning ? "Пауза" : "Старт"
                    onClicked: clock.controller.stopwatchToggle()
                }
                SettingButton {
                    width: 232; height: 64; theme: clock.theme; typeface: clock.typeface; filled: true
                    label: "Коло"; enabled: clock.controller.stopwatchRunning
                    onClicked: clock.controller.stopwatchLap()
                }
                SettingButton {
                    width: 232; height: 64; theme: clock.theme; typeface: clock.typeface
                    label: "Скинути"; onClicked: clock.controller.stopwatchReset()
                }
            }
            ListView {
                id: lapsList
                x: 0; y: 222; width: parent.width; height: parent.height - y
                clip: true; spacing: 6; model: clock.controller.laps
                delegate: Rectangle {
                    required property int index
                    required property real modelData
                    width: lapsList.width; height: 52; radius: 12; color: clock.theme.colorFor("card")
                    SettingText {
                        anchors.fill: parent; anchors.margins: 12; theme: clock.theme; typeface: clock.typeface
                        text: "Коло " + (lapsList.count - index) + "   ·   " + clock.duration(modelData, true)
                    }
                }
            }
        }
    }
    Component {
        id: timerPage
        Item {
            objectName: "timerPage"
            readonly property int chosen: hours.value * 3600 + minutes.value * 60 + seconds.value
            SettingText {
                x: 0; y: 0; width: parent.width; height: 106
                theme: clock.theme; typeface: clock.typeface; metric: ({size: 72, line: 86, tracking: 0, weight: 400})
                text: clock.duration(clock.controller.remaining || parent.chosen, false)
                horizontalAlignment: Text.AlignHCenter
            }
            Row {
                x: 57; y: 116; spacing: 18; enabled: clock.controller.remaining === 0
                TimePicker { id: hours; theme: clock.theme; typeface: clock.typeface; caption: "Години"; maximum: 23 }
                TimePicker { id: minutes; theme: clock.theme; typeface: clock.typeface; caption: "Хвилини"; value: 5 }
                TimePicker { id: seconds; theme: clock.theme; typeface: clock.typeface; caption: "Секунди" }
            }
            Row {
                id: timerButtons
                x: 0; y: 328; spacing: 12
                SettingButton {
                    width: 354; height: 64; theme: clock.theme; typeface: clock.typeface; filled: true
                    label: clock.controller.remaining === 0 ? "Старт" : clock.controller.timerRunning ? "Пауза" : "Продовжити"
                    enabled: clock.controller.remaining > 0 || hours.value + minutes.value + seconds.value > 0
                    onClicked: {
                        if (clock.controller.remaining > 0) clock.controller.timerToggle()
                        else clock.controller.timerStart(hours.value * 3600 + minutes.value * 60 + seconds.value)
                    }
                }
                SettingButton {
                    width: 354; height: 64; theme: clock.theme; typeface: clock.typeface
                    label: "Скасувати"; enabled: clock.controller.remaining > 0
                    onClicked: clock.controller.timerCancel()
                }
            }
            SettingText {
                x: 12; y: 410; width: parent.width - 24; height: 76
                theme: clock.theme; typeface: clock.typeface; role: "muted"
                text: "Таймер рахує час системного сну. Прострочений сигнал лунає після пробудження."
            }
        }
    }
    Component {
        id: alarmPage
        Item {
            id: alarmsPage
            objectName: "alarmPage"
            enabled: !clock.controller.alarmSaving
            property string editing: ""
            property var menuRow: null
            property point menuPoint: Qt.point(0, 0)
            property var days: [0,1,2,3,4,5,6]
            function edit(row) {
                editing = row.id; alarmHour.value = row.hour; alarmMinute.value = row.minute; days = row.days.slice()
            }
            function reset() {
                editing = ""; alarmHour.value = 7; alarmMinute.value = 0; days = [0,1,2,3,4,5,6]
            }
            Connections {
                target: clock.controller
                function onAlarmSavingChanged() { if (clock.controller.alarmSaving) alarmsPage.menuRow = null }
                function onAlarmFormSaved() { alarmsPage.reset() }
                function onAlarmsChanged() {
                    if (alarmsPage.editing && !clock.controller.alarms.some(row => row.id === alarmsPage.editing))
                        alarmsPage.reset()
                }
            }
            SettingText {
                x: 0; y: 0; width: parent.width; height: 56
                theme: clock.theme; typeface: clock.typeface; role: "muted"; metric: theme.typeScale.callout
                text: clock.controller.wakeAvailable ? "Пробудження зі сну підтримується." :
                      (clock.controller.wakeError || "Пробудження зі сну ще не підтверджено. Спрацювання під час неспання.")
            }
            SettingButton {
                x: 0; y: 64; width: 310; height: 48; theme: clock.theme; typeface: clock.typeface
                label: "+ Новий будильник"; filled: true; onClicked: alarmsPage.reset()
            }
            ListView {
                id: alarmList
                x: 0; y: 124; width: 310; height: parent.height - y; clip: true; spacing: 6
                model: clock.controller.alarms
                delegate: Rectangle {
                    id: alarmRow
                    objectName: "alarmRow"
                    required property var modelData
                    width: alarmList.width; height: 92; radius: 12
                    color: alarmsPage.editing === modelData.id ? clock.theme.colorFor("accentSoft") : clock.theme.colorFor("card")
                    Item {
                        x: 0; y: 0; width: 198; height: parent.height
                        SettingText {
                            x: 10; y: 5; width: parent.width - 20; height: 42
                            theme: clock.theme; typeface: clock.typeface; metric: theme.typeScale.title1
                            text: clock.pad(alarmRow.modelData.hour) + ":" + clock.pad(alarmRow.modelData.minute)
                        }
                        SettingText {
                            x: 10; y: 48; width: parent.width - 20; height: 38
                            theme: clock.theme; typeface: clock.typeface; role: "muted"; metric: theme.typeScale.footnote
                            text: alarmRow.modelData.days.map(d => clock.dayNames[d]).join(" ")
                        }
                        TapHandler {
                            gesturePolicy: TapHandler.DragThreshold; longPressThreshold: 0.5
                            property bool held: false
                            onPressedChanged: if (pressed) held = false
                            onLongPressed: {
                                held = true
                                alarmsPage.menuPoint = alarmRow.mapToItem(alarmsPage, alarmRow.width/2, alarmRow.height/2)
                                alarmsPage.menuRow = alarmRow.modelData
                            }
                            onTapped: if (!held) alarmsPage.edit(alarmRow.modelData)
                        }
                    }
                    SettingButton {
                        x: 202; y: 24; width: 100; theme: clock.theme; typeface: clock.typeface
                        label: alarmRow.modelData.enabled ? "Увімк." : "Вимк."
                        filled: alarmRow.modelData.enabled; onClicked: clock.controller.alarmToggle(alarmRow.modelData.id)
                    }
                }
            }
            Loader {
                anchors.fill: parent; z: 2
                active: !!alarmsPage.menuRow && !clock.controller.alarmSaving
                sourceComponent: DockContextMenu {
                    objectName: "alarmContextMenu"
                    theme: clock.theme; typeface: clock.typeface
                    title: alarmsPage.menuRow ? clock.pad(alarmsPage.menuRow.hour) + ":" + clock.pad(alarmsPage.menuRow.minute) : ""
                    anchorX: alarmsPage.menuPoint.x
                    bottomLimit: Math.min(height - 8, Math.max(210, alarmsPage.menuPoint.y + 180))
                    rows: [
                        {action:"edit",label:"Редагувати",enabled:true,conId:""},
                        {action:"trash",label:"Видалити",enabled:true,conId:""}
                    ]
                    onDismissed: alarmsPage.menuRow = null
                    onChosen: function(action, conId) {
                        const ident = alarmsPage.menuRow.id
                        alarmsPage.menuRow = null
                        const row = clock.controller.alarms.find(r => r.id === ident)
                        if (!row) return
                        if (action === "edit") alarmsPage.edit(row)
                        else if (action === "trash") clock.controller.alarmDelete(ident)
                    }
                }
            }
            Rectangle {
                x: 324; y: 64; width: 396; height: parent.height - y
                color: clock.theme.colorFor("card"); radius: clock.theme.cardRadius
                Column {
                    anchors.fill: parent; anchors.margins: 12; spacing: 12
                    SettingText {
                        width: parent.width; height: 44; theme: clock.theme; typeface: clock.typeface
                        metric: theme.typeScale.title2; text: alarmsPage.editing ? "Змінити будильник" : "Новий будильник"
                    }
                    Row {
                        spacing: 8
                        TimePicker { id: alarmHour; width: 182; theme: clock.theme; typeface: clock.typeface; caption: "Години"; maximum: 23; value: 7 }
                        TimePicker { id: alarmMinute; width: 182; theme: clock.theme; typeface: clock.typeface; caption: "Хвилини" }
                    }
                    Row {
                        spacing: 4
                        Repeater {
                            model: clock.dayNames
                            SettingButton {
                                required property int index
                                required property string modelData
                                width: 49; height: 48; theme: clock.theme; typeface: clock.typeface
                                label: modelData; filled: alarmsPage.days.includes(index)
                                role: filled ? "accent" : "muted"; metric: theme.typeScale.footnote
                                onClicked: {
                                    let next = alarmsPage.days.slice()
                                    if (next.includes(index)) next = next.filter(d => d !== index)
                                    else next.push(index)
                                    alarmsPage.days = next.sort((a,b) => a-b)
                                }
                            }
                        }
                    }
                    SettingButton {
                        width: parent.width; height: 48; theme: clock.theme; typeface: clock.typeface
                        label: "Зберегти"; filled: true; enabled: alarmsPage.days.length > 0 && clock.controller.alarmsAvailable
                        onClicked: clock.controller.alarmSave(alarmsPage.editing, alarmHour.value, alarmMinute.value, alarmsPage.days)
                    }
                    SettingButton {
                        width: parent.width; height: 48; theme: clock.theme; typeface: clock.typeface
                        label: "Видалити"; role: "criticalFill"; visible: !!alarmsPage.editing
                        onClicked: clock.controller.alarmDelete(alarmsPage.editing)
                    }
                    SettingText {
                        width: parent.width; height: 66; theme: clock.theme; typeface: clock.typeface
                        text: "Часовий пояс або сховище будильників недоступні"; role: "criticalFill"
                        visible: !clock.controller.alarmsAvailable
                    }
                }
            }
        }
    }
}
