// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick
import QtQuick.Window

Item {
    id: root
    width: 768
    height: 1024
    required property var settings
    required property var live
    property bool asyncAssets: true
    Theme { id: shellTheme; day: root.live.tone === "day"; asyncAssets: root.asyncAssets; sceneRoot: scene }
    // Test/standalone QML callers may omit dockModel; production supplies
    // the Python model, not an independently computed running order.
    property var dockModel: ({items: settings.dock.apps, pinnedCount: settings.dock.apps.length, hasExtra: false})
    property string screenName: "home"
    property string returnScreen: "home"
    property var settingsModel: null
    property string settingsPage: "root"
    signal launchRequested(string appId)
    signal focusRequested(string appId)
    signal focusWindowRequested(string appId, string conId)
    signal quitRequested(string appId)
    signal forceRequested(string appId)
    signal pinRequested(string appId)
    property string requesting: ""
    property string requestKind: ""
    property alias dockMenuApp: dock.menuAppId
    focus: true
    function back() {
        if (dock.menuAppId !== "") dock.dismissMenu()
        else if (screenName === "settings") {
            if (settingsLoader.item) settingsLoader.item.back()
            else screenName = returnScreen
        }
        else if (screenName === "apps") screenName = "home"
    }
    Keys.onPressed: function(event) {
        if (event.key === Qt.Key_Back) {
            root.back()
            event.accepted = true
        }
    }
    function showSettings() {
        if (screenName !== "settings") {
            returnScreen = screenName
            screenName = "settings"
        }
    }
    readonly property real designScale: width / 768
    // QQuickView's logical dimensions already account for compositor scaling.
    // SVG sourceSize uses the physical scale, while the QML tree uses logical scale.
    readonly property real rasterScale: designScale * Screen.devicePixelRatio

    Rectangle { anchors.fill: parent; color: shellTheme.colorFor("backdrop") }
    Item {
        id: scene
        width: 768
        height: 1024
        scale: root.designScale
        transformOrigin: Item.TopLeft
        Background { settings: root.settings; renderScale: root.rasterScale; theme: shellTheme }
        Home {
            settings: root.settings
            theme: shellTheme
            renderScale: root.rasterScale
            live: root.live
            visible: root.screenName === "home"
        }
        Apps {
            settings: root.settings
            theme: shellTheme
            renderScale: root.rasterScale
            visible: root.screenName === "apps"
            onLaunchRequested: function(appId) { root.launchRequested(appId) }
            onSettingsRequested: root.showSettings()
        }
        Loader {
            id: settingsLoader
            objectName: "settingsLoader"
            active: root.screenName === "settings"
            sourceComponent: Component {
                SettingsPanel {
                    settings: root.settings; theme: shellTheme
                    controller: root.settingsModel
                    initialPage: root.settingsPage
                    onCloseRequested: {
                        root.screenName = root.returnScreen
                        root.forceActiveFocus()
                    }
                }
            }
        }
        StatusBar {
            settings: root.settings; renderScale: root.rasterScale; theme: shellTheme
            live: root.live; isApps: root.screenName !== "home"
        }
        Dock {
            id: dock
            settings: root.settings
            model: root.dockModel
            requesting: root.requesting
            requestKind: root.requestKind
            theme: shellTheme
            renderScale: root.rasterScale
            visible: root.screenName !== "settings"
            onLaunchRequested: function(appId) { root.launchRequested(appId) }
            onFocusRequested: function(appId) { root.focusRequested(appId) }
            onFocusWindowRequested: function(appId, conId) { root.focusWindowRequested(appId, conId) }
            onQuitRequested: function(appId) { root.quitRequested(appId) }
            onForceRequested: function(appId) { root.forceRequested(appId) }
            onPinRequested: function(appId) { root.pinRequested(appId) }
            onToggleRequested: root.screenName = root.screenName === "home" ? "apps" : "home"
        }
    }
}
