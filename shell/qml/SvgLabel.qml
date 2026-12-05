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
    property bool animateVisibility: true
    opacity: shown ? 1 : 0
    visible: opacity > 0
    Behavior on opacity {
        enabled: animateVisibility
        NumberAnimation { duration: 180 }
    }
    // SVG positions text by baseline. Double the nominal font size so that
    // the half-pixel size (11.5) is expressible by Qt's integer pixelSize.
    x: anchorX - (centered ? implicitWidth / 4 : 0)
    y: baselineY - baselineOffset / 2
    scale: 0.5
    transformOrigin: Item.TopLeft
    font.family: typeface
    font.pixelSize: Math.round(logicalSize * 2)
    font.weight: weight
    font.letterSpacing: tracking * 2
    textFormat: Text.PlainText
    wrapMode: Text.NoWrap
    renderType: Text.QtRendering
}
