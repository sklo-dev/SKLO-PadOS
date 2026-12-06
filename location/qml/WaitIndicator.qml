// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
Item {
    Rectangle { anchors.fill: parent; radius: width/2; color: "#FAFCFC"; border.color: "#CBD6DB" }
    Item {
        id: wheel
        anchors.fill: parent
        Repeater {
            model: 8
            Rectangle {
                required property int index
                x: wheel.width/2-width/2; y: 4
                width: wheel.width/12; height: wheel.height/5; radius: width/2
                color: "#176353"; opacity: .2+index*.11
                transform: Rotation { origin.x: width/2; origin.y: wheel.height/2-4; angle: index*45 }
            }
        }
        RotationAnimation on rotation { from: 0; to: 360; duration: 1000; loops: Animation.Infinite; running: wheel.visible }
    }
}
