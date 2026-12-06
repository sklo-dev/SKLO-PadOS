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
    // Release inactive/hidden pixmaps, including the full-sized background.
    // Two sources are present only for the 600 ms transition itself.
    readonly property bool transitioning: themed && (theme.preparing || theme.fade.running)
    readonly property bool loadNight: visible && (!themed || blend < 1 || transitioning)
    readonly property bool loadDay: visible && themed && (blend > 0 || transitioning)
    readonly property bool sharedSmall: !themed && (artwork === "app-outline" || artwork === "dock-outline")
    readonly property bool ready: (!loadNight || nightImage.status === Image.Ready) &&
                                  (!loadDay || dayImage.status === Image.Ready)
    readonly property bool failed: themed && (theme.day ? dayImage.status === Image.Error
                                                      : nightImage.status === Image.Error)
    onFailedChanged: if (failed && theme.preparing) theme.cancelPreparation()
    readonly property size rasterSize: Qt.size(Math.max(1, Math.ceil(width * renderScale)),
                                                Math.max(1, Math.ceil(height * renderScale)))
    Image {
        id: nightImage
        objectName: "nightRaster"
        anchors.fill: parent
        asynchronous: art.themed && art.theme.animate
        source: art.loadNight ? Qt.resolvedUrl("../icons/" + art.artwork + ".svg") : ""
        cache: art.sharedSmall
        sourceSize: art.rasterSize
        fillMode: Image.Stretch
        smooth: true
        opacity: 1 - art.blend
        visible: opacity > 0
    }
    Image {
        id: dayImage
        objectName: "dayRaster"
        anchors.fill: parent
        asynchronous: art.themed && art.theme.animate
        source: art.loadDay ? Qt.resolvedUrl("../icons/" + art.artwork + "-day.svg") : ""
        cache: false
        sourceSize: art.rasterSize
        fillMode: Image.Stretch
        smooth: true
        opacity: art.blend
        visible: opacity > 0
    }
}
