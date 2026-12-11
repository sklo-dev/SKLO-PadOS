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
    readonly property var ownIcons: ["house", "sunburst", "prompt", "shield", "server", "remote", "layers", "folder", "compass", "gear", "sklo-notes", "sklo-calculator", "sklo-clock", "sklo-video", "sklo-stopwatch", "sklo-timer", "sklo-alarm", "sklo-calendar", "sklo-vault", "sklo-reminders"]
    readonly property string builtinIcon: tileKind === "dock" && tileData.icon === "grid" ? "grid" :
        ownIcons.includes(tileData.fallback_icon) ? tileData.fallback_icon :
        ownIcons.includes(tileData.icon) ? tileData.icon : "prompt"
    // Shared local artwork and identical geometry in Apps, Dock and switcher.
    readonly property var tilePalette: ({"gear":"#B9C1CA", "sklo-notes":"#F5F0DC",
        "sklo-calculator":"#343B45", "sklo-clock":"#222831", "folder":"#F5F8FC",
        "prompt":"#313C48", "sklo-video":"#305C65",
        "sklo-stopwatch":"#345663", "sklo-timer":"#53636A", "sklo-alarm":"#895247", "sklo-calendar":"#F6F4EF", "sklo-vault":"#385566","sklo-reminders":"#F6F4EF"})
    readonly property bool redesigned: tilePalette[builtinIcon] !== undefined
    readonly property bool showFallback: !externalSource || externalImage.status === Image.Error
    readonly property color tileBackground: !showFallback ? "#F6F7F9" :
        redesigned ? tilePalette[builtinIcon] : tileData.color
    property bool clickable: false
    signal activated()
    signal held()
    property bool holdEnabled: false
    property bool didHold: false
    activeFocusOnTab: clickable
    TapHandler {
        id: touch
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
        color: tile.tileBackground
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
        artwork: tile.redesigned ? "tile-" + tile.builtinIcon : (tile.tileKind === "dock" &&
                  ["grid", "house", "sunburst", "prompt", "folder", "compass"].indexOf(tile.builtinIcon) < 0
                  ? "app" : tile.tileKind) + "-" + tile.builtinIcon
        visible: tile.showFallback && tile.builtinIcon !== "sklo-vault" && tile.builtinIcon !== "sklo-reminders"
        renderScale: tile.renderScale
    }
    Item {
        width:tile.width;height:tile.height
        visible:tile.showFallback && tile.builtinIcon==="sklo-vault"
        Rectangle {
            anchors.centerIn:parent;width:parent.width*.64;height:parent.height*.64
            radius:width*.15;color:"#dce6ea";border.color:"#9fb3bc";border.width:Math.max(1,width*.035)
            Rectangle {
                anchors.centerIn:parent;width:parent.width*.64;height:width
                radius:width/2;color:"#385566";border.color:"#819ba5";border.width:Math.max(1,width*.07)
                Rectangle{anchors.centerIn:parent;width:parent.width*.75;height:Math.max(2,width*.16);radius:height/2;color:"#dce6ea";rotation:45}
                Rectangle{anchors.centerIn:parent;width:parent.width*.75;height:Math.max(2,width*.16);radius:height/2;color:"#dce6ea";rotation:135}
            }
        }
    }
    Item {
        anchors.fill:parent
        visible:tile.showFallback && tile.builtinIcon==="sklo-reminders"
        Repeater {
            model:["#CF6D64","#D8A64F","#4E8FA0"]
            Item {
                required property int index;required property string modelData
                x:tile.width*.20;y:tile.height*(.21+index*.23);width:tile.width*.62;height:tile.height*.13
                Rectangle {width:parent.height;height:width;radius:width/2;color:"transparent";border.width:Math.max(1,width*.18);border.color:modelData}
                Rectangle {anchors.right:parent.right;anchors.verticalCenter:parent.verticalCenter;width:parent.width*.68;height:Math.max(1,parent.height*.24);radius:height/2;color:"#53636A"}
            }
        }
    }
    Image {
        id: externalImage
        objectName: "systemAppIcon"
        anchors.centerIn: parent
        width: tile.tileSize * 0.78; height: width
        // The 78% inset square lies wholly within the common rounded tile.
        source: tile.visible ? tile.externalSource : ""
        sourceSize: Qt.size(Math.min(192, Math.ceil(width * tile.renderScale)),
                            Math.min(192, Math.ceil(height * tile.renderScale)))
        fillMode: Image.PreserveAspectFit
        cache: true; smooth: true; asynchronous: tile.asyncAssets
        visible: status === Image.Ready
    }
    Rectangle {
        anchors.fill: parent
        radius: tile.corner
        color: {
            const base = tile.tileBackground
            const brightness = 0.2126 * base.r + 0.7152 * base.g + 0.0722 * base.b
            return brightness > 0.55 ? "#38000000" : "#38FFFFFF"
        }
        visible: tile.holdEnabled && touch.pressed
    }
}
