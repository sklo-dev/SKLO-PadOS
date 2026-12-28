// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Canvas colour and two calm waves under Home; one faint wave under the
// catalog. Painted once per theme change, no shaders or blur.
Rectangle {
    id: paper
    objectName: "wallpaper"
    width: 768; height: 1024
    required property var theme
    property bool catalog: false
    color: theme.canvas
    Canvas {
        id: waves
        anchors.fill: parent
        readonly property color first: paper.theme.wave1
        readonly property color second: paper.theme.wave2
        readonly property bool catalog: paper.catalog
        onFirstChanged: requestPaint()
        onSecondChanged: requestPaint()
        onCatalogChanged: requestPaint()
        function wave(context, fill, start, c1x, c1y, c2x, c2y, end) {
            context.fillStyle = fill
            context.beginPath()
            context.moveTo(0, start)
            context.bezierCurveTo(c1x, c1y, c2x, c2y, width, end)
            context.lineTo(width, height)
            context.lineTo(0, height)
            context.closePath()
            context.fill()
        }
        onPaint: {
            const context = getContext("2d")
            context.reset()
            if (catalog) {
                context.globalAlpha = 0.65
                wave(context, first, 640, 230, 570, 500, 720, 610)
            } else {
                wave(context, first, 540, 210, 470, 420, 630, 510)
                wave(context, second, 680, 260, 600, 520, 770, 650)
            }
        }
    }
}
