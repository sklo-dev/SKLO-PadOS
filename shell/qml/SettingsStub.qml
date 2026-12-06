// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768; height: 1024
    required property var settings
    required property var theme
    signal closeRequested()
    onVisibleChanged: if (visible) closeButton.forceActiveFocus()
    Component.onCompleted: if (visible) closeButton.forceActiveFocus()
    Rectangle {
        x: 86.4; y: 332.8; width: 595.2; height: 320; radius: 35.2
        color: panel.theme.colorFor("card")
        border.color: panel.theme.colorFor("line"); border.width: 1.6
    }
    Text {
        x: 112; y: 392; width: 544 / scale
        scale: 1.6; transformOrigin: Item.TopLeft
        horizontalAlignment: Text.AlignHCenter
        text: "Налаштування — у розробці"
        font.family: panel.settings.font; property real logicalSize: 33.6; font.pixelSize: Math.round(logicalSize / scale); font.bold: true
        color: panel.theme.colorFor("primary")
    }
    Rectangle {
        id: closeButton
        objectName: "settingsClose"
        x: 248; y: 513.6; width: 272; height: 76.8; radius: 22.4
        color: panel.theme.colorFor("accentSoft")
        border.color: panel.theme.colorFor("accent"); border.width: 1.6
        activeFocusOnTab: true
        Text {
            anchors.centerIn: parent
            text: "Закрити"
            font.family: panel.settings.font; scale: 1.6; property real logicalSize: 27.2; font.pixelSize: Math.round(logicalSize / scale)
            color: panel.theme.colorFor("primary")
        }
        TapHandler { onTapped: panel.closeRequested() }
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter ||
                event.key === Qt.Key_Space || event.key === Qt.Key_Escape) {
                panel.closeRequested(); event.accepted = true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: "Закрити"
    }
}
