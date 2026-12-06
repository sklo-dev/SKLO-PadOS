// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 480
    height: 640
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
    readonly property real dockWidth: 70 + 56 * appCount + (hasExtra ? 4 : 0)
    readonly property real dockX: (480 - dockWidth) / 2
    function tileX(index) { return dockX + 12 + 56 * index + (hasExtra && index > pinnedCount ? 4 : 0) }

    // Exact original panel when five applications include the separator gap.
    SvgArt { x: 63; y: 561; width: 354; height: 67; artwork: "dock-panel"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.dockWidth === 354 }
    Rectangle {
        objectName: "compactDockPanel"
        x: panel.dockX + .5; y: 561.5; width: panel.dockWidth - 1; height: 66
        radius: 21.5; antialiasing: true; visible: panel.dockWidth !== 354
        color: panel.theme.dockFill
        border.color: panel.theme.dockLine
        border.width: 1
    }
    AppTile { objectName: "dockMenuTile"; x: panel.tileX(0); y: 570; tileSize: 46; corner: 12; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    Repeater {
        model: panel.model.items
        AppTile {
            required property int index
            required property var modelData
            objectName: "dockAppTile"
            x: panel.tileX(index + 1); y: 570; tileSize: 46; corner: 12
            tileKind: "dock"; tileData: modelData; renderScale: panel.renderScale
            clickable: true
            holdEnabled: true
            onHeld: panel.menuAppId = modelData.app_id
            onActivated: {
                if (index < panel.pinnedCount) panel.launchRequested(modelData.app_id)
                else panel.focusRequested(modelData.app_id)
            }
            readonly property string waitState: modelData.state || ""
            readonly property bool waitingOpen: panel.requesting === modelData.app_id &&
                                                  panel.requestKind === "open" && waitState === ""
            property bool delayedOpen: false
            onWaitingOpenChanged: if (!waitingOpen) delayedOpen = false
            Timer {
                interval: 1000
                running: waitingOpen
                onTriggered: delayedOpen = waitingOpen
            }
            Loader {
                objectName: "tileWait"
                x: 27; y: 1; width: 18; height: 18
                active: waitState === "opening" || waitState === "closing" || waitState === "forcing" ||
                    delayedOpen || (panel.requesting === modelData.app_id && panel.requestKind === "close")
                sourceComponent: WaitIndicator { theme: panel.theme }
            }
            Rectangle {
                objectName: "runningDot"
                x: 21; y: 50; width: 4; height: 4; radius: 2
                color: panel.theme.colorFor("accent")
                visible: modelData.running === true
            }
        }
    }
    SvgArt { x: panel.tileX(panel.pinnedCount + 1) - 10; y: 575; width: 5; height: 36; artwork: "dock-divider"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.hasExtra }
    Item {
        objectName: "dockToggle"
        x: panel.tileX(0) - 3; y: 565; width: 52; height: 58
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
        anchorX: panel.menuIndex >= 0 ? panel.tileX(panel.menuIndex + 1) + 23 : 240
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
