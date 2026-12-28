// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// model: масив рядків або об'єктів з полем label; останній — поточний рівень.
Flow {
    id: crumbs
    required property var theme
    property var model: []
    signal activated(int index)
    width: parent ? parent.width : 720
    spacing: theme.spaceXs
    Repeater {
        id: levels
        model: crumbs.model
        Row {
            id: level
            required property int index
            required property var modelData
            readonly property bool current: index === levels.count - 1
            spacing: crumbs.theme.spaceXs
            Text {
                id: separator
                visible: level.index > 0
                height: crumbs.theme.touchTarget
                verticalAlignment: Text.AlignVCenter
                text: "›"
                color: crumbs.theme.inkSubtle
                font.family: crumbs.theme.fontFamily
                font.pixelSize: crumbs.theme.fontBody
            }
            Item {
                id: crumb
                objectName: "uiCrumb" + level.index
                width: Math.max(crumbs.theme.touchTarget, Math.min(label.implicitWidth,
                    crumbs.width - crumbs.theme.touchTarget))
                height: crumbs.theme.touchTarget
                activeFocusOnTab: !level.current
                Text {
                    id: label
                    anchors.fill: parent
                    text: typeof level.modelData === "string" ? level.modelData : level.modelData.label
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: level.current ? crumbs.theme.inkMuted : crumbs.theme.accent
                    font.family: crumbs.theme.fontFamily
                    font.pixelSize: crumbs.theme.fontSecondary
                    font.weight: level.current ? Font.Medium : Font.DemiBold
                    font.underline: crumb.activeFocus
                }
                TapHandler {
                    enabled: !level.current
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    onTapped: crumbs.activated(level.index)
                }
                Keys.onPressed: function(event) {
                    if (!level.current && (event.key === Qt.Key_Return
                            || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)) {
                        crumbs.activated(level.index)
                        event.accepted = true
                    }
                }
                Accessible.role: level.current ? Accessible.StaticText : Accessible.Button
                Accessible.name: label.text
            }
        }
    }
}
