// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Кнопка інструментів (калькулятор, конвертер, сканер, друк).
// Варіанти: "primary", "soft" (вибране), "key" (цифра), "fn" (службова),
// "ghost" (лише напис).
Rectangle {
    id: control
    required property var theme
    property string label: ""
    property string variant: "fn"
    property color ink: variant === "primary" ? theme.accentInk
        : variant === "soft" || variant === "ghost" ? theme.accent : theme.ink
    property int fontSize: theme.fontBody
    property bool mono: false
    property string accessibleName: label
    readonly property alias pressed: hit.pressed
    signal clicked()
    implicitWidth: Math.max(theme.touchTarget, caption.implicitWidth + 2 * theme.spaceMd)
    implicitHeight: theme.touchTarget
    radius: theme.radiusControl
    color: variant === "primary" ? (pressed ? theme.accentHover : theme.accent)
        : pressed || variant === "soft" ? theme.accentSoft
        : variant === "key" ? theme.surface
        : variant === "ghost" ? "transparent" : theme.surfaceAlt
    border.width: activeFocus || variant === "soft" ? 1 : variant === "key" || variant === "fn" ? 1 : 0
    border.color: variant === "soft" || activeFocus ? theme.accent : theme.border
    opacity: enabled ? 1 : .4
    activeFocusOnTab: enabled
    Text {
        id: caption
        anchors.fill: parent
        anchors.leftMargin: control.theme.spaceXs
        anchors.rightMargin: control.theme.spaceXs
        text: control.label
        textFormat: Text.PlainText
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        font.family: control.mono ? control.theme.monoFamily : control.theme.fontFamily
        font.pixelSize: control.fontSize
        font.weight: control.variant === "ghost" || control.variant === "fn" ? Font.DemiBold : Font.Bold
        color: control.ink
    }
    TapHandler {
        id: hit
        enabled: control.enabled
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
