// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: card
    required property var theme
    required property string typeface
    required property var controller
    required property var record
    property bool banner: false
    signal activated()
    function activate(ident, revision, key) {
        if (!ident || !controller) return
        controller.activate(ident, revision, key)
        activated()
    }
    readonly property var actions: record && record.actions ? record.actions : []
    width: 672
    readonly property bool localActions: !!record && record.localActions === true
    readonly property bool actionVisible: actions.length > 0 && (!banner || localActions)
    height: actionVisible ? (localActions ? 204 : 196) : 144
    radius: banner ? theme.radiusLarge : theme.radiusPanel
    color: banner ? theme.surface : theme.surfaceAlt
    border.width: 1
    border.color: banner ? theme.borderStrong : theme.border
    clip: true
    objectName: banner ? "notificationBanner" : "notificationCard"

    component Label: Text {
        textFormat: Text.PlainText
        elide: Text.ElideRight
        verticalAlignment: Text.AlignVCenter
        font.family: card.theme.fontFamily
        font.pixelSize: card.theme.fontSecondary
        color: card.theme.inkMuted
    }

    Label {
        x: 16; y: 8; width: parent.width - 144; height: 24
        font.pixelSize: card.theme.fontCaption; font.weight: Font.DemiBold
        text: card.record ? card.record.app || "" : ""
    }
    Label {
        anchors.right: parent.right; anchors.rightMargin: card.banner ? 16 : 64
        y: 8; width: 60; height: 24
        font.pixelSize: card.theme.fontCaption
        text: card.record ? card.record.time || "" : ""
        horizontalAlignment: Text.AlignRight
    }
    Label {
        x: 16; y: 35; width: parent.width - 32; height: 30
        color: card.theme.ink
        font.pixelSize: card.theme.fontBody; font.weight: Font.Bold
        text: card.record ? card.record.summary || "" : ""
        objectName: "notificationSummary"
    }
    Label {
        x: 16; y: 69; width: parent.width - 32; height: 58
        text: card.record ? card.record.body || "" : ""
        wrapMode: Text.Wrap
        maximumLineCount: 2
        verticalAlignment: Text.AlignTop
        objectName: "notificationBody"
    }
    MouseArea {
        id: hit
        anchors.fill: parent
        property int pressedId: 0
        property string revision: ""
        property real startX: 0
        property real startY: 0
        onPressed: function(m) {
            pressedId = card.record ? card.record.id || 0 : 0
            revision = card.record ? card.record.revision || "" : ""
            startX = m.x; startY = m.y
        }
        onReleased: function(m) {
            if (!pressedId || !card.controller) return
            if (card.banner && m.y - startY < -30) {
                if (card.record.calendarNotice===true) card.controller.hideBanner(pressedId, revision)
                else card.controller.dismiss(pressedId, revision)
            }
            else if (m.x >= 0 && m.x < width && m.y >= 0 && m.y < height &&
                     Math.abs(m.x-startX)<20 && Math.abs(m.y-startY)<20)
                card.activate(pressedId, revision, "default")
            pressedId = 0
        }
        onCanceled: pressedId = 0
    }
    Rectangle {
        visible: !card.banner
        x: parent.width-52; y: 2; width: 44; height: 44
        radius: card.theme.radiusControl; color: closeHit.pressed ? card.theme.accentSoft : "transparent"
        UiGlyph { anchors.centerIn: parent; width: 18; name: "close"; ink: card.theme.inkMuted }
        MouseArea {
            id: closeHit
            anchors.fill: parent
            objectName: "notificationDismiss"
            property int pressedId: 0
            property string revision: ""
            onPressed: {
                pressedId = card.record ? card.record.id || 0 : 0
                revision = card.record ? card.record.revision || "" : ""
            }
            onClicked: if (pressedId && card.controller) card.controller.dismiss(pressedId, revision)
        }
        Accessible.role: Accessible.Button
        Accessible.name: "Закрити сповіщення"
    }
    Row {
        x: 16; y: 142; width: parent.width-32; spacing: 8
        visible: card.actionVisible
        Repeater {
            model: card.actionVisible ? card.actions : []
            Rectangle {
                required property var modelData
                width: (card.width-32-8*(card.actions.length-1))/Math.max(1, card.actions.length)
                height: card.localActions ? 52 : 44; radius: card.theme.radiusControl
                color: actionHit.pressed ? card.theme.accentSoft : card.banner ? card.theme.surfaceAlt : card.theme.surface
                border.width: 1; border.color: card.theme.border
                Label {
                    anchors.fill: parent; anchors.margins: 4
                    color: card.theme.accent; font.weight: Font.Bold
                    text: modelData.label
                    horizontalAlignment: Text.AlignHCenter
                }
                MouseArea {
                    id: actionHit
                    anchors.fill: parent
                    objectName: "notificationAction-" + modelData.key
                    property int pressedId: 0
                    property string revision: ""
                    property string key: ""
                    onPressed: {
                        pressedId = card.record ? card.record.id || 0 : 0
                        revision = card.record ? card.record.revision || "" : ""
                        key=modelData.key
                    }
                    onClicked: card.activate(pressedId, revision, key)
                }
                Accessible.role: Accessible.Button
                Accessible.name: modelData.label
            }
        }
    }
}
