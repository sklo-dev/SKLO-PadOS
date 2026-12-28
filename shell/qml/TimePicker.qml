// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: picker
    required property var theme
    required property string caption
    property int value: 0
    property int maximum: 59
    property int buttonHeight: 52
    width: 190
    height: column.height + 24
    radius: theme.radiusPanel
    color: theme.canvas
    border.width: 1
    border.color: theme.border
    Column {
        id: column
        x: 12; y: 12; width: parent.width - 24; spacing: 8
        TnButton {
            width: parent.width; height: picker.buttonHeight; theme: picker.theme
            kind: "alt"; icon: "plus"; accessibleName: "Збільшити: " + picker.caption
            onClicked: picker.value = (picker.value + 1) % (picker.maximum + 1)
        }
        TnText {
            width: parent.width; height: 60; theme: picker.theme; mono: true; size: 46; weight: Font.Bold
            text: String(picker.value).padStart(2, "0")
            horizontalAlignment: Text.AlignHCenter
        }
        TnButton {
            width: parent.width; height: picker.buttonHeight; theme: picker.theme
            kind: "alt"; icon: "minus"; accessibleName: "Зменшити: " + picker.caption
            onClicked: picker.value = (picker.value + picker.maximum) % (picker.maximum + 1)
        }
        TnText {
            width: parent.width; height: 22; theme: picker.theme; color: picker.theme.inkMuted
            text: picker.caption; horizontalAlignment: Text.AlignHCenter
        }
    }
}
