// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: toggle
    required property var theme
    required property bool checked
    signal toggled()
    implicitWidth: 72; implicitHeight: 48
    activeFocusOnTab: enabled
    Accessible.role: Accessible.CheckBox
    Accessible.name: "Будильник"
    Accessible.checkable: true
    Accessible.checked: checked
    Accessible.onPressAction: if (enabled) toggled()
    Rectangle {
        anchors.centerIn: parent; width: 60; height: 34; radius: height / 2
        color: toggle.checked ? toggle.theme.accent : toggle.theme.surfaceAlt
        border.color: toggle.theme.borderStrong; border.width: toggle.activeFocus ? 2 : 0
        Rectangle {
            x: toggle.checked ? parent.width - width - 4 : 4; y: 4; width: 26; height: 26; radius: width / 2
            color: toggle.checked ? toggle.theme.accentInk : toggle.theme.inkMuted
        }
    }
    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: toggle.toggled() }
    Keys.onPressed: function(e) {
        if (e.key === Qt.Key_Space || e.key === Qt.Key_Return || e.key === Qt.Key_Enter) { toggle.toggled(); e.accepted = true }
    }
}
