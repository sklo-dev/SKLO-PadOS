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
    Rectangle { objectName: "powerBackdrop"; anchors.fill: parent; color: "#000000" }
    MouseArea { anchors.fill: parent }
    Item {
        anchors.centerIn: parent
        width: 560; height: 492
        SettingText {
            objectName: "powerTitle"
            x: 24; y: 32; width: 512; height: 60
            theme: menu.theme; typeface: menu.typeface
            metric: ({size: 36, line: 44, tracking: theme.typeScale.title1.tracking, weight: 600})
            color: "#FFFFFF"
            horizontalAlignment: Text.AlignHCenter
            text: menu.controller.menuRunning ? "Виконую…" : "Живлення"
        }
        Column {
            x: 24; y: 116; width: 512; spacing: 16
            Repeater {
                model: [{id:"poweroff",label:"Вимкнути",ink:"#B4232D"},
                        {id:"reboot",label:"Перезапустити",ink:"#1754AA"},
                        {id:"cancel",label:"Скасувати",ink:"#111827"}]
                SettingButton {
                    id: button
                    required property var modelData
                    required property int index
                    objectName: "powerMenu-"+modelData.id
                    width: parent.width; height: 94
                    theme: menu.theme; typeface: menu.typeface; label: modelData.label
                    metric: ({size: 32, line: 39, tracking: theme.typeScale.title1.tracking, weight: 600})
                    color: "#FFFFFF"
                    border.width: pressed ? 2 : 1
                    border.color: "#CBD5E1"
                    opacity: 1
                    textColor: modelData.ink
                    enabled: !menu.controller.menuRunning
                    Rectangle {
                        objectName: "powerSelection-"+button.modelData.id
                        anchors.fill: parent; anchors.margins: 6
                        radius: 8; color: "transparent"
                        border.width: 4; border.color: "#111827"
                        visible: menu.controller.menuSelected===button.index
                    }
                    onClicked: menu.controller.menuAction(modelData.id)
                }
            }
        }
        SettingText {
            x: 24; y: 448; width: 512; height: 44
            theme: menu.theme; typeface: menu.typeface; color: "#D1D5DB"
            horizontalAlignment: Text.AlignHCenter; text: menu.controller.menuError
        }
    }
}
