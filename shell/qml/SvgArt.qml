// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: art
    objectName: "svgAsset"
    required property string artwork
    required property real renderScale
    property var theme: null
    readonly property bool themed: theme !== null && theme.hasDay(artwork)
    readonly property real blend: themed ? theme.blend : 0
    readonly property bool ready: nightImage.status === Image.Ready &&
                                  (!themed || dayImage.status === Image.Ready)
    readonly property size rasterSize: Qt.size(Math.max(1, Math.ceil(width * renderScale)),
                                                Math.max(1, Math.ceil(height * renderScale)))
    Image {
        id: nightImage
        anchors.fill: parent
        source: Qt.resolvedUrl("../icons/" + art.artwork + ".svg")
        sourceSize: art.rasterSize
        asynchronous: false
        fillMode: Image.Stretch
        smooth: true
        // Keep the opaque background under the day background throughout
        // the fade; no flash of the window clear color.
        opacity: art.artwork === "background" ? 1 : 1 - art.blend
        visible: opacity > 0
    }
    Image {
        id: dayImage
        anchors.fill: parent
        source: art.themed ? Qt.resolvedUrl("../icons/" + art.artwork + "-day.svg") : ""
        sourceSize: art.rasterSize
        asynchronous: false
        fillMode: Image.Stretch
        smooth: true
        opacity: art.blend
        visible: opacity > 0
    }
}
