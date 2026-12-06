// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Rectangle {
    id: card
    required property var theme
    radius: theme.cardRadius
    antialiasing: true
    border.width: 1
    border.color: theme.widgetLine
    // Preserve the original endpoint colours/alpha, but use a native
    // vertical gradient so the new widget aspect ratio does not stretch
    // rounded SVG corners or allocate an additional raster surface.
    gradient: Gradient {
        GradientStop { position: 0; color: card.theme.widgetStart }
        GradientStop { position: 1; color: card.theme.widgetEnd }
    }
}
