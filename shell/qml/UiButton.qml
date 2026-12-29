// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Варіанти: "primary", "secondary", "danger", "icon" (лише значок:
// glyph або власні дочірні елементи; обов'язково задати accessibleName).
Rectangle {
    id: control
    required property var theme
    property string variant: "primary"
    property string text: ""
    property string glyph: ""
    property string accessibleName: text
    readonly property bool iconOnly: variant === "icon"
    readonly property alias pressed: hit.pressed
    signal clicked()
    implicitWidth: iconOnly ? theme.touchTarget
        : Math.max(theme.touchTarget, caption.implicitWidth + 2 * theme.spaceLg)
    implicitHeight: theme.touchTarget
    radius: theme.radiusControl
    color: variant === "primary" ? (pressed ? theme.accentHover : theme.accent)
        : variant === "danger" ? theme.danger
        : pressed ? theme.accentSoft : theme.surfaceAlt
    border.width: variant === "secondary" || iconOnly || activeFocus ? 1 : 0
    border.color: activeFocus ? theme.borderStrong : theme.border
    opacity: !enabled ? .4 : variant === "danger" && pressed ? .8 : 1
    activeFocusOnTab: enabled
    Text {
        id: caption
        anchors.fill: parent
        anchors.leftMargin: control.iconOnly ? 0 : control.theme.spaceSm
        anchors.rightMargin: anchors.leftMargin
        text: control.iconOnly ? control.glyph : control.text
        textFormat: Text.PlainText
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        font.family: control.theme.fontFamily
        font.pixelSize: control.iconOnly ? control.theme.fontTitle : control.theme.fontBody
        font.weight: control.variant === "secondary" ? Font.DemiBold : Font.Bold
        color: control.variant === "primary" ? control.theme.accentInk
            : control.variant === "danger" ? control.theme.dangerInk : control.theme.ink
    }
    TapHandler {
        id: hit
        enabled: control.enabled
        // Малу кнопку все одно можна натиснути в межах 44×44.
        margin: Math.max(0, (control.theme.touchTarget - Math.min(control.width, control.height)) / 2)
        gesturePolicy: TapHandler.ReleaseWithinBounds
        onTapped: control.clicked()
    }
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
            if (!event.isAutoRepeat) control.clicked()
            event.accepted = true
        }
    }
    Accessible.role: Accessible.Button
    Accessible.name: accessibleName
}
