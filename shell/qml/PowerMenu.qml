// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

FocusScope {
    id: menu
    objectName: "powerMenu"
    width: 768; height: 1024
    required property var theme
    required property string typeface
    required property var controller
    Keys.onPressed: function(e) {
        if (e.key===Qt.Key_Back || e.key===Qt.Key_Escape) { controller.closeMenu();e.accepted=true }
    }
    Rectangle { anchors.fill: parent; color: "#E0000000" }
    MouseArea { anchors.fill: parent }
    Rectangle {
        x: 104; y: 266; width: 560; height: 492; radius: 26
        color: menu.theme.colorFor("backdrop")
        SettingText {
            x: 24; y: 32; width: 512; height: 60
            theme: menu.theme; typeface: menu.typeface; metric: theme.typeScale.largeTitle
            horizontalAlignment: Text.AlignHCenter
            text: menu.controller.menuRunning ? "Вимикаю…" : "Живлення"
        }
        Column {
            x: 24; y: 116; width: 512; spacing: 16
            Repeater {
                model: [{id:"poweroff",label:"Вимкнути"},{id:"reboot",label:"Перезапустити"},{id:"cancel",label:"Скасувати"}]
                SettingButton {
                    required property var modelData
                    required property int index
                    objectName: "powerMenu-"+modelData.id
                    width: parent.width; height: 82
                    theme: menu.theme; typeface: menu.typeface; label: modelData.label
                    filled: menu.controller.menuSelected===index
                    role: index===0 ? "criticalFill" : "primary"
                    enabled: !menu.controller.menuRunning
                    border.width: filled ? 2 : 1
                    border.color: filled ? theme.colorFor("accent") : theme.colorFor("line")
                    onClicked: menu.controller.menuAction(modelData.id)
                }
            }
        }
        SettingText {
            x: 24; y: 420; width: 512; height: 52
            theme: menu.theme; typeface: menu.typeface; role: "muted"
            horizontalAlignment: Text.AlignHCenter; text: menu.controller.menuError
        }
    }
    Component.onCompleted: forceActiveFocus()
}
