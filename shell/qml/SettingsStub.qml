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
        objectName: "settingsCard"
        x: 124; y: 416; width: 520; height: 200; radius: panel.theme.cardRadius
        color: panel.theme.colorFor("card")
        border.color: panel.theme.colorFor("line"); border.width: 1
    }
    Text {
        x: 140; y: 450; width: 488; height: 40
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        text: "Налаштування — у розробці"
        font.family: panel.settings.font
        font.pixelSize: panel.theme.typeScale.title2.size
        font.weight: panel.theme.typeScale.headline.weight
        font.letterSpacing: panel.theme.typeScale.title2.tracking
        lineHeightMode: Text.FixedHeight
        lineHeight: panel.theme.typeScale.title2.line
        textFormat: Text.PlainText
        color: panel.theme.colorFor("primary")
    }
    Rectangle {
        id: closeButton
        objectName: "settingsClose"
        x: 304; y: 528; width: 160; height: 48; radius: 16
        color: panel.theme.colorFor("accentSoft")
        border.color: panel.theme.colorFor("accent"); border.width: 1
        activeFocusOnTab: true
        Text {
            anchors.centerIn: parent
            text: "Закрити"
            font.family: panel.settings.font
            font.pixelSize: panel.theme.typeScale.body.size
            font.weight: panel.theme.typeScale.body.weight
            font.letterSpacing: panel.theme.typeScale.body.tracking
            lineHeightMode: Text.FixedHeight
            lineHeight: panel.theme.typeScale.body.line
            textFormat: Text.PlainText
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
