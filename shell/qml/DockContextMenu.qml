// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: popup
    required property var rows
    required property string title
    required property real anchorX
    required property var theme
    required property string typeface
    property bool confirming: false
    signal dismissed()
    signal chosen(string action, string conId)
    readonly property var shownRows: confirming ? [
        {action: "confirm", label: "Так, завершити примусово", enabled: true, conId: ""},
        {action: "cancel", label: "Скасувати", enabled: true, conId: ""}
    ] : rows
    onRowsChanged: if (!rows.some(row => row.action === "force")) confirming = false
    onVisibleChanged: {
        confirming = false
        if (visible) {
            list.contentY = 0
            popup.forceActiveFocus()
        }
    }
    // Consume outside press/release, so it cannot activate the tile below.
    MouseArea { anchors.fill: parent; onClicked: popup.dismissed() }
    Rectangle {
        id: surface
        objectName: "dockMenuSurface"
        width: 438.4
        height: 70.4 + Math.min(704, popup.shownRows.length * 60.8) + 16
        x: Math.max(12.8, Math.min(768 - width - 12.8, popup.anchorX - width / 2))
        y: Math.max(12.8, 884.8 - height)
        radius: 27.2
        color: popup.theme.colorFor("card")
        border.color: popup.theme.colorFor("line")
        border.width: 1.6
        MouseArea { anchors.fill: parent }
        Text {
            x: 19.2; y: 14.4; width: (surface.width - 38.4) / scale; height: 51.2 / scale
            scale: 1.6; transformOrigin: Item.TopLeft
            text: popup.confirming ? "Незбережені дані може бути втрачено" : popup.title
            color: popup.theme.colorFor("primary")
            font.family: popup.typeface; property real logicalSize: 20.8; font.pixelSize: Math.round(logicalSize / scale); font.bold: true
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            textFormat: Text.PlainText
        }
        Flickable {
            id: list
            objectName: "dockMenuList"
            x: 12.8; y: 70.4; width: surface.width - 25.6
            height: Math.min(704, column.height)
            contentWidth: width
            contentHeight: column.height
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            Column {
                id: column
                width: list.width
                Repeater {
                    model: popup.shownRows
                    Rectangle {
                        required property var modelData
                        objectName: "dockMenuRow"
                        readonly property string actionKey: modelData.action
                        width: column.width; height: 60.8; radius: 12.8
                        color: hit.pressed && modelData.enabled ? popup.theme.colorFor("accentSoft") : "transparent"
                        Text {
                            x: 12.8; y: 0
                            width: (parent.width - 25.6) / scale; height: parent.height / scale
                            scale: 1.6; transformOrigin: Item.TopLeft
                            text: modelData.label
                            color: popup.theme.colorFor(modelData.enabled ? "primary" : "muted")
                            opacity: modelData.enabled ? 1 : .65
                            font.family: popup.typeface; property real logicalSize: 20.8; font.pixelSize: Math.round(logicalSize / scale)
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                        }
                        TapHandler {
                            id: hit
                            enabled: modelData.enabled
                            onTapped: {
                                if (modelData.action === "force") popup.confirming = true
                                else if (modelData.action === "cancel") popup.dismissed()
                                else popup.chosen(modelData.action === "confirm" ? "force" : modelData.action,
                                                  modelData.conId)
                            }
                        }
                    }
                }
            }
        }
    }
}
