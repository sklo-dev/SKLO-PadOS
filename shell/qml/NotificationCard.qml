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
    radius: 20
    color: theme.colorFor("card")
    border.width: 1
    border.color: theme.colorFor("line")
    clip: true
    objectName: banner ? "notificationBanner" : "notificationCard"

    SettingText {
        x: 16; y: 8; width: parent.width - 144; height: 24
        theme: card.theme; typeface: card.typeface
        metric: theme.typeScale.footnote; role: "muted"
        textFormat: Text.PlainText
        text: card.record ? card.record.app || "" : ""
        wrapMode: Text.NoWrap; elide: Text.ElideRight
    }
    SettingText {
        anchors.right: parent.right; anchors.rightMargin: card.banner ? 16 : 64
        y: 8; width: 60; height: 24
        theme: card.theme; typeface: card.typeface
        metric: theme.typeScale.footnote; role: "muted"
        textFormat: Text.PlainText
        text: card.record ? card.record.time || "" : ""
        horizontalAlignment: Text.AlignRight
    }
    SettingText {
        x: 16; y: 35; width: parent.width - 32; height: 30
        theme: card.theme; typeface: card.typeface
        metric: theme.typeScale.headline
        textFormat: Text.PlainText
        text: card.record ? card.record.summary || "" : ""
        wrapMode: Text.NoWrap; elide: Text.ElideRight
        objectName: "notificationSummary"
    }
    SettingText {
        x: 16; y: 69; width: parent.width - 32; height: 58
        theme: card.theme; typeface: card.typeface
        textFormat: Text.PlainText
        text: card.record ? card.record.body || "" : ""
        wrapMode: Text.Wrap
        maximumLineCount: 2; elide: Text.ElideRight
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
        radius: 12; color: closeHit.pressed ? card.theme.colorFor("accentSoft") : "transparent"
        SettingText {
            anchors.fill: parent
            theme: card.theme; typeface: card.typeface
            text: "×"; metric: theme.typeScale.title2
            horizontalAlignment: Text.AlignHCenter
        }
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
                width: (640-8*(card.actions.length-1))/Math.max(1, card.actions.length)
                height: card.localActions ? 52 : 44; radius: 12
                color: actionHit.pressed ? card.theme.colorFor("accentSoft") : card.theme.colorFor("backdrop")
                SettingText {
                    anchors.fill: parent; anchors.margins: 4
                    theme: card.theme; typeface: card.typeface; role: "accent"
                    textFormat: Text.PlainText
                    text: modelData.label
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.NoWrap; elide: Text.ElideRight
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
