// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Image {
    objectName: "svgAsset"
    required property string artwork
    required property real renderScale
    readonly property bool ready: status === Image.Ready
    source: Qt.resolvedUrl("../icons/" + artwork + ".svg")
    sourceSize: Qt.size(Math.max(1, Math.ceil(width * renderScale)),
                        Math.max(1, Math.ceil(height * renderScale)))
    asynchronous: false
    fillMode: Image.Stretch
    smooth: true
}
