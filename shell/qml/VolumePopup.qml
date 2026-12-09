// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Rectangle {
    id: popup
    required property var theme
    required property string typeface
    required property real renderScale
    property int level: -1
    property bool muted: false
    readonly property real fraction: muted ? 0 : Math.max(0, Math.min(16, level)) / 16
    visible: level >= 0
    radius: 20
    color: theme.colorFor("card")
    border.width: 1
    border.color: theme.colorFor("line")

    component Cone: Shape {
        id: cone
        required property color ink
        ShapePath {
            strokeWidth: -1
            fillColor: cone.ink
            startX: 0; startY: 0
            PathLine { x: cone.width; y: 0 }
            PathLine { x: cone.width / 2; y: cone.height }
            PathLine { x: 0; y: 0 }
        }
    }

    Item {
        id: gauge
        objectName: "volumeGauge"
        anchors.centerIn: parent
        anchors.verticalCenterOffset: 10
        width: 44; height: 188
        visible: popup.fraction > 0 || fill.scale > 0
        Cone { anchors.fill: parent; ink: popup.theme.colorFor("line") }
        Cone {
            id: fill
            objectName: "volumeFill"
            anchors.fill: parent
            ink: popup.theme.colorFor("accent")
            // The part below a horizontal level is a similar triangle.
            transformOrigin: Item.Bottom
            scale: popup.fraction
            visible: scale > 0
            Behavior on scale {
                NumberAnimation { duration: 120; easing.type: Easing.OutQuad }
            }
        }
    }
    Item {
        objectName: "volumeMuted"
        anchors.centerIn: parent
        anchors.verticalCenterOffset: -34
        width: gauge.width
        height: width * 23 / 25
        visible: (popup.muted || popup.level === 0) && !gauge.visible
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
        y: 4; width: 22
        visible: popup.level > 0 && !popup.muted
        level: popup.level; muted: popup.muted
        theme: popup.theme; renderScale: popup.renderScale
    }
    SettingText {
        objectName: "volumePercent"
        z: 1
        anchors.left: parent.left; anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        height: 32
        theme: popup.theme; typeface: popup.typeface; metric: theme.typeScale.headline
        horizontalAlignment: Text.AlignHCenter
        style: Text.Outline
        styleColor: theme.colorFor("backdrop")
        text: popup.level >= 0 ? Math.round(popup.fraction * 100) + " %" : ""
    }
}
