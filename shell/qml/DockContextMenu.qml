// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: popup
    required property var rows
    required property string title
    required property real anchorX
    required property real bottomLimit
    required property var theme
    required property string typeface
    property bool confirming: false
    property bool takeFocus: true
    property var outsideAction: null
    signal dismissed()
    signal chosen(string action, string conId)
    readonly property var shownRows: confirming ? [
        {action: "confirm", label: "Так, завершити примусово", enabled: true, conId: ""},
        {action: "cancel", label: "Скасувати", enabled: true, conId: ""}
    ] : rows
    readonly property string heading: confirming ? "Незбережені дані може бути втрачено" : title
    readonly property real headerHeight: confirming ? 66 : 48
    readonly property real rowHeight: theme.touchTarget
    readonly property real maxListHeight: Math.max(rowHeight, Math.min(704,bottomLimit-theme.screenMargin-headerHeight-12))
    readonly property real preferredWidth: {
        let widest = titleMetrics.advanceWidth(heading)
        for (let i=0; i<shownRows.length; ++i)
            widest=Math.max(widest,bodyMetrics.advanceWidth(shownRows[i].label))
        return Math.max(250,Math.min(320,Math.ceil(widest+40)))
    }
    FontMetrics {
        id: titleMetrics
        font.family: popup.theme.fontFamily
        font.pixelSize: popup.theme.typeScale.headline.size
        font.weight: popup.theme.typeScale.headline.weight
        font.letterSpacing: popup.theme.typeScale.headline.tracking
    }
    FontMetrics {
        id: bodyMetrics
        font.family: popup.theme.fontFamily
        font.pixelSize: popup.theme.typeScale.body.size
        font.weight: popup.theme.typeScale.body.weight
        font.letterSpacing: popup.theme.typeScale.body.tracking
    }
    onRowsChanged: if (!rows.some(row => row.action === "force")) confirming = false
    onVisibleChanged: {
        confirming = false
        if (visible) {
            list.contentY = 0
            if (popup.takeFocus) popup.forceActiveFocus()
        }
    }
    // Consume outside press/release, so it cannot activate the tile below.
    MouseArea {
        anchors.fill: parent
        onClicked: function(m) {
            if (popup.outsideAction) popup.outsideAction(m.x,m.y)
            else popup.dismissed()
        }
    }
    Rectangle {
        id: surface
        objectName: "dockMenuSurface"
        width: popup.preferredWidth
        height: popup.headerHeight + Math.min(popup.maxListHeight, popup.shownRows.length * popup.rowHeight) + 12
        x: Math.max(popup.theme.screenMargin, Math.min(popup.width - width - popup.theme.screenMargin, popup.anchorX - width/2))
        y: Math.max(popup.theme.screenMargin, popup.bottomLimit-height)
        radius: popup.theme.radiusPanel
        color: popup.theme.surface
        border.color: popup.theme.borderStrong
        border.width: 1
        MouseArea { anchors.fill: parent }
        Text {
            objectName: "dockMenuHeading"
            x: 16; y: 6; width: surface.width-32; height: popup.headerHeight-12
            text: popup.heading
            color: popup.theme.ink
            font.family: popup.theme.fontFamily
            font.pixelSize: popup.theme.typeScale.headline.size
            font.weight: popup.theme.typeScale.headline.weight
            font.letterSpacing: popup.theme.typeScale.headline.tracking
            lineHeightMode: Text.FixedHeight
            lineHeight: popup.theme.typeScale.headline.line
            wrapMode: popup.confirming ? Text.WordWrap : Text.NoWrap
            elide: popup.confirming ? Text.ElideNone : Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            textFormat: Text.PlainText
        }
        Flickable {
            id: list
            objectName: "dockMenuList"
            x: 8; y: popup.headerHeight; width: surface.width-16
            height: Math.min(popup.maxListHeight, column.height)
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
                        readonly property bool actionEnabled: modelData.enabled
                        width: column.width; height: popup.rowHeight; radius: popup.theme.radiusControl
                        color: hit.pressed && modelData.enabled ? popup.theme.accentSoft : "transparent"
                        Text {
                            objectName: "dockMenuRowText"
                            anchors.fill: parent
                            anchors.leftMargin: 8; anchors.rightMargin: 8
                            text: modelData.label
                            color: !modelData.enabled ? popup.theme.inkMuted :
                                ["trash", "force", "confirm", "manageDelete"].includes(modelData.action) ?
                                popup.theme.danger : popup.theme.ink
                            opacity: modelData.enabled ? 1 : .65
                            font.family: popup.theme.fontFamily
                            font.pixelSize: popup.theme.typeScale.body.size
                            font.weight: popup.theme.typeScale.body.weight
                            font.letterSpacing: popup.theme.typeScale.body.tracking
                            lineHeightMode: Text.FixedHeight
                            lineHeight: popup.theme.typeScale.body.line
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                        }
                        TapHandler {
                            id: hit
                            enabled: modelData.enabled
                            // Grab the press before a control behind the menu can handle it.
                            gesturePolicy: TapHandler.ReleaseWithinBounds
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
