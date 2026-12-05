// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Window

Item {
    id: root
    width: 480
    height: 640
    required property var settings
    property string screenName: "home"
    readonly property real designScale: width / 480
    // QQuickView's logical dimensions already account for compositor scaling.
    // SVG sourceSize uses the physical scale, while the QML tree uses logical scale.
    readonly property real rasterScale: designScale * Screen.devicePixelRatio

    Rectangle { anchors.fill: parent; color: "#060A10" }
    Item {
        id: scene
        width: 480
        height: 640
        scale: root.designScale
        transformOrigin: Item.TopLeft
        Background { settings: root.settings; renderScale: root.rasterScale }
        StatusBar { settings: root.settings; renderScale: root.rasterScale }
        Home {
            settings: root.settings
            renderScale: root.rasterScale
            visible: root.screenName === "home"
        }
        Apps {
            settings: root.settings
            renderScale: root.rasterScale
            visible: root.screenName === "apps"
        }
        Dock {
            settings: root.settings
            renderScale: root.rasterScale
            onToggleRequested: root.screenName = root.screenName === "home" ? "apps" : "home"
        }
    }
}
