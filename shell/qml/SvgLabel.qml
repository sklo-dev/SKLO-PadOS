// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Text {
    required property real anchorX
    required property real baselineY
    required property real logicalSize
    required property int weight
    required property real tracking
    required property bool centered
    required property string typeface
    property bool shown: true
    opacity: shown ? 1 : 0
    visible: opacity > 0
    // Baseline in points. Keep the original integer raster font size
    // with an internal 0.8 transform for the units-only migration.
    x: anchorX - (centered ? implicitWidth * 0.4 : 0)
    y: baselineY - baselineOffset * 0.8
    scale: 0.8
    transformOrigin: Item.TopLeft
    font.family: typeface
    font.pixelSize: Math.round(logicalSize / scale)
    font.weight: weight
    font.letterSpacing: tracking / scale
    textFormat: Text.PlainText
    wrapMode: Text.NoWrap
    renderType: Text.QtRendering
}
