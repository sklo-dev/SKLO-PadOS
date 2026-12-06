// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768
    height: 1024
    required property var settings
    required property var theme
    required property real renderScale
    required property var model
    signal toggleRequested()
    signal launchRequested(string appId)
    signal focusRequested(string appId)
    signal focusWindowRequested(string appId, string conId)
    signal quitRequested(string appId)
    signal forceRequested(string appId)
    signal pinRequested(string appId)
    property string requesting: ""
    property string requestKind: ""
    property string menuAppId: ""
    readonly property int menuIndex: model.items.findIndex(item => item.app_id === menuAppId)
    readonly property var menuItem: menuIndex >= 0 ? model.items[menuIndex] : null
    function dismissMenu() {
        menuAppId = ""
        panel.forceActiveFocus()
    }
    onMenuIndexChanged: if (menuIndex < 0 && menuAppId !== "") dismissMenu()
    onVisibleChanged: if (!visible && menuAppId !== "") dismissMenu()
    readonly property int appCount: model.items.length
    readonly property int pinnedCount: model.pinnedCount
    readonly property bool hasExtra: model.hasExtra
    readonly property real dockWidth: 112 + 89.6 * appCount + (hasExtra ? 6.4 : 0)
    readonly property real dockX: (768 - dockWidth) / 2
    function tileX(index) { return dockX + 19.2 + 89.6 * index + (hasExtra && index > pinnedCount ? 6.4 : 0) }

    // Exact original panel when five applications include the separator gap.
    SvgArt { x: 100.8; y: 897.6; width: 566.4; height: 107.2; artwork: "dock-panel"; renderScale: panel.renderScale; theme: panel.theme; visible: Math.abs(panel.dockWidth - 566.4) < 0.000001 }
    Rectangle {
        objectName: "compactDockPanel"
        x: panel.dockX + 0.8; y: 898.4; width: panel.dockWidth - 1.6; height: 105.6
        radius: 34.4; antialiasing: true; visible: Math.abs(panel.dockWidth - 566.4) >= 0.000001
        color: panel.theme.dockFill
        border.color: panel.theme.dockLine
        border.width: 1.6
    }
    AppTile { objectName: "dockMenuTile"; x: panel.tileX(0); y: 912; tileSize: 73.6; corner: 19.2; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    Repeater {
        model: panel.model.items
        AppTile {
            required property int index
            required property var modelData
            objectName: "dockAppTile"
            x: panel.tileX(index + 1); y: 912; tileSize: 73.6; corner: 19.2
            tileKind: "dock"; tileData: modelData; renderScale: panel.renderScale
            clickable: true
            holdEnabled: true
            onHeld: panel.menuAppId = modelData.app_id
            onActivated: {
                if (index < panel.pinnedCount) panel.launchRequested(modelData.app_id)
                else panel.focusRequested(modelData.app_id)
            }
            readonly property string waitState: modelData.state || ""
            readonly property bool waitingOpen: waitState === "opening" ||
                (panel.requesting === modelData.app_id && panel.requestKind === "open")
            property bool delayedOpen: false
            onWaitingOpenChanged: if (!waitingOpen) delayedOpen = false
            Timer {
                interval: 1000
                running: waitingOpen
                onTriggered: delayedOpen = waitingOpen
            }
            Loader {
                objectName: "tileWait"
                x: 43.2; y: 1.6; width: 28.8; height: 28.8
                active: waitState === "closing" || waitState === "forcing" ||
                    delayedOpen || (panel.requesting === modelData.app_id && panel.requestKind === "close")
                sourceComponent: WaitIndicator { theme: panel.theme }
            }
            Rectangle {
                objectName: "runningDot"
                x: 33.6; y: 80; width: 6.4; height: 6.4; radius: 3.2
                color: panel.theme.colorFor("accent")
                visible: modelData.running === true
            }
        }
    }
    SvgArt { x: panel.tileX(panel.pinnedCount + 1) - 16; y: 920; width: 8; height: 57.6; artwork: "dock-divider"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.hasExtra }
    Item {
        objectName: "dockToggle"
        x: panel.tileX(0) - 4.8; y: 904; width: 83.2; height: 92.8
        activeFocusOnTab: true
        TapHandler { onTapped: panel.toggleRequested() }
        Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter || event.key === Qt.Key_Space) {
                panel.toggleRequested()
                event.accepted = true
            }
        }
        Accessible.role: Accessible.Button
        Accessible.name: panel.settings.dock.menu.name
    }
    DockContextMenu {
        objectName: "dockContextMenu"
        anchors.fill: parent
        visible: panel.menuAppId !== "" && panel.menuItem !== null
        rows: panel.menuItem && panel.menuItem.menu ? panel.menuItem.menu : []
        title: panel.menuItem ? panel.menuItem.name : ""
        anchorX: panel.menuIndex >= 0 ? panel.tileX(panel.menuIndex + 1) + 36.8 : 384
        theme: panel.theme
        typeface: panel.settings.font
        onDismissed: panel.dismissMenu()
        onChosen: function(action, conId) {
            const appId = panel.menuAppId
            panel.dismissMenu()
            if (action === "open") panel.launchRequested(appId)
            else if (action === "pin") panel.pinRequested(appId)
            else if (action === "focus") panel.focusWindowRequested(appId, conId)
            else if (action === "close") panel.quitRequested(appId)
            else if (action === "force") panel.forceRequested(appId)
        }
    }

}
