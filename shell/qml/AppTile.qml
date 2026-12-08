// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: tile
    required property real tileSize
    required property real corner
    required property string tileKind
    required property var tileData
    required property real renderScale
    property bool asyncAssets: true
    property string externalSource: ""
    readonly property string builtinIcon: (tileKind === "dock" && tileData.icon === "grid") || ["house", "sunburst", "prompt", "shield", "server", "remote", "layers", "folder", "compass", "gear", "sklo-notes", "sklo-calculator", "sklo-clock"].includes(tileData.icon) ? tileData.icon : "prompt"
    property bool clickable: false
    signal activated()
    signal held()
    property bool holdEnabled: false
    property bool didHold: false
    activeFocusOnTab: clickable
    TapHandler {
        enabled: tile.clickable
        gesturePolicy: TapHandler.DragThreshold
        longPressThreshold: 0.5
        onPressedChanged: if (pressed) tile.didHold = false
        onLongPressed: {
            if (tile.holdEnabled) {
                tile.didHold = true
                tile.held()
            }
        }
        onTapped: if (!tile.didHold) tile.activated()
    }
    Keys.onPressed: function(event) {
        if (tile.clickable && (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space)) {
            tile.activated(); event.accepted = true
        }
    }
    Accessible.role: tile.clickable ? Accessible.Button : Accessible.NoRole
    Accessible.name: tile.tileData.name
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
    readonly property real outlineInset: tile.tileSize / (tile.tileKind === "dock" ? 46 : 58)
    SvgArt {
        x: -tile.outlineInset; y: -tile.outlineInset
        width: tile.width + 2 * tile.outlineInset; height: tile.height + 2 * tile.outlineInset
        artwork: tile.tileKind + "-outline"
        renderScale: tile.renderScale
    }
    SvgArt {
        width: tile.width; height: tile.height
        cacheSmall: tile.tileKind === "app"
        artwork: (tile.tileKind === "dock" &&
                  ["grid", "house", "sunburst", "prompt", "folder", "compass"].indexOf(tile.builtinIcon) < 0
                  ? "app" : tile.tileKind) + "-" + tile.builtinIcon
        visible: externalImage.status !== Image.Ready
        renderScale: tile.renderScale
    }
    Image {
        id: externalImage
        objectName: "systemAppIcon"
        readonly property bool loading: status === Image.Loading
        anchors.centerIn: parent
        width: tile.tileSize * 0.78; height: width
        source: tile.visible ? tile.externalSource : ""
        sourceSize: Qt.size(Math.min(192, Math.ceil(width * tile.renderScale)),
                            Math.min(192, Math.ceil(height * tile.renderScale)))
        fillMode: Image.PreserveAspectFit
        cache: true; smooth: true; asynchronous: tile.asyncAssets
        visible: status === Image.Ready
    }
}
