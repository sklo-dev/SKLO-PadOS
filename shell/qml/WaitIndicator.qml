// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: indicator
    required property var theme
    anchors.fill: parent
    Rectangle {
        anchors.fill: parent
        radius: width / 2
        color: indicator.theme.colorFor("accentSoft")
        border.color: indicator.theme.colorFor("line")
    }
    Item {
        id: wheel
        anchors.fill: parent
        Repeater {
            model: 8
            Rectangle {
                required property int index
                x: wheel.width / 2 - 1
                y: 2
                width: 2; height: 4; radius: 1
                transformOrigin: Item.Center
                transform: Rotation {
                    origin.x: 1
                    origin.y: wheel.height / 2 - 2
                    angle: index * 45
                }
                color: indicator.theme.colorFor("accent")
                opacity: .20 + index * .11
            }
        }
        RotationAnimation on rotation {
            from: 0; to: 360; duration: 1000
            loops: Animation.Infinite
            running: indicator.visible
        }
    }
}
