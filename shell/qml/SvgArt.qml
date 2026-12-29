// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: art
    objectName: "svgAsset"
    required property string artwork
    required property real renderScale
    property var theme: null
    property bool cacheSmall: false
    property bool invertTone: false
    readonly property bool themed: theme !== null && theme.hasDay(artwork)
    readonly property real blend: themed ? (invertTone ? 1 - theme.blend : theme.blend) : 0
    // Release inactive/hidden pixmaps, including the full-sized background.
    // Both tone sources are held only while preparing the target tone.
    readonly property bool transitioning: themed && (theme.preparing)
    readonly property bool loadNight: visible && (!themed || blend < 1 || transitioning)
    readonly property bool loadDay: visible && themed && (blend > 0 || transitioning)
    readonly property bool sharedSmall: !themed && (artwork === "app-outline" || artwork === "dock-outline")
    readonly property bool ready: (!loadNight || nightImage.status === Image.Ready) &&
                                  (!loadDay || dayImage.status === Image.Ready)
    readonly property bool failed: themed && (theme.day !== invertTone ? dayImage.status === Image.Error
                                                                      : nightImage.status === Image.Error)
    onFailedChanged: if (failed && theme.preparing) theme.cancelPreparation()
    readonly property size rasterSize: Qt.size(Math.max(1, Math.ceil(width * renderScale)),
                                                Math.max(1, Math.ceil(height * renderScale)))
    Image {
        id: nightImage
        objectName: "nightRaster"
        anchors.fill: parent
        asynchronous: art.themed && art.theme.asyncAssets
        source: art.loadNight ? Qt.resolvedUrl("../icons/" + art.artwork + ".svg") : ""
        cache: art.sharedSmall || (art.cacheSmall && !art.themed &&
                                   art.rasterSize.width <= 160 && art.rasterSize.height <= 160)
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
        asynchronous: art.themed && art.theme.asyncAssets
        source: art.loadDay ? Qt.resolvedUrl("../icons/" + art.artwork + "-day.svg") : ""
        cache: false
        sourceSize: art.rasterSize
        fillMode: Image.Stretch
        smooth: true
        opacity: art.blend
        visible: opacity > 0
    }
}
