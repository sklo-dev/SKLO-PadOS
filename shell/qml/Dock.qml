// SPDX-License-Identifier: GPL-2.0-or-later
import QtQuick

Item {
    id: panel
    width: 768
    height: 1024
    required property var settings
    property var iconSources: ({})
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
    property var appManager:null
    signal manageRequested(string appId)
    function managementRows(item) {
        const rows=item && item.menu ? item.menu : []
        if (!item || !appManager || !appManager.contains(item.app_id)) return rows
        return rows.concat([{action:"manageDelete",label:"Видалити…",enabled:true,conId:""}])
    }
    signal tileMenuOpening()
    property string requesting: ""
    property string requestKind: ""
    property string menuAppId: ""
    property var appMenus: ({})
    property bool appMenuMode: false
    property real appAnchorX: 384
    property real appBottomLimit: 700
    function openAppMenu(appId, x, y) {
        if (!appMenus[appId]) return
        appMenuMode = true
        appAnchorX = x
        appBottomLimit = Math.min(panel.panelY - 10, Math.max(330, y + 310))
        menuAppId = appId
    }
    readonly property int menuIndex: model.items.findIndex(item => item.app_id === menuAppId)
    readonly property var menuItem: appMenuMode ? (appMenus[menuAppId] || null) : menuIndex >= 0 ? model.items[menuIndex] : null
    function dismissMenu() {
        menuAppId = ""
        appMenuMode = false
        panel.forceActiveFocus()
    }
    onMenuIndexChanged: if (!appMenuMode && menuIndex < 0 && menuAppId !== "") dismissMenu()
    onVisibleChanged: if (!visible && menuAppId !== "") dismissMenu()
    readonly property int appCount: model.items.length
    readonly property int pinnedCount: model.pinnedCount
    readonly property bool hasExtra: model.hasExtra
    readonly property real iconSize: 73.6
    readonly property real iconRadius: iconSize * theme.iconCornerFraction
    readonly property real field: 16
    readonly property real pitch: iconSize + field
    readonly property real panelHeight: iconSize + 2*field
    readonly property real panelY: height - theme.gestureInset - panelHeight
    readonly property real dockWidth: panelHeight + pitch*appCount + (hasExtra ? 6.4 : 0)
    readonly property real dockX: (width-dockWidth)/2
    function tileX(index) { return dockX + field + pitch*index + (hasExtra && index > pinnedCount ? 6.4 : 0) }

    Rectangle {
        objectName: "compactDockPanel"
        x: panel.dockX; y: panel.panelY; width: panel.dockWidth; height: panel.panelHeight
        radius: panel.iconRadius + panel.field; antialiasing: true
        color: panel.theme.dockFill
        border.color: panel.theme.dockLine
        border.width: 1.6
    }
    AppTile { objectName: "dockMenuTile"; x: panel.tileX(0); y: panel.panelY+panel.field; tileSize: panel.iconSize; corner: panel.iconRadius; tileKind: "dock"; tileData: panel.settings.dock.menu; renderScale: panel.renderScale }
    Repeater {
        model: panel.model.items
        AppTile {
            required property int index
            required property var modelData
            objectName: "dockAppTile"
            x: panel.tileX(index + 1); y: panel.panelY+panel.field; tileSize: panel.iconSize; corner: panel.iconRadius
            tileKind: "dock"; tileData: modelData; renderScale: panel.renderScale
            externalSource: panel.iconSources["app:" + modelData.app_id] || ""
            asyncAssets: panel.theme.asyncAssets
            clickable: true
            holdEnabled: true
            onHeld: {
                panel.tileMenuOpening()
                panel.appMenuMode = false
                panel.menuAppId = modelData.app_id
            }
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
    SvgArt { x: panel.tileX(panel.pinnedCount + 1) - 16; y: panel.panelY+panel.field+8; width: 8; height: 57.6; artwork: "dock-divider"; renderScale: panel.renderScale; theme: panel.theme; visible: panel.hasExtra }
    Item {
        objectName: "dockToggle"
        x: panel.tileX(0) - 4.8; y: panel.panelY+8; width: 83.2; height: 89.6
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
        rows: panel.managementRows(panel.menuItem)
        title: panel.menuItem ? panel.menuItem.name : ""
        anchorX: panel.appMenuMode ? panel.appAnchorX : panel.menuIndex >= 0 ? panel.tileX(panel.menuIndex + 1) + panel.iconSize/2 : 384
        bottomLimit: panel.appMenuMode ? panel.appBottomLimit : panel.panelY - 10
        theme: panel.theme
        typeface: panel.settings.font
        onDismissed: panel.dismissMenu()
        onChosen: function(action, conId) {
            const appId = panel.menuAppId
            const pinId = panel.menuItem && panel.menuItem.pinTarget ? panel.menuItem.pinTarget : appId
            panel.dismissMenu()
            if (action === "open") panel.launchRequested(appId)
            else if (action === "pin") panel.pinRequested(pinId)
            else if (action === "focus") panel.focusWindowRequested(appId, conId)
            else if (action === "close") panel.quitRequested(appId)
            else if (action === "force") panel.forceRequested(appId)
            else if (action === "manageDelete") panel.manageRequested(appId)
        }
    }

}
