// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Text {
    required property real anchorX
    required property real baselineY
    required property var metric
    property real logicalSize: metric.size
    property int weight: metric.weight
    property real tracking: metric.tracking
    property real rowHeight: metric.line
    required property bool centered
    required property string typeface
    property real maxWidth: -1
    property bool shown: true
    opacity: shown ? 1 : 0
    visible: opacity > 0
    // Native logical points; letter spacing and the fixed line metric are
    // explicit rather than inherited from the installed font's defaults.
    width: maxWidth < 0 ? implicitWidth : Math.min(implicitWidth, maxWidth)
    x: anchorX - (centered ? width / 2 : 0)
    y: baselineY - baselineOffset
    transformOrigin: Item.TopLeft
    font.family: typeface
    font.pixelSize: Math.round(logicalSize)
    font.weight: weight
    font.letterSpacing: tracking
    lineHeightMode: Text.FixedHeight
    lineHeight: rowHeight
    textFormat: Text.PlainText
    wrapMode: Text.NoWrap
    horizontalAlignment: centered ? Text.AlignHCenter : Text.AlignLeft
    elide: maxWidth < 0 ? Text.ElideNone : Text.ElideRight
    renderType: Text.QtRendering
}
