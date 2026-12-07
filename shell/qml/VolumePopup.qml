// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Rectangle {
    id: popup
    required property var theme
    required property string typeface
    property int level: -1
    readonly property real fraction: Math.max(0, Math.min(16, level)) / 16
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
        y: 16
        anchors.horizontalCenter: parent.horizontalCenter
        width: 56; height: 156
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
    SettingText {
        objectName: "volumePercent"
        anchors.left: parent.left; anchors.right: parent.right
        anchors.top: gauge.bottom
        height: 32
        theme: popup.theme; typeface: popup.typeface; metric: theme.typeScale.headline
        horizontalAlignment: Text.AlignHCenter
        text: Math.round(popup.fraction * 100) + "%"
    }
}
