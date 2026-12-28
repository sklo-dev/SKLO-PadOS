// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: card
    required property var theme
    property bool raised: false
    property real padding: theme.spaceLg
    default property alias content: slot.data
    implicitWidth: slot.childrenRect.width + 2 * padding
    implicitHeight: slot.childrenRect.height + 2 * padding
    radius: theme.radiusPanel
    color: raised ? theme.surfaceRaised : theme.surface
    border.width: 1
    border.color: theme.border
    Item {
        id: slot
        anchors.fill: parent
        anchors.margins: card.padding
    }
}
