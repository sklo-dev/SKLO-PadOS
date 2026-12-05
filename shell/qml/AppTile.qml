// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: tile
    required property real tileSize
    required property real corner
    required property string tileKind
    required property var tileData
    required property real renderScale
    width: tileSize
    height: tileSize

    Rectangle {
        anchors.fill: parent
        radius: tile.corner
        color: tile.tileData.color
        antialiasing: true
    }
    // SVG strokes are centered on the outline. Keep the original stroke
    // geometry separate rather than shrinking it with Rectangle.border.
    SvgArt {
        x: -1; y: -1
        width: tile.width + 2; height: tile.height + 2
        artwork: tile.tileKind + "-outline"
        renderScale: tile.renderScale
    }
    SvgArt {
        width: tile.width; height: tile.height
        artwork: tile.tileKind + "-" + tile.tileData.icon
        renderScale: tile.renderScale
    }
}
