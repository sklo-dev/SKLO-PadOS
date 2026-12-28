// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// «Екран і тема»: яскравість, тема, годинник на Домівці, гасіння екрана.
Flickable {
    id: page
    objectName: "displaySettings"
    required property var theme
    property var controller: null
    property bool busy: false
    readonly property int brightness: controller && controller.brightness !== undefined ? controller.brightness : -1
    readonly property var values: controller ? controller.data : ({})
    readonly property var prefs: values.timePrefs || ({format24:true,style:"large"})
    readonly property var idle: values.idle || ({})
    readonly property var sun: values.sun || ({})
    readonly property string sunText: !sun.source ? "Авто — денна чи нічна за датчиком освітлення: часовий пояс не визначено."
        : !sun.rise && !sun.set ? "Авто — за сонцем; сьогодні воно не сходить або не заходить."
        : "Авто — за сонцем: схід " + (sun.rise || "—") + ", захід " + (sun.set || "—") +
          (sun.source === "zone" ? " (за містом часового поясу)." : ".")
    readonly property bool locked: busy || !controller
    contentWidth: width; contentHeight: body.height+8
    clip: true; boundsBehavior: Flickable.StopAtBounds

    function duration(seconds) {
        return seconds % 60 === 0 ? (seconds/60)+" хв" : seconds+" с"
    }

    component Choice: Row {
        id: choice
        property var options: []
        property var current
        property bool usable: true
        property string prefix: ""
        signal chosen(var value)
        width: parent ? parent.width : 0
        spacing: 8
        Repeater {
            model: choice.options
            TnButton {
                required property var modelData
                objectName: choice.prefix+modelData.id
                width: (choice.width-8*(choice.options.length-1))/choice.options.length; height: 52
                theme: page.theme; size: 16
                kind: choice.current===modelData.id ? "primary" : "alt"
                label: modelData.label
                enabled: choice.usable
                onClicked: choice.chosen(modelData.id)
                Accessible.role: Accessible.RadioButton
                Accessible.checked: choice.current===modelData.id
            }
        }
    }

    Column {
        id: body
        width: page.width
        spacing: 16
        SettingsCard {
            objectName: "displayBrightness"
            theme: page.theme; title: "Яскравість"
            note: !page.controller ? "" : page.controller.brightnessError ? page.controller.brightnessError
                : page.controller.brightnessAuto ? "Працює автояскравість: рівень може змінитися за освітленням." : ""
            TnText {
                width: parent.width; height: 24
                theme: page.theme; size: 17; weight: Font.DemiBold
                text: page.brightness < 0 ? "Яскравість недоступна (або екран згашено)"
                    : "Яскравість · " + light.shown + " %"
            }
            Item {
                id: light
                objectName: "settingsBrightness"
                readonly property int minimum: 5
                property int preview: minimum
                readonly property int shown: drag.pressed ? preview : page.brightness
                visible: page.brightness >= 0
                width: parent.width; height: 48
                activeFocusOnTab: visible
                function set(value) { if (page.controller) page.controller.setBrightness(Math.max(minimum,Math.min(100,value))) }
                Rectangle {
                    x: 14; y: 20; width: parent.width-28; height: 8; radius: 4
                    color: page.theme.surfaceAlt
                    Rectangle { width: thumb.x; height: parent.height; radius: 4; color: page.theme.accent }
                }
                Rectangle {
                    id: thumb
                    x: Math.max(0,light.shown-light.minimum)/(100-light.minimum)*(parent.width-width); y: 10
                    width: 28; height: 28; radius: 14
                    color: page.theme.ink
                    border.width: 1; border.color: page.theme.borderStrong
                }
                MouseArea {
                    id: drag
                    anchors.fill: parent
                    preventStealing: true
                    function apply(x) {
                        const part = Math.max(0,Math.min(1,(x-14)/(width-28)))
                        light.preview = Math.round(light.minimum+part*(100-light.minimum))
                        light.set(light.preview)
                    }
                    onPressed: function(m) { apply(m.x) }
                    onPositionChanged: function(m) { if (pressed) apply(m.x) }
                }
                Keys.onPressed: function(e) {
                    if (e.key===Qt.Key_Left || e.key===Qt.Key_Right) {
                        set(page.brightness+(e.key===Qt.Key_Right?5:-5)); e.accepted=true
                    }
                }
                Accessible.role: Accessible.Slider
                Accessible.name: "Яскравість"
            }
        }
        SettingsCard {
            objectName: "displayTone"
            theme: page.theme; title: "Тема"
            note: page.values.toneError ? page.values.toneError
                : !page.values.toneAvailable ? "Тему задано під час запуску; змінити її тут не можна."
                : page.sunText
            Choice {
                prefix: "toneMode-"
                options: [{id:"auto",label:"Авто"},{id:"day",label:"Денна"},{id:"night",label:"Нічна"}]
                current: page.values.toneMode || "auto"
                usable: !page.locked && !!page.values.toneAvailable
                onChosen: function(value) { page.controller.setToneMode(value) }
            }
        }
        SettingsCard {
            objectName: "displayClock"
            theme: page.theme; title: "Годинник на Домівці"
            Choice {
                prefix: "clockStyle-"
                options: [{id:"large",label:"Великий"},{id:"compact",label:"Маленький"}]
                current: page.prefs.style
                usable: !page.locked
                onChosen: function(value) { page.controller.setTimeDisplay(page.prefs.format24,value) }
            }
        }
        SettingsCard {
            objectName: "displayIdle"
            theme: page.theme; title: "Вимкнення екрана"
            note: "Лише перегляд: змінити цей час з оболонки поки не можна."
            TnText {
                objectName: "displayIdleText"
                width: parent.width; wrapMode: Text.Wrap
                theme: page.theme; size: 17; weight: Font.DemiBold
                text: page.idle.off === undefined ? "Невідомо"
                    : page.idle.off === 0 ? "Екран не гасне без дотиків"
                    : "Екран гасне через " + page.duration(page.idle.off) + " без дотиків"
            }
            TnText {
                visible: page.idle.off > 0
                width: parent.width; wrapMode: Text.Wrap
                theme: page.theme; size: 14; color: page.theme.inkMuted
                text: visible ? "Без зарядки планшет засинає ще через " + page.duration(page.idle.sleep) + "." : ""
            }
        }
    }
}
