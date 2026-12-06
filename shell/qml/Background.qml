// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Shapes

Item {
    id: panel
    objectName: "nativeBackground"
    width: 768
    height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    readonly property bool transitioning: theme.preparing
    Loader {
        objectName: "nightBackgroundLoader"
        anchors.fill: parent
        active: panel.theme.blend < 1 || panel.transitioning
        opacity: 1 - panel.theme.blend
        sourceComponent: BackgroundLayer { palette: panel.theme.nightPalette }
    }
    Loader {
        objectName: "dayBackgroundLoader"
        anchors.fill: parent
        active: panel.theme.blend > 0 || panel.transitioning
        opacity: panel.theme.blend
        sourceComponent: BackgroundLayer { palette: panel.theme.dayPalette }
    }
}
