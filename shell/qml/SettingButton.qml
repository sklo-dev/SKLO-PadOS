// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: control
    required property var theme
    required property string typeface
    required property string label
    property string role: "accent"
    property bool filled: false
    property alias metric: caption.metric
    property alias textColor: caption.color
    property alias elide: caption.elide
    readonly property alias pressed: hit.pressed
    signal clicked()
    implicitWidth: Math.max(44,caption.implicitWidth+24)
    height: 44
    radius: 12
    color: filled || pressed ? theme.colorFor("accentSoft") : "transparent"
    opacity: enabled ? 1 : .45
    activeFocusOnTab: enabled
    SettingText {
        id: caption
        anchors.fill: parent
        anchors.leftMargin: 8; anchors.rightMargin: 8
        theme: control.theme; typeface: control.typeface
        role: control.role; text: control.label
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.NoWrap
    }
    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; id: hit; enabled: control.enabled; onTapped: control.clicked() }
    Keys.onPressed: function(event) {
        if (event.key===Qt.Key_Return || event.key===Qt.Key_Enter || event.key===Qt.Key_Space) {
            control.clicked(); event.accepted=true
        }
    }
    Accessible.role: Accessible.Button
    Accessible.name: label
}
