// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Затемнення з карткою підтвердження; власник керує показом.
Item {
    id: dialog
    required property var theme
    property string message: ""
    property string acceptText: "Видалити"
    property bool destructive: true
    property bool busy: false
    signal accepted()
    signal rejected()
    Rectangle { anchors.fill: parent; color: dialog.theme.scrim }
    MouseArea { anchors.fill: parent; acceptedButtons: Qt.AllButtons }
    Rectangle {
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 500); height: column.height + 48
        radius: dialog.theme.radiusDialog
        color: dialog.theme.surface
        border.width: 1; border.color: dialog.theme.borderStrong
        Column {
            id: column
            x: 24; y: 24; width: parent.width - 48; spacing: 20
            TnText {
                width: parent.width; theme: dialog.theme; size: 19; weight: Font.Bold
                text: dialog.message; wrapMode: Text.Wrap; maximumLineCount: 5
                horizontalAlignment: Text.AlignHCenter
            }
            Row {
                width: parent.width; spacing: 12
                TnButton {
                    width: (column.width - 12) / 2; height: 52; theme: dialog.theme
                    kind: "alt"; label: "Скасувати"; enabled: !dialog.busy
                    onClicked: dialog.rejected()
                }
                TnButton {
                    width: (column.width - 12) / 2; height: 52; theme: dialog.theme
                    kind: dialog.destructive ? "danger" : "primary"; label: dialog.acceptText
                    enabled: !dialog.busy
                    onClicked: dialog.accepted()
                }
            }
        }
    }
}
