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
    Theme { id: palette; day: root.live.tone === "day"; animate: root.animate; sceneRoot: scene }
    // Test/standalone QML callers may omit dockModel; production supplies
    // the Python model, not an independently computed running order.
    property var dockModel: ({items: settings.dock.apps, pinnedCount: settings.dock.apps.length, hasExtra: false})
    property string screenName: "home"
    property string returnScreen: "home"
    signal launchRequested(string appId)
    signal focusRequested(string appId)
    function showSettings() {
        if (screenName !== "settings") {
            returnScreen = screenName
            screenName = "settings"
        }
    }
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
            visible: root.screenName === "home"
        }
        Apps {
            settings: root.settings
            theme: palette
            renderScale: root.rasterScale
            visible: root.screenName === "apps"
            onLaunchRequested: function(appId) { root.launchRequested(appId) }
        }
        SettingsStub {
            settings: root.settings; theme: palette
            visible: root.screenName === "settings"
            onCloseRequested: root.screenName = root.returnScreen
        }
        StatusBar {
            settings: root.settings; renderScale: root.rasterScale; theme: palette
            live: root.live; isApps: root.screenName !== "home"; animate: root.animate
            onSettingsRequested: root.showSettings()
        }
        Dock {
            settings: root.settings
            model: root.dockModel
            theme: palette
            renderScale: root.rasterScale
            visible: root.screenName !== "settings"
            onLaunchRequested: function(appId) { root.launchRequested(appId) }
            onFocusRequested: function(appId) { root.focusRequested(appId) }
            onToggleRequested: root.screenName = root.screenName === "home" ? "apps" : "home"
        }
    }
}
