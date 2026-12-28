// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import "TimeDisplay.js" as TimeDisplay

Item {
    id: clock
    required property string kind
    objectName: clock.kind === "sklo-stopwatch" ? "stopwatchProgram" :
                clock.kind === "sklo-timer" ? "timerProgram" :
                clock.kind === "sklo-alarm" ? "alarmProgram" : ""
    required property var theme
    required property string typeface
    required property var controller
    property bool format24:true
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    function pad(value) { return String(value).padStart(2, "0") }
    function duration(seconds, fraction) {
        const whole = Math.floor(seconds)
        return pad(Math.floor(whole / 3600)) + ":" + pad(Math.floor(whole / 60) % 60) + ":" + pad(whole % 60) +
               (fraction ? "." + Math.floor(seconds * 10) % 10 : "")
    }
    function back() {
        if (clock.kind === "sklo-alarm" && tabPage.item) return tabPage.item.back()
        return false
    }
    Loader {
        id: tabPage
        objectName: "clockTabLoader"
        x: 24; y: 0; width: clock.width - 48
        height: clock.height - 16 - (alert.text ? alert.height + 8 : 0)
        sourceComponent: clock.kind === "sklo-stopwatch" ? stopwatchPage :
                         clock.kind === "sklo-timer" ? timerPage :
                         clock.kind === "sklo-alarm" ? alarmPage : null
    }
    Rectangle {
        x: 24; y: alert.y; width: clock.width - 48; height: alert.height
        visible: !!alert.text; radius: clock.theme.radiusPanel; color: clock.theme.accentSoft
    }
    TnText {
        id: alert
        objectName: "clockAlert"
        x: 40; y: clock.height - height - 16; width: clock.width - 80; height: 56
        theme: clock.theme; color: clock.theme.accent; weight: Font.DemiBold
        text: clock.kind === "sklo-timer" ? clock.controller.timerAlert :
              clock.kind === "sklo-alarm" ? clock.controller.alarmAlert : ""
        wrapMode: Text.Wrap; maximumLineCount: 2
    }
    Component {
        id: stopwatchPage
        Item {
            id: watch
            objectName: "stopwatchPage"
            readonly property var laps: clock.controller.laps
            readonly property real elapsed: clock.controller.elapsed
            // Тривалість кожного кола (найновіше — перше) та найшвидше/найповільніше.
            readonly property var splits: laps.map((total, i) => total - (i + 1 < laps.length ? laps[i + 1] : 0))
            readonly property real fastest: splits.length > 1 ? Math.min(...splits) : -1
            readonly property real slowest: splits.length > 1 ? Math.max(...splits) : -1
            TnText { y: 16; theme: clock.theme; size: 26; weight: Font.Bold; text: "Секундомір" }
            TnText {
                objectName: "stopwatchState"
                y: 52; width: parent.width; theme: clock.theme; color: clock.theme.inkMuted
                text: (clock.controller.stopwatchRunning ? "Йде відлік" : watch.elapsed > 0 ? "Пауза" : "Готовий до запуску") +
                      (watch.laps.length ? " · Кіл: " + watch.laps.length : "")
            }
            Rectangle {
                id: dial
                y: 88; width: parent.width; height: 468
                radius: clock.theme.cardRadius; color: clock.theme.surface
                border.width: 1; border.color: clock.theme.border
                TnRing {
                    anchors.horizontalCenter: parent.horizontalCenter; y: 20
                    width: 340; height: 340; theme: clock.theme; stroke: 8
                    progress: (watch.elapsed % 60) / 60
                    Column {
                        anchors.centerIn: parent; spacing: 8
                        TnText {
                            width: 290; theme: clock.theme; mono: true; size: 46; weight: Font.Bold
                            fontSizeMode: Text.HorizontalFit
                            text: clock.duration(watch.elapsed, true); horizontalAlignment: Text.AlignHCenter
                        }
                        TnText {
                            objectName: "stopwatchSplit"
                            width: 290; theme: clock.theme; mono: true; color: clock.theme.inkMuted
                            horizontalAlignment: Text.AlignHCenter
                            text: watch.laps.length ? "Коло " + (watch.laps.length + 1) + " · " +
                                  clock.duration(Math.max(0, watch.elapsed - watch.laps[0]), true) : "ГГ : ХВ : СС . д"
                        }
                    }
                }
                Row {
                    x: 20; y: 384; spacing: 12
                    TnButton {
                        width: (dial.width - 64) / 3; height: 64; size: 18; theme: clock.theme; kind: "primary"
                        icon: clock.controller.stopwatchRunning ? "pause" : "play"
                        label: clock.controller.stopwatchRunning ? "Пауза" : watch.elapsed > 0 ? "Продовжити" : "Старт"
                        onClicked: clock.controller.stopwatchToggle()
                    }
                    TnButton {
                        width: (dial.width - 64) / 3; height: 64; size: 18; theme: clock.theme; kind: "alt"
                        icon: "flag"; label: "Коло"; enabled: clock.controller.stopwatchRunning
                        onClicked: clock.controller.stopwatchLap()
                    }
                    TnButton {
                        width: (dial.width - 64) / 3; height: 64; size: 18; theme: clock.theme; kind: "alt"
                        icon: "reset"; label: "Скинути"; onClicked: clock.controller.stopwatchReset()
                    }
                }
            }
            ListView {
                id: lapsList
                y: dial.y + dial.height + 16; width: parent.width; height: Math.max(0, parent.height - y)
                clip: true; spacing: 8; model: watch.laps
                delegate: Rectangle {
                    id: lap
                    objectName: "stopwatchLapRow"
                    required property int index
                    required property real modelData
                    readonly property real split: watch.splits[index] === undefined ? 0 : watch.splits[index]
                    readonly property string mark: watch.fastest === watch.slowest ? "" :
                        split === watch.fastest ? "Найшвидше" : split === watch.slowest ? "Найповільніше" : ""
                    width: lapsList.width; height: 56; radius: clock.theme.radiusPanel; color: clock.theme.surface
                    border.width: 1; border.color: clock.theme.border
                    TnText {
                        x: 16; height: parent.height; theme: clock.theme; weight: Font.DemiBold
                        text: "Коло " + (lapsList.count - lap.index)
                    }
                    TnText {
                        x: 120; width: 160; height: parent.height; theme: clock.theme; size: 13
                        color: lap.mark === "Найшвидше" ? clock.theme.accent : clock.theme.warning; text: lap.mark
                    }
                    TnText {
                        anchors.right: total.left; anchors.rightMargin: 24; height: parent.height
                        theme: clock.theme; mono: true; text: "+" + clock.duration(lap.split, true)
                        color: clock.theme.ink
                    }
                    TnText {
                        id: total
                        anchors.right: parent.right; anchors.rightMargin: 16; height: parent.height
                        theme: clock.theme; mono: true; color: clock.theme.inkMuted
                        text: clock.duration(lap.modelData, true)
                    }
                }
            }
        }
    }
    Component {
        id: timerPage
        Item {
            id: timer
            objectName: "timerPage"
            readonly property int chosen: hours.value * 3600 + minutes.value * 60 + seconds.value
            readonly property bool active: clock.controller.remaining > 0
            property string finish: ""
            function refresh() { finish = clock.controller.timerFinish() }
            Component.onCompleted: refresh()
            Connections { target: clock.controller; function onClockChanged() { timer.refresh() } }
            function choose(value) {
                hours.value = Math.floor(value / 3600)
                minutes.value = Math.floor(value / 60) % 60
                seconds.value = value % 60
            }
            TnText { y: 16; theme: clock.theme; size: 26; weight: Font.Bold; text: "Таймер" }
            TnText {
                y: 52; theme: clock.theme; color: clock.theme.inkMuted
                text: !timer.active ? "Вибір тривалості" : clock.controller.timerRunning ? "Йде зворотний відлік" : "Таймер на паузі"
            }
            Rectangle {
                id: body
                y: 88; width: parent.width; height: Math.max(0, parent.height - y - 80)
                radius: clock.theme.cardRadius; color: clock.theme.surface
                border.width: 1; border.color: clock.theme.border
                clip: true
                Item {
                    anchors.fill: parent; anchors.margins: 24; visible: !timer.active
                    TnText {
                        width: parent.width; height: Math.max(90, parent.height - 448)
                        theme: clock.theme; mono: true; size: 76; weight: Font.Bold
                        text: clock.duration(timer.chosen, false); horizontalAlignment: Text.AlignHCenter
                    }
                    Row {
                        id: pickers
                        anchors.bottom: presets.top; anchors.bottomMargin: 20; spacing: 16
                        TimePicker { id: hours; width: (body.width - 80) / 3; theme: clock.theme; caption: "Години"; maximum: 23 }
                        TimePicker { id: minutes; width: (body.width - 80) / 3; theme: clock.theme; caption: "Хвилини"; value: 5 }
                        TimePicker { id: seconds; width: (body.width - 80) / 3; theme: clock.theme; caption: "Секунди" }
                    }
                    Row {
                        id: presets
                        anchors.bottom: startRow.top; anchors.bottomMargin: 20; spacing: 8
                        Repeater {
                            model: [1, 3, 5, 10, 15, 30]
                            TnButton {
                                required property int modelData
                                objectName: "timerPreset"
                                width: (body.width - 88) / 6; height: 60; theme: clock.theme; size: 17
                                label: modelData + " хв"; kind: timer.chosen === modelData * 60 ? "soft" : "alt"
                                onClicked: timer.choose(modelData * 60)
                            }
                        }
                    }
                    Row {
                        id: startRow
                        anchors.bottom: parent.bottom; spacing: 16
                        TnButton {
                            width: (body.width - 64) * .6; height: 64; size: 18; theme: clock.theme; kind: "primary"
                            icon: "play"; label: "Старт"; enabled: timer.chosen > 0
                            onClicked: clock.controller.timerStart(timer.chosen)
                        }
                        TnButton {
                            width: (body.width - 64) * .4; height: 64; size: 18; theme: clock.theme; kind: "alt"
                            label: "Скасувати"; enabled: timer.chosen > 0; onClicked: timer.choose(0)
                        }
                    }
                }
                Item {
                    anchors.fill: parent; anchors.margins: 24; visible: timer.active
                    TnRing {
                        anchors.horizontalCenter: parent.horizontalCenter
                        y: Math.max(0, (parent.height - 88 - height) / 2)
                        width: Math.min(420, parent.height - 88); height: width
                        theme: clock.theme; stroke: 12
                        progress: clock.controller.timerTotal > 0 ? clock.controller.remaining / clock.controller.timerTotal : 0
                        Column {
                            anchors.centerIn: parent; spacing: 12
                            TnText {
                                objectName: "timerRemaining"
                                width: 340; theme: clock.theme; mono: true; size: 64; weight: Font.Bold
                                fontSizeMode: Text.HorizontalFit
                                text: clock.duration(clock.controller.remaining, false); horizontalAlignment: Text.AlignHCenter
                            }
                            TnText {
                                objectName: "timerFinish"
                                width: 340; theme: clock.theme; color: clock.theme.inkMuted; size: 17
                                horizontalAlignment: Text.AlignHCenter
                                text: clock.controller.timerRunning ? "Завершиться о " + TimeDisplay.format(timer.finish, clock.format24) : "Відлік призупинено"
                            }
                            TnText {
                                width: 340; theme: clock.theme; mono: true; color: clock.theme.inkSubtle
                                horizontalAlignment: Text.AlignHCenter
                                text: "Із " + clock.duration(clock.controller.timerTotal, false)
                            }
                        }
                    }
                    Row {
                        anchors.bottom: parent.bottom; spacing: 16
                        TnButton {
                            width: (body.width - 80) * .4; height: 64; size: 18; theme: clock.theme; kind: "primary"
                            icon: clock.controller.timerRunning ? "pause" : "play"
                            label: clock.controller.timerRunning ? "Пауза" : "Продовжити"
                            onClicked: clock.controller.timerToggle()
                        }
                        TnButton {
                            objectName: "timerAddMinute"
                            width: (body.width - 80) * .28; height: 64; size: 18; theme: clock.theme; kind: "soft"
                            icon: "plus"; label: "1 хв"; onClicked: clock.controller.timerAddMinute()
                        }
                        TnButton {
                            width: (body.width - 80) * .32; height: 64; size: 18; theme: clock.theme; kind: "alt"
                            icon: "close"; label: "Скасувати"; onClicked: clock.controller.timerCancel()
                        }
                    }
                }
            }
            TnText {
                y: parent.height - 68; width: parent.width; height: 68
                theme: clock.theme; color: clock.theme.inkMuted; wrapMode: Text.Wrap; maximumLineCount: 2
                text: "Таймер рахує час системного сну. Прострочений сигнал лунає після пробудження."
            }
        }
    }
    Component {
        id:alarmPage
        AlarmProgramPage {
            theme:clock.theme;typeface:clock.typeface;controller:clock.controller;format24:clock.format24
            onKeyboardRequested:function(f,p,e,t){clock.keyboardRequested(f,p,e,t)}
            onKeyboardHideRequested:clock.keyboardHideRequested()
        }
    }
}
