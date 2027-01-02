// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
Rectangle {
    id: button
    required property string label
    required property real size
    property bool accent: false
    signal clicked()
    radius: height*.3
    color: accent ? "#176353" : "#E4EFED"
    opacity: enabled ? (hit.pressed ? .75 : 1) : .45
    border.color: accent ? "#176353" : "#CBD6DB"
    Text { anchors.centerIn: parent; text: button.label; font.family: "Liberation Sans"; font.pixelSize: button.size; font.bold: true; color: button.accent ? "#FAFCFC" : "#14213A" }
    TapHandler { id: hit; enabled: button.enabled; onTapped: button.clicked() }
    Accessible.role: Accessible.Button
    Accessible.name: label
}
