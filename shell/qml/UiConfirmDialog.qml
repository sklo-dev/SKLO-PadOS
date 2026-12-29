// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Власник керує visible і закриває діалог у відповідь на accepted/rejected.
Item {
    id: dialog
    required property var theme
    property string title: ""
    property string message: ""
    property string acceptText: "Підтвердити"
    property string rejectText: "Скасувати"
    property bool destructive: false
    property bool dismissOnScrim: true
    signal accepted()
    signal rejected()
    anchors.fill: parent
    z: 100
    function takeFocus() { if (visible) forceActiveFocus() }
    Component.onCompleted: takeFocus()
    onVisibleChanged: takeFocus()
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Escape || event.key === Qt.Key_Back) {
            dialog.rejected()
            event.accepted = true
        }
    }
    Rectangle {
        anchors.fill: parent
        color: dialog.theme.scrim
    }
    MouseArea {
        objectName: "uiDialogScrim"
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
        preventStealing: true
        onClicked: if (dialog.dismissOnScrim) dialog.rejected()
        onWheel: function(wheel) { wheel.accepted = true }
    }
    Rectangle {
        objectName: "uiDialogCard"
        anchors.centerIn: parent
        width: Math.min(500, dialog.width - 2 * dialog.theme.spaceXxl)
        height: column.height + 2 * dialog.theme.spaceXxl
        radius: dialog.theme.radiusDialog
        color: dialog.theme.surface
        border.width: 1
        border.color: dialog.theme.borderStrong
        MouseArea { anchors.fill: parent }
        Column {
            id: column
            x: dialog.theme.spaceXxl
            y: dialog.theme.spaceXxl
            width: parent.width - 2 * x
            spacing: dialog.theme.spaceMd
            Text {
                width: parent.width
                text: dialog.title
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
                color: dialog.theme.ink
                font.family: dialog.theme.fontFamily
                font.pixelSize: dialog.theme.fontTitle
                font.weight: Font.Bold
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: dialog.message
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 12
                elide: Text.ElideRight
                color: dialog.theme.inkMuted
                font.family: dialog.theme.fontFamily
                font.pixelSize: dialog.theme.fontBody
            }
            Row {
                spacing: dialog.theme.spaceMd
                topPadding: dialog.theme.spaceSm
                UiButton {
                    objectName: "uiDialogReject"
                    theme: dialog.theme
                    variant: "secondary"
                    text: dialog.rejectText
                    width: (column.width - dialog.theme.spaceMd) / 2
                    height: dialog.theme.controlHeightLarge
                    onClicked: dialog.rejected()
                }
                UiButton {
                    objectName: "uiDialogAccept"
                    theme: dialog.theme
                    variant: dialog.destructive ? "danger" : "primary"
                    text: dialog.acceptText
                    width: (column.width - dialog.theme.spaceMd) / 2
                    height: dialog.theme.controlHeightLarge
                    onClicked: dialog.accepted()
                }
            }
        }
    }
}
