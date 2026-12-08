// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    objectName: "nativeBackground"
    width: 768
    height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    readonly property bool software: GraphicsInfo.api === GraphicsInfo.Software
    readonly property bool gpu: GraphicsInfo.api !== GraphicsInfo.Unknown && GraphicsInfo.api !== GraphicsInfo.Software
    readonly property bool transitioning: theme.preparing
    Loader {
        anchors.fill: parent
        active: panel.software
        sourceComponent: SvgArt {
            artwork: "background"
            theme: panel.theme
            // Gradients only need a logical-resolution raster. Reuse it for
            // every frame and keep only the current tone outside preparation.
            renderScale: Math.min(1, panel.renderScale)
        }
    }
    Loader {
        objectName: "nightBackgroundLoader"
        anchors.fill: parent
        active: panel.gpu && (panel.theme.blend < 1 || panel.transitioning)
        opacity: 1 - panel.theme.blend
        sourceComponent: BackgroundLayer { palette: panel.theme.nightPalette }
    }
    Loader {
        objectName: "dayBackgroundLoader"
        anchors.fill: parent
        active: panel.gpu && (panel.theme.blend > 0 || panel.transitioning)
        opacity: panel.theme.blend
        sourceComponent: BackgroundLayer { palette: panel.theme.dayPalette }
    }
}
