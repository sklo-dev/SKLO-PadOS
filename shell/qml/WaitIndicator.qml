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
        border.width: 1.6
    }
    Item {
        id: wheel
        anchors.fill: parent
        Repeater {
            model: 8
            Rectangle {
                required property int index
                x: wheel.width / 2 - 1.6
                y: 3.2
                width: 3.2; height: 6.4; radius: 1.6
                transformOrigin: Item.Center
                transform: Rotation {
                    origin.x: 1.6
                    origin.y: wheel.height / 2 - 3.2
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
