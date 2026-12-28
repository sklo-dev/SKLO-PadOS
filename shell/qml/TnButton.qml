// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Кнопка нового вигляду. kind: "primary", "surface", "alt", "soft", "danger", "dangerSoft", "plain".
Rectangle {
    id: control
    required property var theme
    property string label: ""
    property string icon: ""
    property string suffix: ""
    property string accessibleName: label
    property string kind: "surface"
    property int size: 15
    property alias elide: caption.elide
    readonly property alias pressed: hit.pressed
    signal clicked()
    readonly property color ink: kind === "primary" ? theme.accentInk : kind === "soft" ? theme.accent
        : kind === "danger" ? theme.dangerInk : kind === "dangerSoft" ? theme.danger : theme.ink
    implicitWidth: Math.max(theme.touchTarget, content.wanted + 28)
    implicitHeight: theme.touchTarget
    height: implicitHeight
    radius: theme.radiusControl
    color: kind === "primary" ? (pressed ? theme.accentHover : theme.accent)
        : kind === "danger" ? theme.danger : kind === "dangerSoft" ? theme.dangerSoft
        : pressed || kind === "soft" ? theme.accentSoft
        : kind === "alt" ? theme.surfaceAlt : kind === "plain" ? "transparent" : theme.surface
    border.width: activeFocus || kind === "surface" || kind === "soft" ? 1 : 0
    border.color: activeFocus ? theme.borderStrong : kind === "soft" ? theme.accent : theme.border
    opacity: enabled ? 1 : .42
    activeFocusOnTab: enabled
    Row {
        id: content
        anchors.centerIn: parent
        spacing: 8
        readonly property real iconSpace: control.icon ? (control.label ? 28 : 20) : 0
        readonly property real suffixSpace: control.suffix ? tail.implicitWidth + 8 : 0
        readonly property real wanted: iconSpace + suffixSpace + (control.label ? caption.implicitWidth : 0)
        TnIcon {
            visible: !!control.icon
            anchors.verticalCenter: parent.verticalCenter
            name: control.icon; ink: control.ink
        }
        TnText {
            id: caption
            visible: !!control.label
            anchors.verticalCenter: parent.verticalCenter
            width: Math.min(implicitWidth, Math.max(0, control.width - 12 - content.iconSpace - content.suffixSpace))
            theme: control.theme; text: control.label; color: control.ink
            size: control.size; weight: control.kind === "primary" ? Font.Bold : Font.DemiBold
        }
        TnText {
            id: tail
            visible: !!control.suffix
            anchors.verticalCenter: parent.verticalCenter
            theme: control.theme; text: control.suffix; size: 13; mono: true
            color: control.kind === "primary" ? control.ink : control.theme.inkMuted
        }
    }
    TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; id: hit; enabled: control.enabled; onTapped: control.clicked() }
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
            control.clicked(); event.accepted = true
        }
    }
    Accessible.role: Accessible.Button
    Accessible.name: accessibleName
}
