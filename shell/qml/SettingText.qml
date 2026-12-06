// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Text {
    required property var theme
    required property string typeface
    property var metric: theme.typeScale.body
    property string role: "primary"
    color: theme.colorFor(role)
    font.family: typeface
    font.pixelSize: metric.size
    font.weight: metric.weight
    font.letterSpacing: metric.tracking
    lineHeightMode: Text.FixedHeight
    lineHeight: metric.line
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    verticalAlignment: Text.AlignVCenter
}
