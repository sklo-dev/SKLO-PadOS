// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Варіанти: "accent", "warning", "danger", "neutral".
Rectangle {
    id: badge
    required property var theme
    property string text: ""
    property string variant: "accent"
    implicitWidth: Math.max(implicitHeight, caption.implicitWidth + 2 * theme.spaceSm)
    implicitHeight: 22
    radius: Math.min(theme.radiusPill, height / 2)
    color: variant === "danger" ? theme.dangerSoft
        : variant === "warning" ? theme.warningSoft
        : variant === "neutral" ? theme.surfaceAlt : theme.accentSoft
    Text {
        id: caption
        anchors.centerIn: parent
        text: badge.text
        textFormat: Text.PlainText
        font.family: badge.theme.fontFamily
        font.pixelSize: badge.theme.fontBadge
        font.weight: Font.Bold
        color: badge.variant === "danger" ? badge.theme.danger
            : badge.variant === "warning" ? badge.theme.warning
            : badge.variant === "neutral" ? badge.theme.inkMuted : badge.theme.accent
    }
    Accessible.role: Accessible.StaticText
    Accessible.name: text
}
