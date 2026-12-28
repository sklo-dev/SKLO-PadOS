// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: popup
    required property var theme
    required property string typeface
    required property real renderScale
    property int level: -1
    property bool muted: false
    readonly property real fraction: muted ? 0 : Math.max(0, Math.min(16, level)) / 16
    visible: level >= 0
    radius: 24
    color: theme.surface
    border.width: 1
    border.color: theme.borderStrong

    Item {
        objectName: "volumeMuted"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 14; width: 24; height: width * 23 / 25
        visible: popup.muted || popup.level === 0
        SoundGlyph {
            anchors.fill: parent
            level: popup.level; muted: true
            theme: popup.theme
            renderScale: popup.renderScale
        }
    }
    SoundGlyph {
        objectName: "volumeSoundGlyph"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 14; width: 24
        visible: popup.level > 0 && !popup.muted
        level: popup.level; muted: popup.muted
        theme: popup.theme; renderScale: popup.renderScale
    }
    Rectangle {
        id: gauge
        objectName: "volumeGauge"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 46; width: 24; height: 158; radius: 12
        color: popup.theme.surfaceAlt
        Rectangle {
            id: fill
            objectName: "volumeFill"
            width: parent.width; radius: 12
            height: parent.height * popup.fraction
            anchors.bottom: parent.bottom
            color: popup.theme.accent
            visible: height > 0
            Behavior on height {
                NumberAnimation { duration: 120; easing.type: Easing.OutQuad }
            }
        }
    }
    Text {
        objectName: "volumePercent"
        x: 0; y: 208; width: parent.width; height: 16
        horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        color: popup.theme.ink
        font.family: popup.theme.fontFamily; font.pixelSize: popup.theme.fontCaption; font.weight: Font.Bold
        text: popup.level >= 0 ? Math.round(popup.fraction * 100) + " %" : ""
    }
}
