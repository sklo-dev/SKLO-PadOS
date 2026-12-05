// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Window

Item {
    id: root
    width: 480
    height: 640
    required property var settings
    required property var live
    property bool animate: true
    Theme { id: palette; day: root.live.tone === "day"; animate: root.animate }
    property string screenName: "home"
    readonly property real designScale: width / 480
    // QQuickView's logical dimensions already account for compositor scaling.
    // SVG sourceSize uses the physical scale, while the QML tree uses logical scale.
    readonly property real rasterScale: designScale * Screen.devicePixelRatio

    Rectangle { anchors.fill: parent; color: palette.colorFor("backdrop") }
    Item {
        id: scene
        width: 480
        height: 640
        scale: root.designScale
        transformOrigin: Item.TopLeft
        Background { settings: root.settings; renderScale: root.rasterScale; theme: palette }
        Home {
            settings: root.settings
            theme: palette
            renderScale: root.rasterScale
            live: root.live
            active: root.screenName === "home"
            animate: root.animate
            visible: active
        }
        Apps {
            settings: root.settings
            theme: palette
            renderScale: root.rasterScale
            visible: root.screenName === "apps"
        }
        StatusBar {
            settings: root.settings; renderScale: root.rasterScale; theme: palette
            live: root.live; isApps: root.screenName === "apps"; animate: root.animate
        }
        Dock {
            settings: root.settings
            theme: palette
            renderScale: root.rasterScale
            onToggleRequested: root.screenName = root.screenName === "home" ? "apps" : "home"
        }
    }
}
