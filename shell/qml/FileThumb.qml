// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

// Плитка типу файла; мініатюра зображення вантажиться лише для видимих рядків.
Rectangle {
    id: tile
    required property var theme
    required property string name
    required property string kind
    property string thumb: ""
    property real side: 40
    radius: theme.radiusControl
    color: theme.surfaceAlt
    readonly property bool photoShown: photo.status === Image.Ready &&
        Math.max(photo.implicitWidth, photo.implicitHeight) > 1
    readonly property string suffix: {
        const dot = name.lastIndexOf(".")
        const tail = dot > 0 ? name.slice(dot + 1) : ""
        return tail.length <= 4 ? tail.toUpperCase() : ""
    }
    function artwork(value) {
        if (value === "folder") return "file-folder.svg"
        if (["text", "image", "media", "pdf", "link"].includes(value)) return "file-" + value + ".svg"
        return "file-generic.svg"
    }
    Image {
        anchors.centerIn: parent; anchors.verticalCenterOffset: ext.visible ? -5 : 0
        width: tile.side; height: width
        source: "../icons/" + tile.artwork(tile.kind)
        sourceSize: Qt.size(104, 104); fillMode: Image.PreserveAspectFit
        cache: true; asynchronous: true
        visible: !tile.photoShown
    }
    Image {
        id: photo
        anchors.centerIn: parent
        width: Math.min(tile.width, tile.height) - 4; height: width
        source: tile.visible ? tile.thumb : ""
        sourceSize: Qt.size(104, 104); fillMode: Image.PreserveAspectFit
        cache: false; asynchronous: true; smooth: true
    }
    TnText {
        id: ext
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom; anchors.bottomMargin: 1
        height: 12; theme: tile.theme; size: 9; weight: Font.Bold; color: tile.theme.inkMuted
        text: tile.suffix
        visible: !!tile.suffix && tile.kind !== "folder" && !tile.photoShown
    }
}
