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
    property bool format24:true
    signal keyboardRequested(var field, string purpose, string enterLabel, var terminalTarget)
    signal keyboardHideRequested()
    readonly property var dayNames: ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Нд"]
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
        id:alarmPage
        AlarmProgramPage {
            theme:clock.theme;typeface:clock.typeface;controller:clock.controller;format24:clock.format24
            onKeyboardRequested:function(f,p,e,t){clock.keyboardRequested(f,p,e,t)}
            onKeyboardHideRequested:clock.keyboardHideRequested()
        }
    }
}
