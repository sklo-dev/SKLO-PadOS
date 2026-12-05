// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480; height: 640
    required property var settings
    required property var theme
    signal closeRequested()
    onVisibleChanged: if (visible) closeButton.forceActiveFocus()
    Component.onCompleted: if (visible) closeButton.forceActiveFocus()
    Rectangle {
        x: 54; y: 208; width: 372; height: 200; radius: 22
        color: panel.theme.colorFor("card")
        border.color: panel.theme.colorFor("line"); border.width: 1
    }
    Text {
        x: 70; y: 245; width: 340
        horizontalAlignment: Text.AlignHCenter
        text: "Налаштування — у розробці"
        font.family: panel.settings.font; font.pixelSize: 21; font.bold: true
        color: panel.theme.colorFor("primary")
    }
    Rectangle {
        id: closeButton
        objectName: "settingsClose"
        x: 155; y: 321; width: 170; height: 48; radius: 14
        color: panel.theme.colorFor("accentSoft")
        border.color: panel.theme.colorFor("accent"); border.width: 1
        activeFocusOnTab: true
        Text {
            anchors.centerIn: parent
            text: "Закрити"
            font.family: panel.settings.font; font.pixelSize: 17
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
